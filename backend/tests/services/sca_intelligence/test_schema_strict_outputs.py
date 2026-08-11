from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from ai_engine.sca_intelligence.agents._common import AgentCallContext, execute_pre_envelope_pipeline
from services.sca.models import ResultMetadata, VerifyDependenciesResult


class DummyTarget(BaseModel):
    foo: str


@pytest.mark.asyncio
async def test_schema_strict_outputs():
    """
    SPEC §16 row 13.10
    Mock SDK to return invalid JSON twice -> agent returns None, emits sca_ai_envelope_rejected_total{reason="schema"}.
    Mock to return invalid then valid -> agent succeeds (one repair retry honored).
    """
    ctx = AgentCallContext(
        agent_key="explainer",
        prompt_version="v1",
        org_id=1,
        run_id="run-1",
        model_id="test-model",
        input_text="test",
    )
    result = VerifyDependenciesResult(
        verdict="allow", summary="ok", metadata=ResultMetadata(checked_at="2025-01-01T00:00:00Z")
    )

    # 1. Invalid twice
    async def mock_sdk_invalid_twice(*args, **kwargs):
        return "not json"

    with (
        patch("ai_engine.sca_intelligence.agents._common.layer_enabled", return_value=True),
        patch("ai_engine.sca_intelligence.agents._common._check_cost_governor", return_value=True),
        patch("ai_engine.sca_intelligence.agents._common.emit_metric") as mock_emit,
        patch("ai_engine.sca_intelligence.agents._common._record") as mock_record,
    ):
        parsed, raw = await execute_pre_envelope_pipeline(
            ctx=ctx,
            flag_env="TEST_ENV",
            target_type=DummyTarget,
            result=result,
            user_content="hello",
            model="test-model",
            db=None,
            redis_client=None,
            sdk_callable=mock_sdk_invalid_twice,
        )

        assert parsed is None
        assert raw == "not json"
        mock_emit.assert_called_with("sca_ai_envelope_rejected_total", labels={"reason": "schema"})
        mock_record.assert_called_with(
            ctx, db=None, output_text="not json", provenance=None, redaction_applied=False, outcome="schema_fail"
        )

    # 2. Invalid then valid
    call_count = 0

    async def mock_sdk_invalid_then_valid(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return "not json"
        return '{"foo": "bar"}'

    with (
        patch("ai_engine.sca_intelligence.agents._common.layer_enabled", return_value=True),
        patch("ai_engine.sca_intelligence.agents._common._check_cost_governor", return_value=True),
        patch("ai_engine.sca_intelligence.agents._common.emit_metric") as mock_emit,
        patch("ai_engine.sca_intelligence.agents._common._record") as mock_record,
    ):
        parsed, raw = await execute_pre_envelope_pipeline(
            ctx=ctx,
            flag_env="TEST_ENV",
            target_type=DummyTarget,
            result=result,
            user_content="hello",
            model="test-model",
            db=None,
            redis_client=None,
            sdk_callable=mock_sdk_invalid_then_valid,
        )

        assert parsed is not None
        assert parsed.foo == "bar"
        assert raw == '{"foo": "bar"}'
        mock_emit.assert_not_called()
