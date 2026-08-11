from unittest.mock import MagicMock, patch

import pytest

from ai_engine.sca_intelligence.agents.copilot_agent import FinalTokenEvent, ToolUsedEvent, stream_answer
from ai_engine.sca_intelligence.envelope import LLMAugmentation, Provenance


@pytest.mark.asyncio
async def test_copilot_sse_contract():
    """
    SPEC §16 row 13.16
    (a) Only tool_used and final_token events emitted.
    (b) tool_used payload keys exactly {"type","tool_name","finding_id_or_scope"}.
    (c) Inject malformed LLM response -> zero final_token events before fallback message.
    """
    # Test valid response
    valid_augmentation = LLMAugmentation(
        kind="user_assistance",
        confidence="high",
        text="This is a valid response.",
        provenance=Provenance(),
        rationale="Because",
        model_id="test",
        prompt_version="v1",
        generated_at="2025-01-01T00:00:00Z",
    ).model_dump_json()

    async def mock_sdk_valid(*args, **kwargs):
        return valid_augmentation

    with (
        patch("ai_engine.sca_intelligence.agents.copilot_agent.layer_enabled", return_value=True),
        patch("ai_engine.sca_intelligence.agents.copilot_agent._result_for_org") as mock_result,
        patch("ai_engine.sca_intelligence.agents.copilot_agent._get_redis_client", return_value=None),
        patch("ai_engine.sca_intelligence.agents.copilot_agent.run_sca_ai_agent_async", mock_sdk_valid),
        patch("ai_engine.sca_intelligence.agents.copilot_agent._scrub_and_validate") as mock_scrub,
    ):
        mock_result.return_value = MagicMock()
        mock_scrub.side_effect = lambda env, res: env

        events = []
        async for event in stream_answer(
            session_id="123", question="hello", scope={"run_id": "run-1"}, org_id=1, user_id=1
        ):
            events.append(event)

        # (a) Only tool_used and final_token events emitted
        for event in events:
            assert isinstance(event, (ToolUsedEvent, FinalTokenEvent))

        tool_events = [e for e in events if isinstance(e, ToolUsedEvent)]
        assert len(tool_events) == 1

        # (b) tool_used payload keys exactly {"type","tool_name","finding_id_or_scope"}
        dumped_tool = tool_events[0].model_dump(mode="json")
        assert set(dumped_tool.keys()) == {"type", "tool_name", "finding_id_or_scope"}
        assert dumped_tool["type"] == "tool_used"

        final_events = [e for e in events if isinstance(e, FinalTokenEvent)]
        assert len(final_events) > 0

    # (c) Test malformed response
    async def mock_sdk_invalid(*args, **kwargs):
        return "not json"

    with (
        patch("ai_engine.sca_intelligence.agents.copilot_agent.layer_enabled", return_value=True),
        patch("ai_engine.sca_intelligence.agents.copilot_agent._result_for_org") as mock_result,
        patch("ai_engine.sca_intelligence.agents.copilot_agent._get_redis_client", return_value=None),
        patch("ai_engine.sca_intelligence.agents.copilot_agent.run_sca_ai_agent_async", mock_sdk_invalid),
    ):
        mock_result.return_value = MagicMock()

        events_invalid = []
        async for event in stream_answer(
            session_id="123", question="hello", scope={"run_id": "run-1"}, org_id=1, user_id=1
        ):
            events_invalid.append(event)

        tool_events_inv = [e for e in events_invalid if isinstance(e, ToolUsedEvent)]
        assert len(tool_events_inv) == 1

        final_events_inv = [e for e in events_invalid if isinstance(e, FinalTokenEvent)]
        assert len(final_events_inv) == 1
        assert final_events_inv[0].text == "I cannot answer that with confidence based on the verified scan results."
