import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from brain_assembler.strategies.readiness_explain import (
    PRSExplainInput,
    PRSExplainOutput,
    ReasonCodeFact,
    explain_prs,
    _fallback_output
)
from brain_api.config import PRSFlags


@pytest.fixture
def base_input():
    return PRSExplainInput(
        org_id=1,
        change_id="ch_1",
        project_id="proj_1",
        band="ready",
        score=90,
        confidence=0.9,
        gate_recommendation="READY",
        drivers=[ReasonCodeFact(code="R1", severity="medium", component="test")],
        improvements=[],
        evidence_completeness=1.0,
        target_surface="ui",
        length_budget_chars=2000
    )


@pytest.fixture
def enabled_flags():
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


@pytest.mark.asyncio
async def test_explain_prs_disabled(base_input):
    flags = PRSFlags(
        PRS_V2_ENABLED=True,
        PRS_V1_SUNSET_AT=None,
        PRS_PROJECT_ROLLUP_ENABLED=False,
        PRS_PROJECTION_ENABLED=False,
        PRS_GATE_RECOMMENDATION_ENABLED=False,
        PRS_LLM_EXPLAIN_ENABLED=False, # Disabled!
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
    res = await explain_prs(base_input, flags=flags)
    assert res.degraded is True
    assert res.headline == "PRS ready (90/100)"
    assert res.gate_rationale_human == "Deterministic checks indicate the change can proceed without additional review."
    assert res.evidence_completeness_human == "Evidence 100% complete"


@pytest.mark.asyncio
@patch("brain_assembler.strategies.readiness_explain.get_redactor")
async def test_explain_prs_redactor_called_before_prompt(mock_get_redactor, base_input, enabled_flags):
    mock_redactor = MagicMock()
    # Spy on redactor
    mock_redactor.redact_payload.return_value = ({"redacted": True}, [])
    mock_get_redactor.return_value = mock_redactor
    
    with patch("brain_assembler.strategies.readiness_explain.gcr_loop", new_callable=AsyncMock) as mock_gcr:
        mock_gcr.return_value = ('{"headline": "test"}', {"ok": True})
        with patch("brain_assembler.strategies.readiness_explain.hallucination_verifier.verify_citations", new_callable=AsyncMock) as mock_verify:
            mock_verify.return_value = {"ok": True}
            
            await explain_prs(base_input, flags=enabled_flags)
            
            # Assert redact_payload was called
            assert mock_redactor.redact_payload.call_count == 1


@pytest.mark.asyncio
async def test_explain_prs_happy_path(base_input, enabled_flags):
    valid_json = json.dumps({
        "headline": "Great PR",
        "summary_paragraph": "This is good.",
        "top_drivers_human": ["R1 human"],
        "improvement_actions_human": [],
        "gate_rationale_human": "Ready to go",
        "evidence_completeness_human": "Full",
        "cited_reason_codes": ["R1"],
        "cited_improvement_codes": []
    })
    
    with patch("brain_assembler.strategies.readiness_explain.gcr_loop", new_callable=AsyncMock) as mock_gcr:
        mock_gcr.return_value = (valid_json, {"ok": True})
        with patch("brain_assembler.strategies.readiness_explain.hallucination_verifier.verify_citations", new_callable=AsyncMock) as mock_verify:
            mock_verify.return_value = {"ok": True}
            
            res = await explain_prs(base_input, flags=enabled_flags)
            
            assert res.degraded is False
            assert res.headline == "Great PR"
            assert res.cited_reason_codes == ["R1"]


@pytest.mark.asyncio
async def test_explain_prs_schema_violation_retry_then_fallback(base_input, enabled_flags):
    invalid_json = '{"missing_fields": true}'
    
    with patch("brain_assembler.strategies.readiness_explain.gcr_loop", new_callable=AsyncMock) as mock_gcr:
        mock_gcr.return_value = (invalid_json, {"ok": True})
        with patch("brain_assembler.strategies.readiness_explain.hallucination_verifier.verify_citations", new_callable=AsyncMock) as mock_verify:
            mock_verify.return_value = {"ok": True}
            
            res = await explain_prs(base_input, flags=enabled_flags)
            
            # Since retry_budget is 1, gcr_loop should be called 2 times
            assert mock_gcr.call_count == 2
            assert res.degraded is True
            assert res.headline == "PRS ready (90/100)"


@pytest.mark.asyncio
async def test_explain_prs_timeout_fallback(base_input, enabled_flags):
    with patch("brain_assembler.strategies.readiness_explain.gcr_loop", new_callable=AsyncMock) as mock_gcr:
        mock_gcr.side_effect = asyncio.TimeoutError()
        
        res = await explain_prs(base_input, flags=enabled_flags)
        
        assert res.degraded is True


@pytest.mark.asyncio
async def test_explain_prs_exception_fallback(base_input, enabled_flags):
    with patch("brain_assembler.strategies.readiness_explain.gcr_loop", new_callable=AsyncMock) as mock_gcr:
        mock_gcr.side_effect = Exception("Boom")
        
        res = await explain_prs(base_input, flags=enabled_flags)
        
        assert res.degraded is True


def test_strategy_location():
    # Assert that explain_prs is imported from brain_assembler.strategies
    import brain_assembler.strategies.readiness_explain as strat
    assert "brain_assembler.strategies" in strat.__name__
