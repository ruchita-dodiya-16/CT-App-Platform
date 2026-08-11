"""
Enterprise LLM call audit logging.

Every LLM call through llm_router creates an LLMCallAuditRecord and
writes it to the database table `llm_call_audit_logs`.

Design principles:
- Audit write failure NEVER fails the LLM call.
- Async non-blocking write via asyncio task.
- AI_CAPTURE_CONTENT=false (default): only prompt hashes, no raw content.
- Security-sensitive calls always audited regardless of sampling.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from ai_runtime.errors import AuditWriteError
from ai_runtime.schemas import AuditStatus, LLMCallAuditRecord
from ai_runtime.secrets import hash_content, redact_error_message, safe_prompt_preview

logger = logging.getLogger(__name__)

_SECURITY_FEATURES = frozenset(
    {"project_analysis", "threat_modeling", "verification", "pr_analysis", "mcp_security"}
)


def _audit_enabled() -> bool:
    return os.environ.get("LLM_AUDIT_LOGGING_ENABLED", "true").lower() in ("1", "true", "yes")


def _capture_allowed() -> bool:
    return os.environ.get("AI_CAPTURE_CONTENT", "false").lower() in ("1", "true", "yes")


def _capture_preview_allowed() -> bool:
    return os.environ.get("LLM_AUDIT_CAPTURE_PROMPT_PREVIEW", "false").lower() in (
        "1",
        "true",
        "yes",
    )


def _preview_max_chars() -> int:
    return int(os.environ.get("LLM_AUDIT_PROMPT_PREVIEW_CHARS", "300"))


def _always_log_security() -> bool:
    return os.environ.get("LLM_AUDIT_ALWAYS_LOG_SECURITY", "true").lower() in (
        "1",
        "true",
        "yes",
    )


def _sample_rate() -> float:
    return float(os.environ.get("LLM_AUDIT_SAMPLE_RATE", "1.0"))


def _is_security_feature(feature_name: str) -> bool:
    return feature_name.lower() in _SECURITY_FEATURES


def _should_audit(feature_name: str) -> bool:
    if not _audit_enabled():
        return False
    # Security-sensitive calls always audited
    if _always_log_security() and _is_security_feature(feature_name):
        return True
    # Sampling for other calls
    rate = _sample_rate()
    if rate >= 1.0:
        return True
    import random

    return random.random() < rate


def build_audit_record(
    *,
    call_id: str,
    request_type: str,
    model_alias: str,
    profile_id: str,
    routing_mode: str,
    metadata: Any,
    prompt_messages: list[dict[str, Any]] | None = None,
    response_content: str | None = None,
    resolved_model: str | None = None,
    provider: str | None = None,
    status: str = AuditStatus.success.value,
    error_type: str | None = None,
    error_message: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    estimated_cost_usd: float | None = None,
    latency_ms: int = 0,
    fallback_used: bool = False,
    fallback_from: str | None = None,
    fallback_to: str | None = None,
    litellm_request_id: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    langsmith_run_id: str | None = None,
) -> LLMCallAuditRecord:
    """Build an audit record from call metadata."""
    capture = _capture_allowed()
    preview_allowed = _capture_preview_allowed()

    # Prompt hash (always)
    prompt_text = ""
    if prompt_messages:
        prompt_text = "\n".join(
            str(m.get("content", "")) for m in prompt_messages if isinstance(m, dict)
        )
    prompt_hash = hash_content(prompt_text) if prompt_text else None

    # Prompt preview (only if capture enabled)
    prompt_preview = safe_prompt_preview(
        prompt_text,
        max_chars=_preview_max_chars(),
        capture_allowed=preview_allowed,
    )

    # Response hash
    response_hash = hash_content(response_content) if response_content else None

    # Redacted error
    redacted_error = None
    if error_message:
        redacted_error = redact_error_message(error_message)[:500]

    # Extract context from metadata
    org_id = None
    user_id = None
    project_id = None
    repo_id = None
    feature_name = "unknown"
    agent_key = "unknown"
    pipeline_stage = "unknown"
    purpose = ""

    if metadata is not None:
        if hasattr(metadata, "org_id"):
            org_id = str(metadata.org_id) if metadata.org_id is not None else None
        if hasattr(metadata, "user_id"):
            user_id = str(metadata.user_id) if metadata.user_id is not None else None
        if hasattr(metadata, "project_id"):
            project_id = (
                str(metadata.project_id) if metadata.project_id is not None else None
            )
        if hasattr(metadata, "repo_id"):
            repo_id = str(metadata.repo_id) if metadata.repo_id is not None else None
        if hasattr(metadata, "feature_name"):
            feature_name = metadata.feature_name or "unknown"
        if hasattr(metadata, "agent_key"):
            agent_key = metadata.agent_key or "unknown"
        if hasattr(metadata, "pipeline_stage"):
            pipeline_stage = metadata.pipeline_stage or "unknown"
        if hasattr(metadata, "purpose"):
            purpose = metadata.purpose or ""

    if not purpose:
        logger.warning(
            "LLM call for alias=%s feature=%s agent=%s has no purpose/reason set.",
            model_alias,
            feature_name,
            agent_key,
        )

    return LLMCallAuditRecord(
        call_id=call_id,
        trace_id=trace_id,
        span_id=span_id,
        langsmith_run_id=langsmith_run_id,
        litellm_request_id=litellm_request_id,
        org_id=org_id,
        user_id=user_id,
        project_id=project_id,
        repo_id=repo_id,
        feature_name=feature_name,
        agent_key=agent_key,
        pipeline_stage=pipeline_stage,
        purpose=purpose,
        model_alias=model_alias,
        resolved_model=resolved_model,
        provider=provider,
        profile_id=profile_id,
        routing_mode=routing_mode,
        fallback_used=fallback_used,
        fallback_from=fallback_from,
        fallback_to=fallback_to,
        request_type=request_type,
        prompt_hash=prompt_hash,
        prompt_preview_redacted=prompt_preview,
        response_hash=response_hash,
        raw_prompt_allowed=capture,
        status=status,
        error_type=error_type,
        error_message_redacted=redacted_error,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=estimated_cost_usd,
        latency_ms=latency_ms,
    )


async def _write_audit_record_async(record: LLMCallAuditRecord) -> None:
    """Write audit record to DB. Swallows exceptions to never block LLM calls."""
    try:
        from database.db import SessionLocal  # type: ignore[import-untyped]

        async with SessionLocal() as session:  # type: ignore[attr-defined]
            data = record.model_dump(exclude_none=False)
            from sqlalchemy import text  # type: ignore[import-untyped]

            await session.execute(
                text(
                    """
                    INSERT INTO llm_call_audit_logs (
                        call_id, trace_id, span_id, langsmith_run_id, litellm_request_id,
                        org_id, user_id, project_id, repo_id,
                        feature_name, agent_key, pipeline_stage, purpose,
                        model_alias, resolved_model, provider, profile_id, routing_mode,
                        fallback_used, fallback_from, fallback_to,
                        request_type, prompt_hash, prompt_preview_redacted, response_hash,
                        raw_prompt_allowed, status, error_type, error_message_redacted,
                        input_tokens, output_tokens, total_tokens, estimated_cost_usd,
                        latency_ms, created_at
                    ) VALUES (
                        :call_id, :trace_id, :span_id, :langsmith_run_id, :litellm_request_id,
                        :org_id, :user_id, :project_id, :repo_id,
                        :feature_name, :agent_key, :pipeline_stage, :purpose,
                        :model_alias, :resolved_model, :provider, :profile_id, :routing_mode,
                        :fallback_used, :fallback_from, :fallback_to,
                        :request_type, :prompt_hash, :prompt_preview_redacted, :response_hash,
                        :raw_prompt_allowed, :status, :error_type, :error_message_redacted,
                        :input_tokens, :output_tokens, :total_tokens, :estimated_cost_usd,
                        :latency_ms, :created_at
                    )
                    """
                ),
                data,
            )
            await session.commit()
    except Exception as exc:
        # Never propagate audit failures
        logger.warning(
            "Audit write failed (non-fatal) call_id=%s: %s",
            record.call_id,
            exc,
        )


def write_audit_record(record: LLMCallAuditRecord) -> None:
    """Fire-and-forget audit write. Safe to call from sync or async context."""
    feature_name = record.feature_name or "unknown"
    if not _should_audit(feature_name):
        return
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            loop.create_task(_write_audit_record_async(record))
        else:
            loop.run_until_complete(_write_audit_record_async(record))
    except Exception as exc:
        logger.warning("Could not schedule audit write: %s", exc)


async def write_audit_record_async(record: LLMCallAuditRecord) -> None:
    """Async version: schedule audit write as background task."""
    feature_name = record.feature_name or "unknown"
    if not _should_audit(feature_name):
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_write_audit_record_async(record))
    except RuntimeError:
        # Not in async context - skip silently
        logger.debug("No running event loop for audit write; skipping.")
    except Exception as exc:
        logger.warning("Could not schedule async audit write: %s", exc)
