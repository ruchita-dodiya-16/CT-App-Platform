"""Unit tests for ai_runtime.audit — enterprise audit logging.

Covers:
- build_audit_record() with current keyword API
- success, failure, timeout, fallback status paths
- prompt_hash always stored
- raw prompt not stored when AI_CAPTURE_CONTENT=false
- secrets redacted in error messages
- write_audit_record_async() resilient to DB failure
- metadata context preserved (org_id, project_id, feature_name, etc.)
- correlation IDs: call_id, trace_id, span_id, langsmith_run_id, litellm_request_id
- request_type: chat, structured, streaming, embedding
- security features always audited regardless of sample rate
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from ai_runtime.audit import build_audit_record, write_audit_record, write_audit_record_async
from ai_runtime.schemas import (
    AuditStatus,
    LLMCallAuditRecord,
    LLMCallMetadata,
    RequestType,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_metadata(**kwargs) -> LLMCallMetadata:
    return LLMCallMetadata(
        feature_name=kwargs.get("feature_name", "test_feature"),
        agent_key=kwargs.get("agent_key", "test_agent"),
        pipeline_stage=kwargs.get("pipeline_stage", "test_stage"),
        purpose=kwargs.get("purpose", "Unit testing"),
        org_id=kwargs.get("org_id"),
        user_id=kwargs.get("user_id"),
        project_id=kwargs.get("project_id"),
        repo_id=kwargs.get("repo_id"),
    )


def _make_audit_record(**kwargs) -> LLMCallAuditRecord:
    return LLMCallAuditRecord(
        call_id=kwargs.get("call_id", str(uuid.uuid4())),
        model_alias=kwargs.get("model_alias", "agent_fast"),
        resolved_model=kwargs.get("resolved_model", "anthropic/claude-haiku"),
        profile_id=kwargs.get("profile_id", "default"),
        routing_mode=kwargs.get("routing_mode", "litellm_proxy"),
        request_type=kwargs.get("request_type", RequestType.chat.value),
        feature_name=kwargs.get("feature_name", "test_feature"),
        agent_key=kwargs.get("agent_key", "test_agent"),
        pipeline_stage=kwargs.get("pipeline_stage", "test_stage"),
        purpose=kwargs.get("purpose", "Unit testing"),
        status=kwargs.get("status", AuditStatus.success.value),
        input_tokens=kwargs.get("input_tokens", 10),
        output_tokens=kwargs.get("output_tokens", 5),
        latency_ms=kwargs.get("latency_ms", 100),
    )


# ---------------------------------------------------------------------------
# build_audit_record — success path
# ---------------------------------------------------------------------------


def test_build_audit_record_success_path() -> None:
    """build_audit_record() creates a correctly populated LLMCallAuditRecord on success."""
    metadata = _make_metadata(
        feature_name="project_analysis",
        agent_key="architecture",
        pipeline_stage="architecture_gen",
        purpose="Generate architecture diagram",
        project_id="42",
        org_id="7",
    )
    call_id = str(uuid.uuid4())
    record = build_audit_record(
        call_id=call_id,
        request_type=RequestType.chat.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        resolved_model="anthropic/claude-sonnet-4",
        provider="anthropic",
        status=AuditStatus.success.value,
        input_tokens=100,
        output_tokens=50,
        total_tokens=150,
        latency_ms=1234,
    )
    assert record.call_id == call_id
    assert record.feature_name == "project_analysis"
    assert record.agent_key == "architecture"
    assert record.pipeline_stage == "architecture_gen"
    assert record.purpose == "Generate architecture diagram"
    assert record.model_alias == "agent_reasoner"
    assert record.resolved_model == "anthropic/claude-sonnet-4"
    assert record.provider == "anthropic"
    assert record.status == AuditStatus.success.value
    assert record.project_id == "42"
    assert record.org_id == "7"
    assert record.input_tokens == 100
    assert record.output_tokens == 50
    assert record.total_tokens == 150
    assert record.latency_ms == 1234
    assert record.request_type == RequestType.chat.value
    assert record.profile_id == "default"
    assert record.routing_mode == "litellm_proxy"


# ---------------------------------------------------------------------------
# build_audit_record — failure paths
# ---------------------------------------------------------------------------


def test_build_audit_record_failure_path() -> None:
    """build_audit_record() records failure status, error_type, and error_message_redacted."""
    metadata = _make_metadata(feature_name="threat_modeling")
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.failure.value,
        error_type="LLMProviderError",
        error_message="Provider API returned 500: Internal Server Error",
        latency_ms=500,
    )
    assert record.status == AuditStatus.failure.value
    assert record.error_type == "LLMProviderError"
    assert record.error_message_redacted is not None
    assert len(record.error_message_redacted) > 0
    assert record.latency_ms == 500


def test_build_audit_record_timeout_path() -> None:
    """build_audit_record() records timeout status."""
    metadata = _make_metadata(feature_name="project_analysis")
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.timeout.value,
        error_type="LLMTimeoutError",
        error_message="LLM call timed out after 120s",
        latency_ms=120000,
    )
    assert record.status == AuditStatus.timeout.value
    assert record.error_type == "LLMTimeoutError"
    assert record.latency_ms == 120000


def test_build_audit_record_fallback_path() -> None:
    """build_audit_record() records fallback_used, fallback_from, fallback_to."""
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.fallback_success.value,
        fallback_used=True,
        fallback_from="anthropic/claude-sonnet-4",
        fallback_to="openai/gpt-4o",
        latency_ms=800,
    )
    assert record.fallback_used is True
    assert record.fallback_from == "anthropic/claude-sonnet-4"
    assert record.fallback_to == "openai/gpt-4o"
    assert record.status == AuditStatus.fallback_success.value


# ---------------------------------------------------------------------------
# build_audit_record — prompt_hash and content redaction
# ---------------------------------------------------------------------------


def test_build_audit_record_prompt_hash_stored() -> None:
    """build_audit_record() always stores a prompt_hash (SHA-256) when messages provided."""
    metadata = _make_metadata()
    messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Analyze this code for security issues."},
    ]
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_fast",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        prompt_messages=messages,
        status=AuditStatus.success.value,
        latency_ms=100,
    )
    assert record.prompt_hash is not None
    assert len(record.prompt_hash) == 64  # SHA-256 hex digest


def test_build_audit_record_raw_prompt_not_stored_when_capture_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When AI_CAPTURE_CONTENT=false (default), raw prompt must not appear in audit record."""
    monkeypatch.setenv("AI_CAPTURE_CONTENT", "false")
    monkeypatch.setenv("LLM_AUDIT_CAPTURE_PROMPT_PREVIEW", "false")
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_fast",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        prompt_messages=[{"role": "user", "content": "Very sensitive user data goes here"}],
        status=AuditStatus.success.value,
        latency_ms=50,
    )
    # No raw prompt content must be stored
    assert record.prompt_preview_redacted is None
    assert record.raw_prompt_allowed is False
    # Hash is still stored (safe, non-reversible)
    assert record.prompt_hash is not None


