from datetime import datetime, timezone
import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.config import PRSFlags
from brain_api.dependencies.auth import get_jwt_claims
from brain_api.routes.readiness import get_neo_dependency, get_redis_dependency
from brain_api.routes_v2._deps import get_prs_flags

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
        PRS_BROKER_ENABLED=False,
        PRS_SURFACE_UI_ENABLED=False,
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

async def test_v1_readiness_emits_deprecation_headers(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v1/changes/ch_1/readiness")
        assert res.status_code == 200
        assert res.headers.get("Deprecation") == "true"
        assert 'rel="successor-version"' in res.headers.get("Link", "")
        # Because PRS_V1_SUNSET_AT is None, no Sunset header
        assert "Sunset" not in res.headers
    finally:
        app.dependency_overrides.clear()

async def test_v1_readiness_emits_sunset_header_when_set(mock_neo, mock_redis, claims):
    sunset_time = datetime(2027, 1, 1, tzinfo=timezone.utc)
    flags = get_enabled_flags().model_copy(update={"PRS_V1_SUNSET_AT": sunset_time})
    app.dependency_overrides[get_prs_flags] = lambda: flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v1/changes/ch_1/readiness")
        assert res.status_code == 200
        assert res.headers.get("Deprecation") == "true"
        assert "Sunset" in res.headers
    finally:
        app.dependency_overrides.clear()

async def test_v1_readiness_returns_410_after_sunset(mock_neo, mock_redis, claims):
    # Set sunset in the past
    sunset_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    flags = get_enabled_flags().model_copy(update={"PRS_V1_SUNSET_AT": sunset_time})
    app.dependency_overrides[get_prs_flags] = lambda: flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v1/changes/ch_1/readiness")
        assert res.status_code == 410
        assert "PRS v1 removed" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()
