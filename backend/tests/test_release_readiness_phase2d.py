"""Unit tests for Phase 2D release-readiness (plan §4.2)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.governance.readiness_gate import evaluate_readiness_gate


# ---------------------------------------------------------------------------
# readiness_gate.evaluate_readiness_gate — pure unit tests
# ---------------------------------------------------------------------------


def _atom(type_, payload):
    return {
        "atom_id": f"atom_{type_}_{hash(str(payload)) & 0xffff}",
        "type": type_,
        "summary": payload.get("summary"),
        "payload": payload,
    }


def _bundle(operating=None, business=None, ownership=None):
    return {
        "operating": operating or {},
        "business": business or {},
        "ownership": ownership or {},
    }


def _change_with_components():
    return {
        "id": "chg_1",
        "payload": {
            "readiness_score": 78,
            "readiness_band": "yellow",
            "readiness_components": {
                "plan_checks": 0.9,
                "risk": 0.6,
                "human_review": 0.5,
                "precedent": 0.7,
            },
        },
    }


@pytest.mark.parametrize(
    "gate_name,slice_,field,block_payload,warn_payload",
    [
        ("TimeWindow", "operating", "time_windows", {"freeze": True}, {"status": "restricted"}),
        ("Capacity", "operating", "capacity", {"utilization_pct": 99}, {"utilization_pct": 85}),
        ("SloBudget", "operating", "slo_budgets", {"budget_burned_pct": 100}, {"budget_burned_pct": 80}),
        ("CustomerCommitment", "business", "commitments", {"status": "breach"}, {"status": "at_risk"}),
        ("Canary", "operating", "canaries", {"status": "failed"}, {"status": "degraded"}),
        ("Performance", "operating", "performance", {"delta_pct": 20}, {"delta_pct": 5}),
    ],
)
def test_individual_gate_block_and_warn(
    gate_name, slice_, field, block_payload, warn_payload
):
    bundle = _bundle(**{slice_: {field: [_atom(field, block_payload)]}})
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=None,
        bundle_envelope=bundle,
    )
    gate = next(g for g in result["gates"] if g["name"] == gate_name)
    assert gate["status"] == "block"
    assert gate_name in result["failing_gates"]
    assert result["status"] == "block"

    bundle = _bundle(**{slice_: {field: [_atom(field, warn_payload)]}})
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=None,
        bundle_envelope=bundle,
    )
    gate = next(g for g in result["gates"] if g["name"] == gate_name)
    assert gate["status"] == "warn"


def test_oncall_gate_uses_ownership_slice():
    bundle = _bundle(ownership={"on_call": [_atom("on_call", {"status": "unstaffed"})]})
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=None,
        bundle_envelope=bundle,
    )
    gate = next(g for g in result["gates"] if g["name"] == "OnCall")
    assert gate["status"] == "block"


def test_empty_bundle_returns_unknown_status():
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=None,
        bundle_envelope=None,
    )
    assert result["status"] == "unknown"
    assert all(g["status"] == "unknown" for g in result["gates"])


def test_components_pulled_from_change_payload():
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=_change_with_components(),
        bundle_envelope=None,
    )
    names = [c["name"] for c in result["components"]]
    assert names == ["plan_checks", "risk", "human_review", "precedent"]
    weights = [c["weight"] for c in result["components"]]
    assert weights == [0.40, 0.25, 0.20, 0.15]
    assert result["score"] == 78
    assert result["band"] == "yellow"


def test_worst_case_aggregation():
    bundle = _bundle(
        operating={
            "time_windows": [_atom("tw", {"freeze": False})],
            "capacity": [_atom("cap", {"utilization_pct": 85})],  # warn
        }
    )
    result = evaluate_readiness_gate(
        org_id=1,
        change_id="chg_1",
        change=None,
        bundle_envelope=bundle,
    )
    assert result["status"] == "warn"
    assert "Capacity" in result["warning_gates"]


# ---------------------------------------------------------------------------
# compute_deployment_outcomes — DeployAtom-first path + fallback
# ---------------------------------------------------------------------------


def test_compute_deployment_outcomes_prefers_deploy_atoms():
    from services.governance import risk_scoring

    fake = AsyncMock(
        return_value={
            "items": [
                {
                    "atom_id": "dep_1",
                    "payload": {
                        "pr_number": 42,
                        "repo": "acme/web",
                        "environment": "prod",
                        "version": "v1.2.3",
                        "deployed_at": "2026-01-01T00:00:00Z",
                    },
                }
            ]
        }
    )
    db = SimpleNamespace(query=lambda *a, **k: SimpleNamespace())
    result = risk_scoring.compute_deployment_outcomes(
        db=db,
        org_id=7,
        period_days=30,
        limit=25,
        fetch_deploy_atoms=fake,
    )
    assert result["source"] == "brain_deploy_atoms"
    assert result["items"][0]["pr_number"] == 42
    assert result["items"][0]["version"] == "v1.2.3"


def test_compute_deployment_outcomes_falls_back_to_pr_analysis_run(monkeypatch):
    """When the DeployAtom call returns nothing the function must fall
    back to the SQL path so the dashboard isn't blank."""
    from services.governance import risk_scoring

    empty_bridge = AsyncMock(return_value={"items": []})

    # Stub out the SQL query so we don't need a real DB.
    class _StubQuery:
        def join(self, *a, **k):
            return self

        def filter(self, *a, **k):
            return self

        def order_by(self, *a, **k):
            return self

        def limit(self, *a, **k):
            return self

        def all(self):
            return []

    db = SimpleNamespace(query=lambda *a, **k: _StubQuery())
    result = risk_scoring.compute_deployment_outcomes(
        db=db,
        org_id=7,
        period_days=30,
        limit=25,
        fetch_deploy_atoms=empty_bridge,
    )
    assert result["source"] == "pr_analysis_run"
    assert result["items"] == []


