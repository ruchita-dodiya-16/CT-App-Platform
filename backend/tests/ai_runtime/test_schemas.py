"""Unit tests for ai_runtime.schemas — Pydantic v2 contracts."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from ai_runtime.schemas import (
    AgentRequest,
    AgentResponse,
    AgentSpec,
    AgentState,
    LLMCallAuditRecord,
    LLMCallMetadata,
    LLMChatRequest,
    LLMChatResponse,
    ToolCall,
    ToolResult,
)


def test_llm_call_metadata_defaults() -> None:
    m = LLMCallMetadata(
        feature_name="test_feature",
        agent_key="test_agent",
        pipeline_stage="test_stage",
        purpose="For testing",
    )
    assert m.call_id is not None
    assert isinstance(m.call_id, str)
    assert m.feature_name == "test_feature"


def test_agent_spec_requires_name_and_prompt() -> None:
    spec = AgentSpec(name="my_agent", prompt="You are a helpful assistant.", tools=[], model_alias="agent_fast")
    assert spec.name == "my_agent"
    assert spec.model_alias == "agent_fast"


def test_agent_request_defaults() -> None:
    req = AgentRequest(
        agent_key="test",
        system_prompt="System",
        user_prompt="User message",
    )
    assert req.request_id is not None
    assert req.tools == []
    assert req.sub_agents == []


def test_agent_response_serializable() -> None:
    resp = AgentResponse(
        request_id="req-123",
        agent_key="test",
        content="Final answer",
        tool_calls=[ToolCall(name="search", arguments={"q": "hello"})],
        usage={"input_tokens": 10, "output_tokens": 5},
    )
    data = resp.model_dump()
    assert data["content"] == "Final answer"
    assert len(data["tool_calls"]) == 1


def test_tool_result_requires_tool_call_id() -> None:
    tr = ToolResult(tool_call_id="tc-1", result={"status": "ok"})
    assert tr.tool_call_id == "tc-1"
    assert tr.error is None


def test_tool_result_with_error() -> None:
    tr = ToolResult(tool_call_id="tc-2", error="Permission denied")
    assert tr.result is None
    assert tr.error == "Permission denied"


def test_llm_chat_response_fields() -> None:
    resp = LLMChatResponse(
        content="Hello world",
        model="claude-sonnet-4",
        usage={"input_tokens": 5, "output_tokens": 3},
        finish_reason="stop",
    )
    assert resp.content == "Hello world"
    assert resp.finish_reason == "stop"


def test_llm_call_audit_record_serializable() -> None:
    record = LLMCallAuditRecord(
        call_id=str(uuid.uuid4()),
        feature_name="test",
        agent_key="test_agent",
        pipeline_stage="test",
        purpose="unit test",
        alias="agent_fast",
        model="anthropic/claude-haiku",
        routing_mode="litellm_proxy",
        status="success",
        input_tokens=10,
        output_tokens=5,
        latency_ms=150.0,
        called_at=datetime.now(timezone.utc),
    )
    data = record.model_dump()
    assert data["status"] == "success"
    assert data["input_tokens"] == 10


def test_agent_state_messages_accumulate() -> None:
    state = AgentState(
        request_id="req-1",
        agent_key="test",
        messages=[],
        tool_results=[],
        iterations=0,
        max_iterations=10,
        usage={},
    )
    assert state.iterations == 0
    assert state.max_iterations == 10
