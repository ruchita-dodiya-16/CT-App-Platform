import pytest

from services.mcp_security.fp_suppression import Candidate, suppress


def test_orm_parameterized_drops_input_tampering():
    cand = Candidate(
        category="input_tampering",
        where="routes/appt.py:L42",
        rationale_short="test",
        evidence_lines=[42],
        pre_scan_signals={"orm_parameterized": True},
    )
    res = suppress(candidates=[cand], decisions_mask=set(), repo_signals={})
    assert len(res) == 0


def test_bearer_only_drops_csrf_missing():
    cand = Candidate(
        category="csrf_missing",
        where="routes/appt.py:L42",
        rationale_short="test",
        evidence_lines=[42],
        pre_scan_signals={"bearer_auth_in_diff": True, "cookie_auth_in_diff": False},
    )
    res = suppress(candidates=[cand], decisions_mask=set(), repo_signals={})
    assert len(res) == 0


def test_decisions_mask_drops_prior():
    cand = Candidate(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        rationale_short="test",
        evidence_lines=[42],
        pre_scan_signals={},
    )
    res = suppress(candidates=[cand], decisions_mask={("routes/appt.py:L42", "broken_object_auth")}, repo_signals={})
    assert len(res) == 0


def test_dead_code_drops_any_category():
    cand = Candidate(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        rationale_short="test",
        evidence_lines=[42],
        pre_scan_signals={"dead_code": True},
    )
    res = suppress(candidates=[cand], decisions_mask=set(), repo_signals={})
    assert len(res) == 0
