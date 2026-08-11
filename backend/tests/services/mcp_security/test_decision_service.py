import pytest

from services.mcp_security.decision_service import record_decision
from services.mcp_security.decision_store import list as list_decisions
from services.mcp_security.errors import MCPSecurityError


def test_round_trip(tmp_workspace):
    res = record_decision(
        user_id=1,
        org_id=1,
        project_id=2,
        decision="accepted_risk",
        category="broken_object_auth",
        where="routes/appt.py:L42",
        justification="test",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
    )
    assert "record_id" in res
    assert "stored_at" in res

    recs = list_decisions(org_id=1, project_id=2, zero_config=False)
    assert len(recs) == 1
    assert recs[0]["record_id"] == res["record_id"]


def test_normalizes_live_decision_alias_and_graph_location(tmp_workspace):
    res = record_decision(
        user_id=1,
        org_id=1,
        project_id=2,
        decision="accepted_risk",
        category="idor",
        where="routes/appt.py:4-6",
        justification="Synthetic live decision accepts the graph-review finding.",
        peril={"P": 1, "E": 1, "R": 1, "I": 1, "L": 1, "total": 5},
    )
    assert "record_id" in res

    recs = list_decisions(org_id=1, project_id=2, zero_config=False)
    assert recs[0]["category"] == "broken_object_auth"
    assert recs[0]["where"] == "routes/appt.py:L4-L6"


def test_invalid_peril_total_raises_400(tmp_workspace):
    with pytest.raises(MCPSecurityError) as exc:
        record_decision(
            user_id=1,
            org_id=1,
            project_id=2,
            decision="accepted_risk",
            category="broken_object_auth",
            where="routes/appt.py:L42",
            justification="test",
            peril={"P": 1, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        )
    assert exc.value.status_code == 400


def test_invalid_where_format_raises_400(tmp_workspace):
    with pytest.raises(MCPSecurityError) as exc:
        record_decision(
            user_id=1,
            org_id=1,
            project_id=2,
            decision="accepted_risk",
            category="broken_object_auth",
            where="invalid",
            justification="test",
            peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        )
    assert exc.value.status_code == 400


def test_oversize_justification_raises_400(tmp_workspace):
    with pytest.raises(MCPSecurityError) as exc:
        record_decision(
            user_id=1,
            org_id=1,
            project_id=2,
            decision="accepted_risk",
            category="broken_object_auth",
            where="routes/appt.py:L42",
            justification="a" * (4 * 1024 + 1),
            peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        )
    assert exc.value.status_code == 400


def test_idempotent_same_where_category_replaces_prior(tmp_workspace):
    record_decision(
        user_id=1,
        org_id=1,
        project_id=2,
        decision="accepted_risk",
        category="broken_object_auth",
        where="routes/appt.py:L42",
        justification="test1",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
    )
    record_decision(
        user_id=1,
        org_id=1,
        project_id=2,
        decision="false_positive",
        category="broken_object_auth",
        where="routes/appt.py:L42",
        justification="test2",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
    )
    recs = list_decisions(org_id=1, project_id=2, zero_config=False)
    assert len(recs) == 1
    assert recs[0]["decision"] == "false_positive"
