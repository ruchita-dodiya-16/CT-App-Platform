"""Check 2b — every MCP security tool fork-emits a GovernanceTraceAtom.

Plan §8 acceptance criterion: ``every MCP security tool ... emits a
GovernanceTraceAtom on verdict``.

This is exercised end-to-end with a live FastAPI TestClient in
``backend/tests/api/test_mcp_security_brain_wiring.py``. That test
file requires the platform conftest (Postgres + the full FastAPI app)
and is part of the suite we run in the integration phase.

Here we add a deterministic *structural* assertion that does not need
the full app: every tool route source must call ``_emit_governance_trace``
(which wraps ``fork_emit_governance_verdict``) and the
``decision_service`` must call it too (it's invoked from the service
layer, not the route). The structural check guards against a regress
where a future refactor strips the emit while leaving the route
otherwise working.
"""

from __future__ import annotations

from pathlib import Path

import pytest


_BACKEND_ROOT = Path(__file__).resolve().parents[2]

_ROUTE = _BACKEND_ROOT / "api" / "v1" / "routes" / "mcp_security.py"
_DECISION_SVC = (
    _BACKEND_ROOT / "services" / "mcp_security" / "decision_service.py"
)

# The 7 MCP tools called out in plan §5. ``record_security_decision``
# emits from the service layer (line below); the other 6 emit at the
# route layer via ``_emit_governance_trace``.
_ROUTE_TOOLS = {
    "secure_intent",
    "secure_plan_check",
    "secure_diff_review",
    "secure_graph_review",
    "verify_dependencies",
    "report_agent_trace",
}


def test_mcp_route_emits_governance_trace_for_each_tool() -> None:
    """Every of the 6 route-level MCP tools calls _emit_governance_trace.

    We assert by counting ``tool="<name>"`` occurrences in the route
    source so a future refactor that renames the helper still flags a
    drop in coverage.
    """
    src = _ROUTE.read_text("utf-8")
    assert "_emit_governance_trace(" in src, (
        "route module no longer wraps fork_emit_governance_verdict"
    )
    missing: list[str] = []
    for tool in sorted(_ROUTE_TOOLS):
        marker = f'tool="{tool}"'
        if marker not in src:
            missing.append(tool)
    assert not missing, (
        f"MCP route does not emit governance trace for: {missing}"
    )


def test_record_decision_service_emits_decision_and_verdict() -> None:
    """The record_decision service emits BOTH a DecisionAtom and a verdict atom.

    Plan §5: ``record_security_decision — fork-emit DecisionAtom +
    GovernanceTraceAtom``. Without this dual emit the recurrence
    detector never sees TP/FP outcomes.
    """
    src = _DECISION_SVC.read_text("utf-8")
    # Two distinct emits (decision + verdict)
    assert src.count("_brain_emit_verdict(") >= 2, src.count("_brain_emit_verdict(")
    assert '"kind": "decision"' in src
    assert '"kind": "verdict"' in src
    assert "mcp.record_security_decision" in src


def test_fork_emit_helper_exposes_governance_verdict() -> None:
    """The bridge helper used by the routes is a real exported symbol."""
    pytest.importorskip("services")
    from services.brain_bridge import fork_emit_governance_verdict
    assert callable(fork_emit_governance_verdict)


def test_governance_route_emits_verdict() -> None:
    """``/v1/governance/analyze`` also fork-emits a verdict (plan §6 fix)."""
    gov_route = _BACKEND_ROOT / "api" / "v1" / "routes" / "governance.py"
    src = gov_route.read_text("utf-8")
    assert "_brain_emit_verdict(" in src, (
        "governance.analyze no longer fork-emits a GovernanceTraceAtom"
    )
    assert "enrich_governance_response" in src
