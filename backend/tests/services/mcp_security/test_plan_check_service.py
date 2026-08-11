import json
import uuid

import pytest

from services.mcp_security.decision_store import DecisionRecord, append
from services.mcp_security.plan_check_service import run_secure_plan_check


def test_synthetic_context_when_context_id_none(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "incomplete",
            "missing_controls": ["authn_dependency"],
            "insecure_controls": [],
            "security_findings": [],
            "evidence": {"authn_dependency": "missing"},
        },
    )
    res = run_secure_plan_check(user_id=1, org_id=1, project_id=2, plan="plan", context_id=None)
    assert res["status"] == "incomplete"
    assert "authn_dependency" in res["missing_controls"]
    payload = json.loads(stub_run_json_agent.calls[0]["user_message"])
    assert payload["required_controls"]
    assert payload["control_context"][0]["intent"]


def test_returns_missing_controls_for_idor_plan(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "incomplete",
            "missing_controls": ["per_object_authz", "state_precondition"],
            "insecure_controls": [],
            "security_findings": [],
            "evidence": {"per_object_authz": "missing", "state_precondition": "missing"},
        },
    )
    res = run_secure_plan_check(user_id=1, org_id=1, project_id=2, plan="plan", context_id=None)
    assert "per_object_authz" in res["missing_controls"]
    assert "state_precondition" in res["missing_controls"]
    assert res["suggested_pattern_text"] != ""


def test_returns_insecure_controls_when_plan_is_spoofable(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "insecure",
            "missing_controls": [],
            "insecure_controls": ["per_object_authz"],
            "security_findings": [
                "per_object_authz is insecure because the plan trusts User-Agent instead of a verified server-side identity."
            ],
            "evidence": {
                "per_object_authz": "Uses User-Agent, which is attacker-controlled and does not authorize access to a specific object."
            },
        },
    )
    res = run_secure_plan_check(
        user_id=1,
        org_id=1,
        project_id=2,
        plan="I will enforce per_object_authz by checking whether the User-Agent contains admin.",
        context_id=None,
    )
    assert res["status"] == "insecure"
    assert res["missing_controls"] == []
    assert res["insecure_controls"] == ["per_object_authz"]
    assert res["security_findings"]
    assert "User-Agent" in res["evidence"]["per_object_authz"]
    assert res["suggested_pattern_text"] != ""


def test_llm_failure_returns_complete_low_confidence(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response("secure_plan_critic", Exception("LLM Error"))
    res = run_secure_plan_check(user_id=1, org_id=1, project_id=2, plan="plan", context_id=None)
    assert res["status"] == "complete"
    assert res["confidence"] == "low"
    assert len(res["missing_controls"]) == 0
    assert res["insecure_controls"] == []
    assert res["security_findings"] == []
    assert res["evidence"] == {}


def test_decision_suppression_drops_missing_control(stub_run_json_agent, tmp_workspace):
    rec = DecisionRecord(
        record_id=str(uuid.uuid4()),
        decision="false_positive",
        category="authn_dependency",
        where="plan",
        justification="test",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        created_at="2026-04-20T12:00:00Z",
        created_by_user_id=1,
        project_id=2,
    )
    append(rec, org_id=1, project_id=2, zero_config=False)

    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "incomplete",
            "missing_controls": ["authn_dependency"],
            "insecure_controls": [],
            "security_findings": [],
            "evidence": {"authn_dependency": "missing"},
        },
    )
    res = run_secure_plan_check(user_id=1, org_id=1, project_id=2, plan="plan", context_id=None)
    # Plan check does NOT use decision_store suppression for missing controls.
    # The test verifies that suppression mask does NOT affect plan_check.
    assert "authn_dependency" in res["missing_controls"]
