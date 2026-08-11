from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock

from brain_api.app import app
from brain_api.config import PRSFlags
from brain_api.dependencies.auth import get_jwt_claims, JWTClaims
from brain_api.routes_v2._deps import get_neo_dependency, get_redis_dependency, get_prs_flags
from brain_api.services.prs_v1_shim import (
    _fetch_payloads_and_changes_for_ids,
    _reasons_to_driver_facts,
    get_project_timeseries_service,
)
from brain_core.atoms.readiness import ReadinessReason

pytestmark = pytest.mark.asyncio

def get_enabled_flags():
    return PRSFlags(
        PRS_V2_ENABLED=True,
        PRS_V1_SUNSET_AT=None,
        PRS_PROJECT_ROLLUP_ENABLED=True,
        PRS_PROJECTION_ENABLED=True,
        PRS_GATE_RECOMMENDATION_ENABLED=True,
        PRS_LLM_EXPLAIN_ENABLED=False,
        PRS_LLM_PROVIDER=None,
        PRS_LLM_MODEL=None,
        PRS_LLM_MAX_TOKENS=800,
        PRS_LLM_TIMEOUT_MS=15000,
        PRS_LLM_RETRY_BUDGET=1,
        PRS_BROKER_ENABLED=False,
        PRS_SURFACE_UI_ENABLED=True,
        PRS_SURFACE_PR_COMMENT_ENABLED=False,
        PRS_SURFACE_SLACK_ENABLED=False,
        PRS_SURFACE_CI_ENABLED=False,
        PRS_SURFACE_MCP_ENABLED=False,
        PRS_SIGNAL_SINK_ENABLED=False,
        PRS_SIGNAL_PROJECTOR_ENABLED=False,
        PRS_OUTCOME_JOINER_ENABLED=False,
        PRS_OUTCOME_JOIN_INTERVAL_S=300,
        PRS_ACTIVE_LEARNING_ENABLED=False,
        PRS_WEIGHTS_CALIBRATION_ENABLED=False,
        PRS_WEIGHTS_PROMOTION_ENABLED=False,
        BRAIN_INTERNAL_DB_DSN=None,
    )

async def test_get_project_readiness_v2(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        # Note: testing exact endpoint wiring. The math is tested in test_project_prs_math.py
        # Here we just verify the endpoint returns 200 or handles the request properly.
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/projects/proj_1/readiness?window=14d")
        # Depending on mock DB response, it might be 404 if no changes found, but it shouldn't 500
        assert res.status_code in [200, 404]
    finally:
        app.dependency_overrides.clear()

async def test_get_project_projection_v2(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/projects/proj_1/readiness/projection?change_id=ch_1")
        assert res.status_code in [200, 404]
    finally:
        app.dependency_overrides.clear()

async def test_get_project_timeseries_v2(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/projects/proj_1/readiness/timeseries?view=sprint&from=2026-05-01&to=2026-05-20")
        assert res.status_code in [200, 404]
    finally:
        app.dependency_overrides.clear()


async def test_prefetch_query_keeps_explicit_org_predicates():
    neo = AsyncMock()
    neo.run_read.return_value = []

    await _fetch_payloads_and_changes_for_ids(
        neo,
        org_id=1,
        change_ids=["ch_1"],
    )

    query = neo.run_read.await_args.args[0]
    assert "WHERE c.org_id = $org_id" in query
    assert "WHERE n.org_id = $org_id" in query


async def test_project_timeseries_query_selects_band(monkeypatch, claims):
    mock_aw = AsyncMock()
    mock_aw.pool.fetch.return_value = []
    monkeypatch.setattr(
        "brain_api.services.prs_v1_shim.audit_writer",
        AsyncMock(return_value=mock_aw),
    )

    await get_project_timeseries_service(
        project_id="proj_1",
        claims=claims,
        view="sprint",
        from_=date(2026, 5, 1),
        to=date(2026, 5, 20),
    )

    query = mock_aw.pool.fetch.await_args.args[0]
    assert "SELECT change_id, score, band, confidence" in query


def test_reason_driver_facts_no_longer_require_component_field():
    facts = _reasons_to_driver_facts(
        [
            ReadinessReason(
                code="ci_missing_for_change",
                severity="high",
                polarity="negative",
                weight_contrib=0.13,
                evidence="CI is required but missing.",
            )
        ]
    )

    assert facts[0].component == "ci"
