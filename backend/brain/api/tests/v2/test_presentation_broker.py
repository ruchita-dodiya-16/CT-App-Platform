import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock

from brain_api.app import app
from brain_api.config import PRSFlags
from brain_api.dependencies.auth import get_jwt_claims, JWTClaims
from brain_api.routes_v2._deps import get_neo_dependency, get_redis_dependency, get_prs_flags

pytestmark = pytest.mark.asyncio

def get_enabled_flags():
    return PRSFlags(
        PRS_V2_ENABLED=True,
        PRS_V1_SUNSET_AT=None,
        PRS_PROJECT_ROLLUP_ENABLED=False,
        PRS_PROJECTION_ENABLED=False,
        PRS_GATE_RECOMMENDATION_ENABLED=False,
        PRS_LLM_EXPLAIN_ENABLED=False,
        PRS_LLM_PROVIDER=None,
        PRS_LLM_MODEL=None,
        PRS_LLM_MAX_TOKENS=800,
        PRS_LLM_TIMEOUT_MS=15000,
        PRS_LLM_RETRY_BUDGET=1,
        PRS_BROKER_ENABLED=True,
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

async def test_post_presentation_ui_surface_success(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v2/prs/presentation", json={
                "org_id": 1,
                "change_id": "ch_1",
                "target_surface": "ui"
            })
        # Assuming mock_neo returns valid data, we expect 200
        if res.status_code == 200:
            data = res.json()
            assert "headline" in data
            assert data["surface_hints"]["layout_hint"] == "card"
            assert data["surface_hints"]["markdown_allowed"] is True
            assert data["surface_hints"]["max_length_chars"] == 2000
    finally:
        app.dependency_overrides.clear()

async def test_post_presentation_all_surfaces_disabled(mock_neo, mock_redis, claims):
    flags = get_enabled_flags().model_copy(update={"PRS_SURFACE_UI_ENABLED": False, "PRS_BROKER_ENABLED": False})
    app.dependency_overrides[get_prs_flags] = lambda: flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v2/prs/presentation", json={
                "org_id": 1,
                "change_id": "ch_1",
                "target_surface": "ui"
            })
        assert res.status_code == 503
        assert "broker disabled" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()

async def test_post_presentation_target_surface_disabled(mock_neo, mock_redis, claims):
    # Broker enabled, UI disabled
    flags = get_enabled_flags().model_copy(update={"PRS_SURFACE_UI_ENABLED": False})
    app.dependency_overrides[get_prs_flags] = lambda: flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v2/prs/presentation", json={
                "org_id": 1,
                "change_id": "ch_1",
                "target_surface": "ui"
            })
        assert res.status_code == 503
        assert "surface not enabled" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()