def test_build_audit_record_secrets_redacted_in_error_message() -> None:
    """Error messages containing API keys must be redacted before storing."""
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.chat.value,
        model_alias="agent_fast",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.failure.value,
        error_type="AuthError",
        error_message=(
            "Invalid API key: sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890abcdefghij"
        ),
        latency_ms=10,
    )
    assert record.error_message_redacted is not None
    # The raw API key must not appear
    assert "sk-ant-api03" not in record.error_message_redacted
    # Redaction placeholder must appear
    assert "[REDACTED" in record.error_message_redacted


# ---------------------------------------------------------------------------
# build_audit_record — metadata context preservation
# ---------------------------------------------------------------------------


def test_build_audit_record_metadata_context_fully_preserved() -> None:
    """org_id, user_id, project_id, repo_id, feature_name, agent_key, pipeline_stage, purpose."""
    metadata = LLMCallMetadata(
        org_id="org-123",
        user_id="user-456",
        project_id="proj-789",
        repo_id="repo-111",
        feature_name="verification",
        agent_key="verifier",
        pipeline_stage="verification_pass",
        purpose="Verify threat model completeness",
    )
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.structured.value,
        model_alias="verifier",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.success.value,
        latency_ms=300,
    )
    assert record.org_id == "org-123"
    assert record.user_id == "user-456"
    assert record.project_id == "proj-789"
    assert record.repo_id == "repo-111"
    assert record.feature_name == "verification"
    assert record.agent_key == "verifier"
    assert record.pipeline_stage == "verification_pass"
    assert record.purpose == "Verify threat model completeness"


def test_build_audit_record_call_id_populated() -> None:
    """Every audit record must have a non-empty call_id."""
    record = _make_audit_record()
    assert record.call_id
    assert len(record.call_id) > 0


# ---------------------------------------------------------------------------
# build_audit_record — correlation IDs (LangSmith, OTEL, LiteLLM)
# ---------------------------------------------------------------------------


