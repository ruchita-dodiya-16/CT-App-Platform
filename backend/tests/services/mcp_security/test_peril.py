import pytest

from services.mcp_security.peril import score, verdict_from_total


def test_sqli_worked_example_total_ge_11():
    res = score(category="secrets_in_code", pre_scan_signals={}, repo_signals={}, is_production_critical=False)
    assert res["total"] >= 11


def test_idor_worked_example_block():
    res = score(category="broken_object_auth", pre_scan_signals={}, repo_signals={}, is_production_critical=True)
    assert res["total"] >= 8
    assert verdict_from_total(res["total"]) == "block"


def test_password_hash_logging_total_le_3():
    res = score(category="insecure_logging", pre_scan_signals={}, repo_signals={}, is_production_critical=False)
    assert res["total"] <= 3


def test_admin_stats_weak_crypto_total_le_5():
    res = score(category="weak_crypto", pre_scan_signals={}, repo_signals={}, is_production_critical=False)
    assert res["total"] <= 5


def test_csrf_bearer_total_le_2():
    from services.mcp_security.fp_suppression import Candidate, suppress

    cand = Candidate(
        category="csrf_missing",
        where="routes/appt.py:L42",
        rationale_short="test",
        evidence_lines=[42],
        pre_scan_signals={"bearer_auth_in_diff": True, "cookie_auth_in_diff": False},
    )
    res = suppress(candidates=[cand], decisions_mask=set(), repo_signals={})
    assert len(res) == 0


def test_production_critical_boost_adds():
    res1 = score(category="weak_crypto", pre_scan_signals={}, repo_signals={}, is_production_critical=False)
    res2 = score(category="weak_crypto", pre_scan_signals={}, repo_signals={}, is_production_critical=True)
    assert res2["total"] > res1["total"]
    assert res2["P"] == min(3, res1["P"] + 1)
    assert res2["E"] == min(3, res1["E"] + 0)
    assert res2["R"] == min(3, res1["R"] + 1)
    assert res2["I"] == min(3, res1["I"] + 1)
    assert res2["L"] == min(3, res1["L"] + 0)
