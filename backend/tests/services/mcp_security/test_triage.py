import pytest

from services.mcp_security.triage import TriageInput, evaluate


def test_leaf_tp():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": True,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "tp"
    assert res["keep"] is True


def test_leaf_fp1_not_production_reachable():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": False,
            "dead_code": False,
            "user_controlled_input": True,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "fp1"
    assert res["keep"] is False


def test_leaf_fp2_dead_code():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": True,
            "user_controlled_input": True,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "fp2"
    assert res["keep"] is False


def test_leaf_fp3_no_user_input():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": False,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "fp3"
    assert res["keep"] is False


def test_leaf_ar1_mitigations_present():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": True,
            "mitigations_present": True,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "ar1"
    assert res["keep"] is False


def test_non_input_category_not_dropped_as_fp3():
    # Secrets-in-code must NOT be dismissed for "no user-controlled input".
    cand = TriageInput(
        category="secrets_in_code",
        where="config/settings.py:L10",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": False,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "tp"
    assert res["keep"] is True


@pytest.mark.parametrize("category", ["weak_crypto", "ssrf", "insecure_logging"])
def test_non_input_categories_survive_missing_user_input(category):
    cand = TriageInput(
        category=category,
        where="svc/foo.py:L5",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": False,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["keep"] is True


def test_sql_concat_keeps_input_category_without_explicit_input_signal():
    cand = TriageInput(
        category="input_tampering",
        where="db/query.py:L20",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": False,
            "sql_concat_detected": True,
            "orm_parameterized": False,
            "mitigations_present": False,
            "business_accepted": False,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "tp"
    assert res["keep"] is True


def test_leaf_ar2_business_accepted():
    cand = TriageInput(
        category="broken_object_auth",
        where="routes/appt.py:L42",
        pre_scan_signals={
            "production_reachable": True,
            "dead_code": False,
            "user_controlled_input": True,
            "mitigations_present": False,
            "business_accepted": True,
        },
        repo_signals={},
        e8_signals={},
        is_production_critical=False,
    )
    res = evaluate(cand)
    assert res["leaf"] == "ar2"
    assert res["keep"] is False
