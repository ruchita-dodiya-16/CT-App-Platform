"""
Unit tests for ai_runtime.agent_runtime and ai_runtime.langgraph_runtime.

All LLM calls are mocked using a fake LangGraph-compatible response.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai_runtime.schemas import AgentRequest, AgentResponse, AgentSpec, LLMCallMetadata


def _make_agent_request(**kwargs: Any) -> AgentRequest:
    return AgentRequest(
        agent_key=kwargs.get("agent_key", "test_agent"),
        system_prompt=kwargs.get("system_prompt", "You are a helpful assistant."),
        user_prompt=kwargs.get("user_prompt", "Hello, what can you do?"),
        model_alias=kwargs.get("model_alias", "agent_fast"),
        tools=kwargs.get("tools", []),
        sub_agents=kwargs.get("sub_agents", []),
        metadata=kwargs.get(
            "metadata",
            LLMCallMetadata(
                feature_name="test",
                agent_key="test_agent",
                pipeline_stage="test",
                purpose="unit test",
            ),
        ),
    )


def _make_agent_response(content: str = "Task complete.") -> AgentResponse:
    return AgentResponse(
        request_id="req-test-1",
        agent_key="test_agent",
        content=content,
        tool_calls=[],
        usage={"input_tokens": 10, "output_tokens": 5},
    )


@pytest.mark.asyncio
async def test_agent_runtime_run_returns_agent_response() -> None:
    """agent_runtime.run() returns AgentResponse on success."""
    from ai_runtime import agent_runtime

    mock_response = _make_agent_response("I can help you with many tasks!")

    with patch.object(agent_runtime, "_get_runtime") as mock_get_runtime:
        mock_runtime = MagicMock()
        mock_runtime.run = AsyncMock(return_value=mock_response)
        mock_get_runtime.return_value = mock_runtime

        request = _make_agent_request()
        response = await agent_runtime.run(request)

    assert isinstance(response, AgentResponse)
    assert response.content == "I can help you with many tasks!"


@pytest.mark.asyncio
async def test_agent_runtime_run_parallel_returns_list() -> None:
    """agent_runtime.run_parallel() executes multiple requests concurrently."""
    from ai_runtime import agent_runtime

    responses = [
        _make_agent_response("Agent 1 done"),
        _make_agent_response("Agent 2 done"),
        _make_agent_response("Agent 3 done"),
    ]

    call_idx = 0

    async def fake_run(req: AgentRequest) -> AgentResponse:
        nonlocal call_idx
        resp = responses[call_idx]
        call_idx += 1
        return resp

    with patch.object(agent_runtime, "_get_runtime") as mock_get_runtime:
        mock_runtime = MagicMock()
        mock_runtime.run = fake_run
        mock_get_runtime.return_value = mock_runtime

        requests = [_make_agent_request(agent_key=f"agent_{i}") for i in range(3)]
        results = await agent_runtime.run_parallel(requests)

    assert len(results) == 3
    assert all(isinstance(r, AgentResponse) for r in results)


@pytest.mark.asyncio
async def test_langgraph_runtime_simple_completion() -> None:
    """LangGraphRuntime.run() completes a simple chat without tools."""
    from ai_runtime.langgraph_runtime import LangGraphRuntime
    from ai_runtime.schemas import LLMChatResponse

    mock_llm_response = LLMChatResponse(
        content="The capital of France is Paris.",
        model="anthropic/claude-haiku",
        usage={"input_tokens": 15, "output_tokens": 8},
        finish_reason="stop",
    )

    with (
        patch("ai_runtime.llm_router.chat", new_callable=AsyncMock) as mock_chat,
        patch("ai_runtime.audit.write_audit_record", new_callable=AsyncMock),
    ):
        mock_chat.return_value = mock_llm_response

        runtime = LangGraphRuntime()
        request = _make_agent_request(
            user_prompt="What is the capital of France?",
            tools=[],
        )
        response = await runtime.run(request)

    assert isinstance(response, AgentResponse)
    assert "Paris" in (response.content or "")


@pytest.mark.asyncio
async def test_agent_runtime_propagates_metadata() -> None:
    """Metadata (project_id, org_id) is passed through to the runtime."""
    from ai_runtime import agent_runtime

    captured_requests: list[AgentRequest] = []

    async def capture_run(req: AgentRequest) -> AgentResponse:
        captured_requests.append(req)
        return _make_agent_response()

    with patch.object(agent_runtime, "_get_runtime") as mock_get_runtime:
        mock_runtime = MagicMock()
        mock_runtime.run = capture_run
        mock_get_runtime.return_value = mock_runtime

        metadata = LLMCallMetadata(
            feature_name="project_analysis",
            agent_key="architecture",
            pipeline_stage="arch_gen",
            purpose="Test",
            project_id=99,
            org_id=42,
        )
        request = _make_agent_request(metadata=metadata)
        await agent_runtime.run(request)

    assert len(captured_requests) == 1
    assert captured_requests[0].metadata.project_id == 99
    assert captured_requests[0].metadata.org_id == 42