def test_build_audit_record_stores_correlation_ids() -> None:
    """trace_id, span_id, langsmith_run_id, litellm_request_id are all preserved."""
    metadata = _make_metadata()
    call_id = str(uuid.uuid4())
    record = build_audit_record(
        call_id=call_id,
        request_type=RequestType.chat.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.success.value,
        latency_ms=200,
        trace_id="trace-abc-123",
        span_id="span-def-456",
        langsmith_run_id="ls-run-xyz-789",
        litellm_request_id="litellm-req-111",
    )
    assert record.call_id == call_id
    assert record.trace_id == "trace-abc-123"
    assert record.span_id == "span-def-456"
    assert record.langsmith_run_id == "ls-run-xyz-789"
    assert record.litellm_request_id == "litellm-req-111"


# ---------------------------------------------------------------------------
# build_audit_record — request types
# ---------------------------------------------------------------------------


def test_build_audit_record_embedding_request_type() -> None:
    """Embedding audit records use request_type=embedding."""
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.embedding.value,
        model_alias="embedding",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.success.value,
        latency_ms=50,
        prompt_messages=[{"role": "user", "content": "text to embed"}],
    )
    assert record.request_type == RequestType.embedding.value
    # Hash is still computed even for embedding input
    assert record.prompt_hash is not None


def test_build_audit_record_streaming_request_type() -> None:
    """Streaming audit records use request_type=streaming."""
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.streaming.value,
        model_alias="agent_fast",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.success.value,
        latency_ms=1500,
    )
    assert record.request_type == RequestType.streaming.value


def test_build_audit_record_structured_request_type() -> None:
    """Structured audit records use request_type=structured."""
    metadata = _make_metadata()
    record = build_audit_record(
        call_id=str(uuid.uuid4()),
        request_type=RequestType.structured.value,
        model_alias="agent_reasoner",
        profile_id="default",
        routing_mode="litellm_proxy",
        metadata=metadata,
        status=AuditStatus.success.value,
        latency_ms=400,
    )
    assert record.request_type == RequestType.structured.value


# ---------------------------------------------------------------------------
# write_audit_record resilience — DB failure must never propagate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_write_audit_record_async_resilient_to_db_failure() -> None:
    """write_audit_record_async() must not raise when DB write fails."""
    record = _make_audit_record()
    with patch(
        "ai_runtime.audit._write_audit_record_async",
        new_callable=AsyncMock,
    ) as mock_persist:
        mock_persist.side_effect = Exception("DB connection failed")
        # Must not raise; audit failure is non-fatal
        await write_audit_record_async(record)


def test_write_audit_record_sync_resilient_to_db_failure() -> None:
    """Sync write_audit_record() must not raise when the async loop fails."""
    record = _make_audit_record()
    with patch(
        "ai_runtime.audit._write_audit_record_async",
        new_callable=AsyncMock,
    ) as mock_persist:
        mock_persist.side_effect = Exception("DB error")
        # Must not raise
        write_audit_record(record)


@pytest.mark.asyncio
async def test_audit_disabled_skips_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """When LLM_AUDIT_LOGGING_ENABLED=false, DB write is skipped entirely."""
    monkeypatch.setenv("LLM_AUDIT_LOGGING_ENABLED", "false")
    record = _make_audit_record()
    with patch(
        "ai_runtime.audit._write_audit_record_async",
        new_callable=AsyncMock,
    ) as mock_persist:
        await write_audit_record_async(record)
        mock_persist.assert_not_called()


@pytest.mark.asyncio
async def test_security_feature_always_audited_regardless_of_sample_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security features bypass sample rate and are always written."""
    monkeypatch.setenv("LLM_AUDIT_SAMPLE_RATE", "0.0")
    monkeypatch.setenv("LLM_AUDIT_ALWAYS_LOG_SECURITY", "true")
    monkeypatch.setenv("LLM_AUDIT_LOGGING_ENABLED", "true")
    # Use a security feature name
    record = _make_audit_record(feature_name="threat_modeling")
    with patch(
        "ai_runtime.audit._write_audit_record_async",
        new_callable=AsyncMock,
    ) as mock_persist:
        await write_audit_record_async(record)
        mock_persist.assert_called_once()


@pytest.mark.asyncio
async def test_non_security_feature_sampled_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-security features are skipped when sample rate is 0.0."""
    monkeypatch.setenv("LLM_AUDIT_SAMPLE_RATE", "0.0")
    monkeypatch.setenv("LLM_AUDIT_ALWAYS_LOG_SECURITY", "true")
    monkeypatch.setenv("LLM_AUDIT_LOGGING_ENABLED", "true")
    # Non-security feature
    record = _make_audit_record(feature_name="unknown_feature")
    with patch(
        "ai_runtime.audit._write_audit_record_async",
        new_callable=AsyncMock,
    ) as mock_persist:
        await write_audit_record_async(record)
        mock_persist.assert_not_called()
