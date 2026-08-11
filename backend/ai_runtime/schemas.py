"""
Pydantic v2 schemas for the AI runtime layer.

These are the stable contracts between business logic and the ai_runtime package.
No provider-specific types leak out of this module.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class RequestType(str, Enum):
    chat = "chat"
    structured = "structured"
    embedding = "embedding"
    streaming = "streaming"


class RoutingMode(str, Enum):
    litellm_proxy = "litellm_proxy"
    litellm_direct = "litellm_direct"
    openai_compatible = "openai_compatible"
    custom_http = "custom_http"


class AuditStatus(str, Enum):
    success = "success"
    failure = "failure"
    timeout = "timeout"
    fallback_success = "fallback_success"
    blocked = "blocked"


# ---------------------------------------------------------------------------
# LLM call metadata (attached by callers)
# ---------------------------------------------------------------------------


class LLMCallMetadata(BaseModel):
    """Caller-supplied context for audit logging and observability."""

    model_config = {"extra": "allow"}

    org_id: str | None = None
    user_id: str | None = None
    project_id: str | None = None
    repo_id: str | None = None
    feature_name: str = "unknown"
    agent_key: str = "unknown"
    pipeline_stage: str = "unknown"
    purpose: str = ""

    # Extra tracing IDs supplied by callers
    workflow_id: str | None = None


# ---------------------------------------------------------------------------
# Agent specification (replaces AgentDefinition from claude_agent_sdk)
# ---------------------------------------------------------------------------


class AgentSpec(BaseModel):
    """Provider-neutral agent specification."""

    model_config = {"extra": "allow"}

    name: str
    description: str = ""
    prompt: str  # system prompt / behavioral contract
    tools: list[str] = Field(default_factory=list)
    model_alias: str = "agent_reasoner"
    # Optional override; if None, resolved from profile
    model_override: str | None = None


# ---------------------------------------------------------------------------
# Agent request / response
# ---------------------------------------------------------------------------


class AgentMessage(BaseModel):
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    tool_call_id: str | None = None
    tool_name: str | None = None


class ToolCall(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    arguments: dict[str, Any]


class ToolResult(BaseModel):
    tool_call_id: str
    name: str
    content: str
    is_error: bool = False


class AgentRequest(BaseModel):
    """Input to the provider-neutral agent runtime."""

    model_config = {"extra": "allow"}

    agent_key: str
    system_prompt: str
    user_prompt: str
    model_alias: str = "agent_reasoner"
    tools: list[str] = Field(default_factory=list)
    profile_id: str | None = None

    # Context for sub-agents
    sub_agent_specs: dict[str, AgentSpec] = Field(default_factory=dict)

    # Operational limits
    max_tokens: int | None = None
    timeout_seconds: float | None = None

    # Stage-scoped loop protection (architecture and other pipeline stages)
    # max_iterations: override global _MAX_ITERATIONS for this agent run
    max_iterations: int | None = None
    # stage_deadline_monotonic: time.monotonic() deadline; per-call timeouts are capped to fit
    stage_deadline_monotonic: float | None = None
    # idle_timeout_seconds: stop if no progress (tool result / result_text) for this long
    idle_timeout_seconds: float | None = None

    # Observability metadata
    metadata: LLMCallMetadata = Field(default_factory=LLMCallMetadata)

    # Working directory for filesystem tools
    cwd: str | None = None

    # Per-run trace context
    trace_id: str | None = None
    workflow_id: str | None = None


class AgentResponse(BaseModel):
    """Output from the provider-neutral agent runtime."""

    agent_key: str
    result_text: str
    messages: list[AgentMessage] = Field(default_factory=list)
    tool_calls_made: list[ToolCall] = Field(default_factory=list)

    # Usage / cost
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None

    # Tracing
    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str | None = None
    langsmith_run_id: str | None = None
    latency_ms: int = 0

    # Model info
    resolved_model: str | None = None
    provider: str | None = None
    fallback_used: bool = False
    fallback_from: str | None = None
    fallback_to: str | None = None

    # Sub-agent outputs keyed by agent_key (threat modeler supervisor only)
    sub_results: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# LLM Router schemas
# ---------------------------------------------------------------------------


class LLMChatRequest(BaseModel):
    alias: str
    messages: list[dict[str, Any]]
    profile_id: str | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None
    stream: bool = False
    metadata: LLMCallMetadata = Field(default_factory=LLMCallMetadata)


class LLMChatResponse(BaseModel):
    content: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    resolved_model: str | None = None
    provider: str | None = None
    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    latency_ms: int = 0
    fallback_used: bool = False
    fallback_from: str | None = None
    fallback_to: str | None = None
    litellm_request_id: str | None = None


class LLMEmbedRequest(BaseModel):
    alias: str
    input: list[str]
    profile_id: str | None = None
    metadata: LLMCallMetadata = Field(default_factory=LLMCallMetadata)


class LLMEmbedResponse(BaseModel):
    vectors: list[list[float]]
    input_tokens: int | None = None
    resolved_model: str | None = None
    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    latency_ms: int = 0


# ---------------------------------------------------------------------------
# Audit record
# ---------------------------------------------------------------------------


class LLMCallAuditRecord(BaseModel):
    """Persisted per-call audit record (maps to llm_call_audit_logs table)."""

    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    trace_id: str | None = None
    span_id: str | None = None
    langsmith_run_id: str | None = None
    litellm_request_id: str | None = None

    # Business context
    org_id: str | None = None
    user_id: str | None = None
    project_id: str | None = None
    repo_id: str | None = None
    feature_name: str = "unknown"
    agent_key: str = "unknown"
    pipeline_stage: str = "unknown"
    purpose: str = ""

    # Model / routing
    model_alias: str
    resolved_model: str | None = None
    provider: str | None = None
    profile_id: str = "default"
    routing_mode: str = RoutingMode.litellm_proxy.value

    # Fallback
    fallback_used: bool = False
    fallback_from: str | None = None
    fallback_to: str | None = None

    # Request type
    request_type: str = RequestType.chat.value

    # Content (redacted in production)
    prompt_hash: str | None = None
    prompt_preview_redacted: str | None = None
    response_hash: str | None = None
    raw_prompt_allowed: bool = False

    # Status
    status: str = AuditStatus.success.value
    error_type: str | None = None
    error_message_redacted: str | None = None

    # Usage
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None

    # Timing
    latency_ms: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("created_at", mode="before")
    @classmethod
    def ensure_utc(cls, v: Any) -> datetime:
        if isinstance(v, datetime):
            if v.tzinfo is None:
                return v.replace(tzinfo=timezone.utc)
            return v
        return v


# ---------------------------------------------------------------------------
# Agent state (LangGraph state dict type)
# ---------------------------------------------------------------------------


class AgentState(BaseModel):
    """Typed state passed between LangGraph nodes."""

    model_config = {"extra": "allow"}

    agent_key: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)
    result_text: str = ""
    error: str | None = None
    finished: bool = False

    # Accumulated usage
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0

    # Sub-agent results keyed by agent name
    sub_results: dict[str, str] = Field(default_factory=dict)
