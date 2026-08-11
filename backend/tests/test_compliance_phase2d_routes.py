"""Unit tests for Phase 2D compliance-dashboard endpoints (plan §4.1)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.v1.routes import compliance as compliance_routes
from api.v1.schemas.compliance import (
    AccessReviewRequest,
    CommitmentsRequest,
    ComplianceFramework,
    DataFlowsRequest,
    ExceptionsRequest,
    GapsDetailRequest,
)


@pytest.fixture(autouse=True)
def _enable_compliance(monkeypatch):
    """Make every test see the compliance flag as enabled."""
    monkeypatch.setattr(
        compliance_routes,
        "_brain_flags",
        SimpleNamespace(compliance=True, nl_query=True),
    )


@pytest.mark.asyncio
async def test_commitments_route_forwards_bridge_response(monkeypatch):
    async def fake_bridge(*, org_id, period, customer_id=None, jwt=None):
        assert org_id == 7
        assert period == "30d"
        return {
            "period": period,
            "items": [
                {
                    "commitment_id": "com_1",
                    "customer_id": "cust_1",
                    "title": "99.95% uptime",
                    "evidence_status": "met",
                }
            ],
            "groups": [
                {"customer_id": "cust_1", "commitments": []},
            ],
            "count": 1,
            "chain_hash": "hash",
        }

    monkeypatch.setattr(compliance_routes, "compliance_commitments", fake_bridge)
    response = await compliance_routes.list_commitments(
        CommitmentsRequest(period="30d"),
        org_id=7,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert response.count == 1
    assert response.items[0].commitment_id == "com_1"
    assert response.chain_hash == "hash"


@pytest.mark.asyncio
async def test_access_review_surfaces_revocations(monkeypatch):
    payload = {
        "period": "90d",
        "unused_threshold_days": 60,
        "access_grants": [
            {"atom_id": "grant_1", "type": "access_grant", "principal": "alice"}
        ],
        "jit_access": [],
        "suggested_revocations": [
            {
                "atom_id": "grant_1",
                "type": "access_grant",
                "principal": "alice",
                "unused_days": 75,
            }
        ],
        "count": 1,
    }

    async def fake_bridge(**_kw):
        return payload

    monkeypatch.setattr(compliance_routes, "compliance_access_review", fake_bridge)
    response = await compliance_routes.list_access_review(
        AccessReviewRequest(period="90d", unused_threshold_days=60),
        org_id=7,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert response.suggested_revocations[0].unused_days == 75
    assert response.count == 1


@pytest.mark.asyncio
async def test_exceptions_route_filters_expired_via_bridge(monkeypatch):
    async def fake_bridge(*, org_id, framework=None, include_expired=False, jwt=None):
        assert org_id == 7
        return {
            "framework": framework,
            "include_expired": include_expired,
            "items": [
                {
                    "exception_id": "exc_1",
                    "policy_id": "p_1",
                    "framework": "soc2",
                    "expires_at": "2026-12-31T00:00:00Z",
                    "is_expired": False,
                }
            ],
            "count": 1,
        }

    monkeypatch.setattr(compliance_routes, "compliance_exceptions", fake_bridge)
    response = await compliance_routes.list_exceptions(
        ExceptionsRequest(framework="soc2", include_expired=False),
        org_id=7,
        user={},
        _ctx=None,
    )
    assert response.items[0].exception_id == "exc_1"
    assert response.include_expired is False


@pytest.mark.asyncio
async def test_gaps_detail_accepts_old_coverage_envelope(monkeypatch):
    """Brain may return the older coverage envelope on first deploy."""
    legacy = {
        "framework": "soc2",
        "since": "90d",
        "controls": [{"control_id": "CC6.1", "coverage_pct": 80.0}],
        "overall_coverage_pct": 80.0,
    }

    async def fake_bridge(**_kw):
        return legacy

    monkeypatch.setattr(compliance_routes, "compliance_gaps_detail", fake_bridge)
    response = await compliance_routes.list_gaps_detail(
        GapsDetailRequest(framework=ComplianceFramework.SOC2, since="90d"),
        org_id=7,
        user={},
        _ctx=None,
    )
    # The new shape has ``items`` but the bridge passed back the legacy
    # ``controls`` field instead — BrainProxyModel must preserve it.
    serialised = response.model_dump()
    assert serialised["framework"] == "soc2"
    assert serialised["since"] == "90d"
    assert serialised["items"] == []


@pytest.mark.asyncio
async def test_data_flows_route(monkeypatch):
    async def fake_bridge(*, org_id, classification=None, jwt=None):
        return {
            "classification": classification,
            "items": [
                {
                    "atom_id": "dc_1",
                    "classification": "pii",
                    "services": [{"id": "svc_1", "name": "checkout"}],
                    "service_count": 1,
                }
            ],
            "count": 1,
        }

    monkeypatch.setattr(compliance_routes, "compliance_data_flows", fake_bridge)
    response = await compliance_routes.list_data_flows(
        DataFlowsRequest(classification="pii"),
        org_id=7,
        user={},
        _ctx=None,
    )
    assert response.items[0].classification == "pii"
    assert response.items[0].services[0].name == "checkout"


@pytest.mark.asyncio
async def test_routes_return_503_envelope_when_bridge_is_none(monkeypatch):
    monkeypatch.setattr(compliance_routes, "compliance_commitments", None)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await compliance_routes.list_commitments(
            CommitmentsRequest(),
            org_id=7,
            user={},
            _ctx=None,
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] in {"feature_disabled", "brain_unavailable"}


def test_control_map_includes_new_atom_types():
    """Plan §4.1 #5: SOC2 CC6 / ISO A.8.16 / EU AI Act Annex IV must hit
    Cypher that queries the new atom types."""
    # brain_api ships in a separate package; add it to sys.path so this
    # test runs from inside the platform container without modifying
    # PYTHONPATH globally.
    import os
    import sys

    brain_api_root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "brain", "api")
    )
    if brain_api_root not in sys.path:
        sys.path.insert(0, brain_api_root)

    try:
        from brain_api.compliance.control_map import get_mappings  # type: ignore
    except ModuleNotFoundError:
        pytest.skip("brain_api package not available in this environment")

    soc2 = get_mappings("soc2")
    iso = get_mappings("iso_27001")
    eu = get_mappings("eu_ai_act")

    def has_type(mappings, type_token: str) -> bool:
        return any(type_token in m.cypher_query for m in mappings)

    assert has_type(soc2, "access_grant")
    assert has_type(soc2, "jit_access")
    assert has_type(soc2, "policy_exception")
    assert has_type(soc2, "deploy")
    assert has_type(soc2, "release")
    assert has_type(soc2, "postmortem")

    assert has_type(iso, "deploy")
    assert has_type(iso, "build_artifact")
    assert has_type(iso, "postmortem")

    assert has_type(eu, "commitment")
    assert has_type(eu, "data_classification")
    assert has_type(eu, "sbom")
    assert has_type(eu, "release")
    assert has_type(eu, "build_artifact")
