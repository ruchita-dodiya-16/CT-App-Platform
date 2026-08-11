import uuid
from datetime import datetime, timedelta

import pytest

from services.mcp_security.context_store import ContextRecord, delete, get, put
from services.mcp_security.errors import ContextNotFoundError, CrossTenantAccessError


def test_round_trip_with_platform(tmp_workspace, monkeypatch):
    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=1,
        project_id=2,
        created_at="2026-04-20T12:00:00Z",
        expires_at="2099-12-31T23:59:59Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )
    put(rec, zero_config=False)
    out = get(cid, org_id=1, zero_config=False)
    assert out == rec


def test_round_trip_zero_config(cwd_isolated, monkeypatch):
    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=0,
        project_id=None,
        created_at="2026-04-20T12:00:00Z",
        expires_at="2099-12-31T23:59:59Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )
    put(rec, zero_config=True)
    out = get(cid, org_id=0, zero_config=True)
    assert out == rec


def test_ttl_expiry(tmp_workspace, freeze_now):
    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=1,
        project_id=2,
        created_at="2026-04-19T12:00:00Z",
        expires_at="2026-04-20T11:59:59Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )
    put(rec, zero_config=False)
    with pytest.raises(ContextNotFoundError):
        get(cid, org_id=1, zero_config=False)


def test_cross_org_reject(tmp_workspace):
    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=1,
        project_id=2,
        created_at="2026-04-20T12:00:00Z",
        expires_at="2026-04-21T12:00:00Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )
    # Manually write to org_2's workspace to trigger the cross-tenant check
    import json

    from services.mcp_security.context_store import _path_for

    path = _path_for(cid, org_id=2, zero_config=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))

    with pytest.raises(CrossTenantAccessError):
        get(cid, org_id=2, zero_config=False)


def test_path_traversal_reject(tmp_workspace):
    with pytest.raises(ContextNotFoundError):
        get("../etc/passwd", org_id=1, zero_config=False)


def test_invalid_uuid_reject(tmp_workspace):
    with pytest.raises(ContextNotFoundError):
        get("not-a-uuid", org_id=1, zero_config=False)


def test_zero_config_path_isolation(cwd_isolated, tmp_path, monkeypatch):
    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=0,
        project_id=None,
        created_at="2026-04-20T12:00:00Z",
        expires_at="2026-04-21T12:00:00Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )
    put(rec, zero_config=True)

    other_dir = tmp_path / "other"
    other_dir.mkdir()
    monkeypatch.chdir(other_dir)

    with pytest.raises(ContextNotFoundError):
        get(cid, org_id=0, zero_config=True)
