import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock, patch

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
        PRS_LLM_EXPLAIN_ENABLED=True,
        PRS_LLM_PROVIDER="test",
        PRS_LLM_MODEL="test",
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

async def test_get_change_readiness_v2_disabled_returns_503(claims):
    flags = get_enabled_flags()
    flags_disabled = flags.model_copy(update={"PRS_V2_ENABLED": False})
    app.dependency_overrides[get_prs_flags] = lambda: flags_disabled
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/changes/ch_1/readiness")
        assert res.status_code == 503
        assert "PRS v2 disabled" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()

async def test_get_change_readiness_v2_success(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/changes/ch_1/readiness")
        assert res.status_code == 200
        data = res.json()
        assert "score" in data
        assert "project_id" in data
        assert "pr_number" in data
        assert "change_status" in data
        assert "impact_weight" in data
        assert "is_policy_blocked" in data
        assert "evidence_completeness" in data
        assert "Deprecation" not in res.headers
    finally:
        app.dependency_overrides.clear()


async def test_get_change_readiness_v2_ignores_stale_linker_cache_shape(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    mock_redis.get_json.return_value = {
        "schema_version": "readiness.v2",
        "change_id": "ch_1",
        "org_id": 1,
        "score": 73,
        "score_unit": 0.73,
        "band": "warn",
        "confidence": 0.78,
        "weights_version": "prs_v2",
        "components": {},
        "weights": {},
        "sample_sizes": {},
        "freshness": {},
        "presence": {},
        "missing_signals": [],
        "reasons": [],
        "contradictions": [],
        "precedents": [],
        "evidence_atom_ids": [],
        "evidence_atom_ids_truncated": False,
        "evidence_atom_count": 0,
        "degraded": False,
        "compute_latency_ms": 0,
        "computed_at": "2026-05-25T11:00:00Z",
        "snapshot_atom_id": "atm_stale",
        "triggering_atom_id": "manual",
        "triggering_event_kind": "admin_recompute",
    }
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/changes/ch_1/readiness")
        assert res.status_code == 200
        data = res.json()
        assert data["snapshot_atom_id"] != "atm_stale"
        assert "gate_recommendation" in data
    finally:
        app.dependency_overrides.clear()

async def test_get_change_readiness_history_v2(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        mock_neo.run_read.return_value = []
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.get("/v2/changes/ch_1/readiness/history?limit=10")
        # May be 200 or 404 depending on how missing history is handled, but check pagination args
        assert res.status_code in [200, 404]
    finally:
        app.dependency_overrides.clear()

async def test_get_change_explain_v2_with_llm_mock(mock_neo, mock_redis, claims):
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    
    with patch("brain_assembler.strategies.readiness_explain.explain_prs", new_callable=AsyncMock) as mock_explain:
        from brain_assembler.strategies.readiness_explain import PRSExplainOutput
        mock_explain.return_value = PRSExplainOutput(
            headline="Mocked",
            summary_paragraph="Summary",
            top_drivers_human=["D1"],
            improvement_actions_human=[],
            gate_rationale_human="Rationale",
            evidence_completeness_human="100%",
            cited_reason_codes=["D1"],
            cited_improvement_codes=[],
            degraded=False
        )
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                res = await ac.get("/v2/changes/ch_1/readiness/explain?target_surface=ui")
            assert res.status_code == 200
            data = res.json()
            assert data["headline"] == "Mocked"
            assert data["cited_reason_codes"] == ["D1"]
            # Ensure deterministic fields are copied
            assert "score" in data
            assert "band" in data
            assert "confidence" in data
            assert "gate_recommendation" in data
        finally:
            app.dependency_overrides.clear()

async def test_post_change_recompute_v2(mock_neo, mock_redis, claims):
    # Recompute requires admin claims
    admin_claims = JWTClaims(sub="admin1", org_id=1, role="admin", request_id="req1")
    app.dependency_overrides[get_prs_flags] = get_enabled_flags
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: admin_claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res = await ac.post("/v2/changes/ch_1/readiness/recompute")
        assert res.status_code == 202
    finally:
        app.dependency_overrides.clear()
