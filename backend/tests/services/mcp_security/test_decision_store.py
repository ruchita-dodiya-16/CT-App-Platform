"""Tests for services/mcp_security/decision_store.py — covering previously-missed paths."""

from __future__ import annotations

import os
import uuid

import pytest

from services.mcp_security.decision_store import (
    DecisionRecord,
    _path_for,
    _read_doc,
    append,
    list,
    suppression_mask,
)
from services.mcp_security.errors import MCPSecurityError


def _make_record(
    category: str = "broken_object_auth",
    where: str = "src/api.py:L10",
    decision: str = "false_positive",
) -> DecisionRecord:
    return DecisionRecord(
        record_id=str(uuid.uuid4()),
        decision=decision,
        category=category,
        where=where,
        justification="test",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        created_at="2026-04-20T12:00:00Z",
        created_by_user_id=1,
        project_id=None,
    )


# ---------------------------------------------------------------------------
# Helpers — _read_doc edge cases (lines 92, missing-file branch already covered)
# ---------------------------------------------------------------------------


def test_read_doc_non_dict_yaml_returns_empty(tmp_path):
    """YAML that parses to a list (not dict) should return an empty decisions list."""
    doc = tmp_path / "decisions.yml"
    doc.write_text("- a\n- b\n")
    result = _read_doc(doc)
    assert result == {"version": 1, "decisions": []}


def test_read_doc_decisions_not_a_list_returns_empty(tmp_path):
    """decisions key that is not a list should be ignored (line 92-94)."""
    doc = tmp_path / "decisions.yml"
    doc.write_text("version: 1\ndecisions: 'not_a_list'\n")
    result = _read_doc(doc)
    assert result == {"version": 1, "decisions": []}


# ---------------------------------------------------------------------------
# _path_for — org-level path (line 74-76)
# ---------------------------------------------------------------------------


def test_path_for_org_level_without_project(tmp_workspace):
    path = _path_for(org_id=1, project_id=None, zero_config=False)
    assert ".mcp_security_decisions" in str(path)
    assert "decisions.yml" in str(path)


def test_path_for_project_level(tmp_workspace):
    path = _path_for(org_id=1, project_id=99, zero_config=False)
    assert "decisions.yml" in str(path)
    assert "project_99" in str(path) or "99" in str(path)


def test_path_for_zero_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = _path_for(org_id=0, project_id=None, zero_config=True)
    assert ".cognitivtrust" in str(path)
    assert "decisions.yml" in str(path)


# ---------------------------------------------------------------------------
# append — round-trip, deduplication, idempotency (lines 114-120)
# ---------------------------------------------------------------------------


def test_append_and_list_round_trip(tmp_workspace):
    rec = _make_record()
    append(rec, org_id=1, project_id=None)
    decisions = list(org_id=1, project_id=None)
    assert any(d["record_id"] == rec["record_id"] for d in decisions)


def test_append_idempotent_same_record_id(tmp_workspace):
    """Appending the same record_id twice should not create duplicates."""
    rec = _make_record()
    append(rec, org_id=1, project_id=None)
    append(rec, org_id=1, project_id=None)
    decisions = list(org_id=1, project_id=None)
    assert len([d for d in decisions if d["record_id"] == rec["record_id"]]) == 1


def test_append_deduplicates_on_where_category(tmp_workspace):
    """A second record with the same (where, category) replaces the first."""
    rec1 = _make_record(where="src/a.py:L1", category="broken_object_auth")
    rec2 = _make_record(where="src/a.py:L1", category="broken_object_auth", decision="accepted_risk")
    append(rec1, org_id=2, project_id=None)
    append(rec2, org_id=2, project_id=None)
    decisions = list(org_id=2, project_id=None)
    assert len([d for d in decisions if d["where"] == "src/a.py:L1"]) == 1
    kept = next(d for d in decisions if d["where"] == "src/a.py:L1")
    assert kept["decision"] == "accepted_risk"


def test_append_with_project_id(tmp_workspace):
    rec = _make_record()
    append(rec, org_id=3, project_id=42)
    decisions = list(org_id=3, project_id=42)
    assert len(decisions) == 1


def test_append_zero_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = _make_record()
    append(rec, org_id=0, project_id=None, zero_config=True)
    decisions = list(org_id=0, project_id=None, zero_config=True)
    assert len(decisions) == 1


# ---------------------------------------------------------------------------
# suppression_mask (lines 181-191) — already called indirectly, but explicit test
# ---------------------------------------------------------------------------


def test_suppression_mask_includes_fp_and_ar(tmp_workspace):
    fp_rec = _make_record(where="a.py:L1", category="broken_object_auth", decision="false_positive")
    ar_rec = _make_record(where="b.py:L2", category="input_tampering", decision="accepted_risk")
    mf_rec = _make_record(where="c.py:L3", category="idor", decision="must_fix_later")
    for r in [fp_rec, ar_rec, mf_rec]:
        append(r, org_id=5, project_id=None)

    mask = suppression_mask(org_id=5, project_id=None)
    assert ("a.py:L1", "broken_object_auth") in mask
    assert ("b.py:L2", "input_tampering") in mask
    assert ("c.py:L3", "idor") not in mask  # must_fix_later is NOT suppressed


# ---------------------------------------------------------------------------
# Lock timeout (line 130) — force lock acquisition failure
# ---------------------------------------------------------------------------


def test_lock_timeout_raises_mcp_error(tmp_workspace, monkeypatch):
    """When the file lock cannot be acquired within 5s, MCPSecurityError is raised."""

    def _always_busy(*_args, **_kwargs):
        raise OSError(11, "Resource temporarily unavailable")

    if os.name == "nt":
        import msvcrt

        monkeypatch.setattr(msvcrt, "locking", _always_busy)
    else:
        import fcntl

        monkeypatch.setattr(fcntl, "flock", _always_busy)

    rec = _make_record()

    with pytest.raises(MCPSecurityError, match="lock"):
        append(rec, org_id=99, project_id=None)
