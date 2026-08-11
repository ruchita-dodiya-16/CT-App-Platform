"""
Unit tests for ai_runtime.llm_router.

All LiteLLM calls are mocked — no real network requests are made.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai_runtime.schemas import LLMCallMetadata, LLMChatResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_litellm_response(content: str = "Hello!", model: str = "anthropic/claude-haiku-4-5") -> MagicMock:
    """Build a minimal mock that looks like a litellm ModelResponse."""
    choice = MagicMock()
    choice.message.content = content
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    usage = MagicMock()
    usage.prompt_tokens = 10
    usage.completion_tokens = 5
    usage.total_tokens = 15
    resp = MagicMock()
    resp.choices = [choice]
    resp.model = model
    resp.usage = usage
    resp.id = "test-id-123"
    resp._hidden_params = {}
    return resp


def _make_metadata(**kwargs: Any) -> LLMCallMetadata:
    return LLMCallMetadata(
        feature_name=kwargs.get("feature_name", "test"),
        agent_key=kwargs.get("agent_key", "test_agent"),
        pipeline_stage=kwargs.get("pipeline_stage", "unit_test"),
        purpose=kwargs.get("purpose", "Testing llm_router"),
    )


# ---------------------------------------------------------------------------
# chat()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chat_returns_llm_chat_response() -> None:
    """llm_router.chat() returns an LLMChatResponse on success."""
    from ai_runtime import llm_router

    mock_resp = _make_litellm_response("Test response")
    with (
        patch("litellm.acompletion", new_callable=AsyncMock) as mock_call,
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        mock_call.return_value = mock_resp
        response = await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Hello"}],
            metadata=_make_metadata(),
        )

    assert isinstance(response, LLMChatResponse)
    assert response.content == "Test response"
    assert response.resolved_model is not None


@pytest.mark.asyncio
async def test_chat_resolves_alias_to_model() -> None:
    """llm_router.chat() resolves the alias to a concrete model name before calling LiteLLM."""
    from ai_runtime import llm_router

    mock_resp = _make_litellm_response()
    captured_kwargs: dict[str, Any] = {}

    async def capture(**kwargs: Any) -> Any:
        captured_kwargs.update(kwargs)
        return mock_resp

    with (
        patch("litellm.acompletion", side_effect=capture),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Hi"}],
            metadata=_make_metadata(),
        )

    assert "model" in captured_kwargs
    # Model must be a real provider model string (not the alias name)
    assert captured_kwargs["model"] != "agent_fast"


@pytest.mark.asyncio
async def test_unknown_alias_raises_llm_router_error() -> None:
    """Using an unknown alias raises LLMRouterError."""
    from ai_runtime import llm_router
    from ai_runtime.errors import LLMRouterError

    with pytest.raises(LLMRouterError):
        await llm_router.chat(
            alias="nonexistent_alias_xyz",
            messages=[{"role": "user", "content": "Hi"}],
            metadata=_make_metadata(),
        )


@pytest.mark.asyncio
async def test_chat_writes_audit_on_failure() -> None:
    """llm_router.chat() writes a failure audit record when LiteLLM raises."""
    from ai_runtime import llm_router
    from ai_runtime.errors import LLMRouterError

    async def always_fail(**kwargs: Any) -> Any:
        raise Exception("Provider unavailable")

    written_records: list[Any] = []

    async def capture_audit(record: Any) -> None:
        written_records.append(record)

    with (
        patch("litellm.acompletion", side_effect=always_fail),
        patch("ai_runtime.audit.write_audit_record_async", side_effect=capture_audit),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
        patch("asyncio.sleep", new_callable=AsyncMock),
    ):
        with pytest.raises(Exception):
            await llm_router.chat(
                alias="agent_fast",
                messages=[{"role": "user", "content": "Hi"}],
                metadata=_make_metadata(),
            )

    # At least one audit record must have been written for the failure
    assert len(written_records) >= 1
    failure_record = written_records[-1]
    assert failure_record.status in ("failure", "timeout")


# ---------------------------------------------------------------------------
# structured()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_structured_parses_json_response() -> None:
    """llm_router.structured() returns an LLMChatResponse with JSON content."""
    from ai_runtime import llm_router

    mock_resp = _make_litellm_response('{"key": "value", "count": 42}')
    with (
        patch("litellm.acompletion", new_callable=AsyncMock) as mock_call,
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        mock_call.return_value = mock_resp
        result = await llm_router.structured(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Return JSON"}],
            metadata=_make_metadata(),
        )

    assert isinstance(result, LLMChatResponse)
    assert '"key"' in result.content or "key" in result.content


@pytest.mark.asyncio
async def test_structured_writes_audit_on_failure() -> None:
    """llm_router.structured() writes a failure audit record when call fails."""
    from ai_runtime import llm_router

    async def always_fail(**kwargs: Any) -> Any:
        raise Exception("Model overloaded")

    written_records: list[Any] = []

    async def capture_audit(record: Any) -> None:
        written_records.append(record)

    with (
        patch("litellm.acompletion", side_effect=always_fail),
        patch("ai_runtime.audit.write_audit_record_async", side_effect=capture_audit),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
        patch("asyncio.sleep", new_callable=AsyncMock),
    ):
        with pytest.raises(Exception):
            await llm_router.structured(
                alias="agent_fast",
                messages=[{"role": "user", "content": "JSON please"}],
                metadata=_make_metadata(),
            )

    assert len(written_records) >= 1
    assert written_records[-1].status in ("failure", "timeout")
    assert written_records[-1].request_type == "structured"