# ---------------------------------------------------------------------------
# change_view bundle envelope test
# ---------------------------------------------------------------------------


def _import_change_view():
    """Brain assembler ships as a separate package; tolerate missing path."""
    import os
    import sys

    for sub in ("brain/assembler", "brain/core"):
        p = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", sub))
        if p not in sys.path:
            sys.path.insert(0, p)
    try:
        from brain_assembler.strategies.change_view import _populate_bundle  # type: ignore
    except ModuleNotFoundError:
        pytest.skip("brain_assembler not importable in this environment")
    return _populate_bundle


def test_change_view_populate_bundle_routes_atom_types_correctly():
    """The bucketiser used by both change_view + pr_review strategies
    must place each atom in the right typed block."""
    _populate_bundle = _import_change_view()

    items = [
        SimpleNamespace(atom_id="t1", type="threat", summary="threat", score=0.9, payload={}),
        SimpleNamespace(atom_id="r1", type="rfc", summary="rfc", score=0.9, payload={}),
        SimpleNamespace(atom_id="d1", type="deploy", summary="deploy", score=0.9, payload={}),
        SimpleNamespace(atom_id="c1", type="customer", summary="cust", score=0.9, payload={}),
        SimpleNamespace(atom_id="ev", type="evidence", summary="ev", score=0.9, payload={}),
    ]
    bundle = _populate_bundle(org_id=1, change=None, items=items)
    assert any(a["atom_id"] == "t1" for a in bundle.security.threats)
    assert any(a["atom_id"] == "r1" for a in bundle.history.rfcs)
    assert any(a["atom_id"] == "d1" for a in bundle.operating.deploys)
    assert any(a["atom_id"] == "c1" for a in bundle.business.customers)
    assert any(a["atom_id"] == "ev" for a in bundle.compliance.evidence)


def test_change_view_populate_bundle_records_change_in_work_block():
    _populate_bundle = _import_change_view()
    change = {"id": "chg_1", "title": "Add auth", "payload": {"status": "open"}}
    bundle = _populate_bundle(org_id=1, change=change, items=[])
    assert len(bundle.work.changes) == 1
    assert bundle.work.changes[0]["atom_id"] == "chg_1"
    assert bundle.work.changes[0]["payload"]["status"] == "open"


# ---------------------------------------------------------------------------
# change_edge_linker GATED_BY emission
# ---------------------------------------------------------------------------


def _import_change_edge_linker():
    """The linkers package ships as a separate service. Try both the
    in-repo layout (linkers.linkers.change_edge_linker) and the
    installed layout (linkers.change_edge_linker)."""
    import os
    import sys

    p = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "brain", "linkers"))
    if p not in sys.path:
        sys.path.insert(0, p)
    try:
        from linkers.linkers.change_edge_linker import ChangeEdgeLinker  # type: ignore
        return ChangeEdgeLinker
    except ModuleNotFoundError:
        try:
            from linkers.change_edge_linker import ChangeEdgeLinker  # type: ignore
            return ChangeEdgeLinker
        except ModuleNotFoundError:
            pytest.skip("linkers package not importable in this environment")


@pytest.mark.asyncio
async def test_change_edge_linker_emits_gated_by_edges():
    ChangeEdgeLinker = _import_change_edge_linker()

    linker = ChangeEdgeLinker()
    atom = {
        "id": "gate_1",
        "type": "slo_budget",
        "org_id": 7,
        "event_time": "2026-01-01T00:00:00Z",
        "payload": {"service": "checkout", "burned_pct": 80},
    }

    neo_path = ChangeEdgeLinker.__module__ + ".neo"
    with patch(neo_path) as fake_neo:
        fake_neo.write = AsyncMock(return_value=2)
        await linker.link(atom)

        assert fake_neo.write.called
        # The first (and only) write call should target the GATED_BY MERGE.
        call = fake_neo.write.call_args
        cypher = call.args[0]
        params = call.args[1]
        assert "GATED_BY" in cypher
        assert params["gate_type"] == "slo_budget"
        assert "checkout" in params["tokens"]


@pytest.mark.asyncio
async def test_change_edge_linker_ignores_gate_without_scope():
    ChangeEdgeLinker = _import_change_edge_linker()
    linker = ChangeEdgeLinker()
    atom = {
        "id": "gate_2",
        "type": "capacity",
        "org_id": 7,
        "event_time": "2026-01-01T00:00:00Z",
        "payload": {},  # no scope tokens
    }
    neo_path = ChangeEdgeLinker.__module__ + ".neo"
    with patch(neo_path) as fake_neo:
        fake_neo.write = AsyncMock(return_value=0)
        await linker.link(atom)
        assert not fake_neo.write.called
