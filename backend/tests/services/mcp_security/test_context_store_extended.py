"""Tests for context_store.py — covering previously-missed error paths."""

from __future__ import annotations

import json
import uuid

import pytest

from services.mcp_security.context_store import (
    ContextRecord,
    _path_for,
    delete,
    get,
    put,
)
from services.mcp_security.errors import (
    ContextNotFoundError,
    CrossTenantAccessError,
    MCPSecurityError,
)


def _make_record(
    org_id: int = 1,
    project_id: int = 2,
    expires_at: str = "2099-12-31T23:59:59Z",
) -> ContextRecord:
    cid = str(uuid.uuid4())
    return ContextRecord(
        context_id=cid,
        org_id=org_id,
        project_id=project_id,
        created_at="2026-04-20T12:00:00Z",
        expires_at=expires_at,
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={},
        architecture_summary={},
        prior_decisions=[],
    )


# ---------------------------------------------------------------------------
# _path_for — invalid UUID (line 46 → raises ContextNotFoundError)
# ---------------------------------------------------------------------------


def test_path_for_rejects_invalid_uuid(tmp_workspace):
    with pytest.raises(ContextNotFoundError):
        _path_for("not-a-uuid", org_id=1, zero_config=False)


def test_path_for_rejects_path_traversal(tmp_workspace):
    """A context_id crafted to escape the workspace must be rejected."""
    with pytest.raises(ContextNotFoundError):
        _path_for("../../../../etc/passwd", org_id=1, zero_config=False)


# ---------------------------------------------------------------------------
# put — OSError during write (lines 94-99)
# ---------------------------------------------------------------------------


def test_put_raises_on_write_error(tmp_workspace, monkeypatch):
    def _fail(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr("services.mcp_security.context_store.atomic_write_text", _fail)
    rec = _make_record()
    with pytest.raises(MCPSecurityError):
        put(rec)


# ---------------------------------------------------------------------------
# get — cross-tenant rejection (lines 113-114)
# ---------------------------------------------------------------------------


def test_get_raises_cross_tenant_error(tmp_workspace):
    rec = _make_record(org_id=10)
    src_path = put(rec)

    # Copy the org_10 file into org_99's workspace so _path_for(org_id=99) finds it
    import shutil

    from services.mcp_security.context_store import _path_for

    dst_path = _path_for(rec["context_id"], org_id=99, zero_config=False)
    shutil.copy(src_path, dst_path)

    with pytest.raises(CrossTenantAccessError):
        get(rec["context_id"], org_id=99, zero_config=False)


# ---------------------------------------------------------------------------
# get — malformed expires_at (lines 122-124)
# ---------------------------------------------------------------------------


def test_get_raises_on_missing_expires_at(tmp_workspace):
    rec = _make_record()
    path = put(rec)
    # Corrupt the stored JSON
    data = json.loads(path.read_text())
    del data["expires_at"]
    path.write_text(json.dumps(data))
    with pytest.raises(ContextNotFoundError):
        get(rec["context_id"], org_id=rec["org_id"], zero_config=False)


def test_get_raises_on_invalid_expires_at(tmp_workspace):
    rec = _make_record()
    path = put(rec)
    data = json.loads(path.read_text())
    data["expires_at"] = "not-a-datetime"
    path.write_text(json.dumps(data))
    with pytest.raises(ContextNotFoundError):
        get(rec["context_id"], org_id=rec["org_id"], zero_config=False)


# ---------------------------------------------------------------------------
# get — OSError on open (lines 110-111)
# ---------------------------------------------------------------------------


def test_get_raises_on_read_error(tmp_workspace):
    rec = _make_record()
    path = put(rec)

    # Replace the context file with a directory — causes IsADirectoryError (OSError subclass)
    path.unlink()
    path.mkdir()

    with pytest.raises(ContextNotFoundError):
        get(rec["context_id"], org_id=rec["org_id"], zero_config=False)


# ---------------------------------------------------------------------------
# delete — happy path and error swallowing (lines 136-140)
# ---------------------------------------------------------------------------


def test_delete_removes_record(tmp_workspace):
    rec = _make_record()
    put(rec)
    delete(rec["context_id"], org_id=rec["org_id"])
    with pytest.raises(ContextNotFoundError):
        get(rec["context_id"], org_id=rec["org_id"])


def test_delete_nonexistent_does_not_raise(tmp_workspace):
    """Deleting a context that never existed should be silent."""
    cid = str(uuid.uuid4())
    delete(cid, org_id=1)  # must not raise


# ---------------------------------------------------------------------------
# zero_config round-trip (line 79-81)
# ---------------------------------------------------------------------------


def test_put_get_zero_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = _make_record(org_id=0)
    put(rec, zero_config=True)
    out = get(rec["context_id"], org_id=0, zero_config=True)
    assert out["context_id"] == rec["context_id"]
