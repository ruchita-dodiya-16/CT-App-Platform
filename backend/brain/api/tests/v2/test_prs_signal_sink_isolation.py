import json
import pytest
from unittest.mock import AsyncMock, patch

from brain_api.config import PRSFlags
from brain_api.services.prs_signal_sink import PRSSignalSink
from brain_api.app import app


def test_isolation_no_sink_in_paths():
    for route in app.routes:
        path = getattr(route, "path", "")
        assert "prs_signal_sink" not in path


def test_isolation_openapi_schema():
    openapi_schema = app.openapi()
    schema_str = json.dumps(openapi_schema).lower()
    forbidden_tokens = [
        "signal_sink", "decision_trace", "usage_event", "outcome_joiner",
        "signal_projector", "weight_proposal", "uncertainty_sampler",
        "calibration", "projector"
    ]
    for token in forbidden_tokens:
        assert token not in schema_str, f"Forbidden token {token} found in OpenAPI schema"


@pytest.mark.asyncio
async def test_sink_observe_disabled_is_noop():
    flags = PRSFlags(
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
        PRS_SIGNAL_SINK_ENABLED=False, # Disabled!
        PRS_SIGNAL_PROJECTOR_ENABLED=False,
        PRS_OUTCOME_JOINER_ENABLED=False,
        PRS_OUTCOME_JOIN_INTERVAL_S=300,
        PRS_ACTIVE_LEARNING_ENABLED=False,
        PRS_WEIGHTS_CALIBRATION_ENABLED=False,
        PRS_WEIGHTS_PROMOTION_ENABLED=False,
        BRAIN_INTERNAL_DB_DSN=None,
    )
    sink = PRSSignalSink(flags=flags)
    sink._internal_pool = AsyncMock() # Should not be called
    
    await sink.observe(
        org_id=1,
        change_id="ch_1",
        snapshot_atom_id="snap_1",
        surface="ui",
        actor_hash="hash",
        action_taken="dismiss",
        score_at_decision=90,
        project_score_at_decision=80.0,
        projected_score_if_merged=85.0,
        selected_reason_codes=[],
        selected_action_codes=[],
        payload={"foo": "bar"}
    )
    sink._internal_pool.assert_not_called()


@pytest.mark.asyncio
async def test_sink_observe_enabled_writes_to_db(monkeypatch):
    flags = PRSFlags(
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
        PRS_SIGNAL_SINK_ENABLED=True, # Enabled!
        PRS_SIGNAL_PROJECTOR_ENABLED=False,
        PRS_OUTCOME_JOINER_ENABLED=False,
        PRS_OUTCOME_JOIN_INTERVAL_S=300,
        PRS_ACTIVE_LEARNING_ENABLED=False,
        PRS_WEIGHTS_CALIBRATION_ENABLED=False,
        PRS_WEIGHTS_PROMOTION_ENABLED=False,
        BRAIN_INTERNAL_DB_DSN="fake_dsn",
    )
    
    mock_pool = AsyncMock()
    mock_conn = AsyncMock()
    mock_conn.execute.return_value = "INSERT 0 1"
    
    class MockAcquire:
        async def __aenter__(self): return mock_conn
        async def __aexit__(self, *args): pass
        
    mock_pool.acquire.return_value = MockAcquire()
    
    sink = PRSSignalSink(flags=flags)
    sink._internal_pool = AsyncMock(return_value=mock_pool)
    
    import brain_api.services.prs_signal_sink as sink_module
    
    # Reset metrics for testing
    val_before = sink_module.BRAIN_PRS_USAGE_EVENTS_TOTAL.labels("ui", "dismiss", "true")._value.get()
    
    await sink.observe(
        org_id=1,
        change_id="ch_1",
        snapshot_atom_id="snap_1",
        surface="ui",
        actor_hash="hash",
        action_taken="dismiss",
        score_at_decision=90,
        project_score_at_decision=80.0,
        projected_score_if_merged=85.0,
        selected_reason_codes=["R1"],
        selected_action_codes=[],
        payload={"foo": "bar"}
    )
    
    assert mock_conn.execute.call_count == 1
    call_args = mock_conn.execute.call_args[0]
    assert "INSERT INTO prs_internal_decision_signals" in call_args[0]
    assert call_args[1] == 1 # org_id
    assert call_args[2] == "ch_1" # change_id
    assert call_args[4] == "ui" # surface
    
    val_after = sink_module.BRAIN_PRS_USAGE_EVENTS_TOTAL.labels("ui", "dismiss", "true")._value.get()
    assert val_after - val_before == 1.0


@pytest.mark.asyncio
async def test_sink_observe_db_error_is_swallowed_and_metric_incremented():
    flags = PRSFlags(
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
        PRS_SIGNAL_SINK_ENABLED=True, # Enabled!
        PRS_SIGNAL_PROJECTOR_ENABLED=False,
        PRS_OUTCOME_JOINER_ENABLED=False,
        PRS_OUTCOME_JOIN_INTERVAL_S=300,
        PRS_ACTIVE_LEARNING_ENABLED=False,
        PRS_WEIGHTS_CALIBRATION_ENABLED=False,
        PRS_WEIGHTS_PROMOTION_ENABLED=False,
        BRAIN_INTERNAL_DB_DSN="fake_dsn",
    )
    
    import asyncpg
    mock_pool = AsyncMock()
    mock_conn = AsyncMock()
    mock_conn.execute.side_effect = asyncpg.InsufficientPrivilegeError("permission denied for table")
    
    class MockAcquire:
        async def __aenter__(self): return mock_conn
        async def __aexit__(self, *args): pass
        
    mock_pool.acquire.return_value = MockAcquire()
    
    sink = PRSSignalSink(flags=flags)
    sink._internal_pool = AsyncMock(return_value=mock_pool)
    
    import brain_api.services.prs_signal_sink as sink_module
    
    val_before = sink_module.BRAIN_PRS_USAGE_EVENTS_FAILED_TOTAL.labels("role_denied")._value.get()
    
    # Should not raise
    await sink.observe(
        org_id=1,
        change_id="ch_1",
        snapshot_atom_id="snap_1",
        surface="ui",
        actor_hash="hash",
        action_taken="dismiss",
        score_at_decision=90,
        project_score_at_decision=80.0,
        projected_score_if_merged=85.0,
        selected_reason_codes=["R1"],
        selected_action_codes=[],
        payload={"foo": "bar"}
    )
    
    val_after = sink_module.BRAIN_PRS_USAGE_EVENTS_FAILED_TOTAL.labels("role_denied")._value.get()
    assert val_after - val_before == 1.0

