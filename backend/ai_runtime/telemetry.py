"""
OpenTelemetry + LangSmith observability for the AI runtime.

LangSmith is fully optional — all LangSmith operations are wrapped in
try/except so failure never breaks agent execution.

OTEL spans are created for LLM calls and agent graph nodes.

Structured outcome telemetry:
    Every LLM call can emit an ``emit_llm_outcome()`` record with a typed
    ``LLMOutcome`` enum value so dashboards can filter by outcome without
    string matching. Correlation IDs propagate from Celery task IDs through
    all nested agent/sub-agent calls.

Environment variables:
    LANGSMITH_TRACING=true       Enable LangSmith tracing
    LANGSMITH_API_KEY=...        LangSmith API key (never log this)
    LANGSMITH_PROJECT=...        Project name (e.g. cognitivtrust-ai-runtime)
    LANGSMITH_ENDPOINT=...       API endpoint
    LANGSMITH_CAPTURE_CONTENT=false  Send prompt/response to LangSmith (default off)
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from enum import Enum
from typing import Any, Generator

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured outcome enum
# ---------------------------------------------------------------------------


class LLMOutcome(str, Enum):
    """Typed outcome for every LLM call — use in dashboards instead of string matching."""

    success = "success"
    timeout = "timeout"
    tool_error = "tool_error"
    empty_output = "empty_output"
    rate_limited = "rate_limited"
    fallback_used = "fallback_used"
    cancelled = "cancelled"
    error = "error"


def emit_llm_outcome(
    outcome: LLMOutcome,
    *,
    correlation_id: str | None = None,
    stage_name: str | None = None,
    agent_key: str | None = None,
    alias: str | None = None,
    effective_timeout_s: float | None = None,
    effective_retries: int | None = None,
    token_in: int | None = None,
    token_out: int | None = None,
    latency_ms: int | None = None,
    fallback_from: str | None = None,
    fallback_to: str | None = None,
    error_type: str | None = None,
) -> None:
    """Emit a structured telemetry record for an LLM call outcome.

    Logs a structured record at INFO level. No prompt/response content is
    included unless AI_CAPTURE_CONTENT=1 is set. Correlation IDs are always
    included so records can be joined across nested calls.

    Args:
        outcome: The typed call outcome (LLMOutcome enum).
        correlation_id: Propagated from Celery task ID / parent call.
        stage_name: Pipeline stage (runtime_config, architecture, …).
        agent_key: Agent identifier (architecture, threat_modeler, …).
        alias: Model alias used for this call.
        effective_timeout_s: Actual timeout applied to the call.
        effective_retries: Number of retries attempted.
        token_in: Input tokens consumed.
        token_out: Output tokens produced.
        latency_ms: Total call latency in milliseconds.
        fallback_from: Model alias that failed (when fallback_used).
        fallback_to: Model alias that succeeded (when fallback_used).
        error_type: Exception class name on error outcomes.
    """
    record: dict[str, Any] = {
        "event": "llm_outcome",
        "outcome": outcome.value,
        "ts": time.time(),
    }
    if correlation_id:
        record["correlation_id"] = correlation_id
    if stage_name:
        record["stage"] = stage_name
    if agent_key:
        record["agent_key"] = agent_key
    if alias:
        record["alias"] = alias
    if effective_timeout_s is not None:
        record["effective_timeout_s"] = round(effective_timeout_s, 1)
    if effective_retries is not None:
        record["effective_retries"] = effective_retries
    if token_in is not None:
        record["token_in"] = token_in
    if token_out is not None:
        record["token_out"] = token_out
    if latency_ms is not None:
        record["latency_ms"] = latency_ms
    if fallback_from:
        record["fallback_from"] = fallback_from
    if fallback_to:
        record["fallback_to"] = fallback_to
    if error_type:
        record["error_type"] = error_type

    logger.info("llm_outcome %s", record)


# ---------------------------------------------------------------------------
# LangSmith setup
# ---------------------------------------------------------------------------


def _langsmith_enabled() -> bool:
    return os.environ.get("LANGSMITH_TRACING", "false").lower() in ("1", "true", "yes")


def _langsmith_capture_content() -> bool:
    return os.environ.get("LANGSMITH_CAPTURE_CONTENT", "false").lower() in (
        "1",
        "true",
        "yes",
    )


def _ai_capture_content() -> bool:
    return os.environ.get("AI_CAPTURE_CONTENT", "false").lower() in ("1", "true", "yes")


def setup_langsmith() -> bool:
    """Configure LangSmith tracing from environment variables.

    Returns True if LangSmith was successfully configured.
    """
    if not _langsmith_enabled():
        return False
    try:
        api_key = os.environ.get("LANGSMITH_API_KEY", "")
        if not api_key:
            logger.warning("LANGSMITH_TRACING=true but LANGSMITH_API_KEY is not set; disabling.")
            return False

        os.environ.setdefault(
            "LANGSMITH_PROJECT",
            os.environ.get("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime"),
        )
        os.environ.setdefault(
            "LANGCHAIN_ENDPOINT",
            os.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"),
        )
        # Activate LangChain/LangSmith tracing
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = api_key
        os.environ["LANGCHAIN_PROJECT"] = os.environ["LANGSMITH_PROJECT"]

        # Reset any cached traceable wrappers so they are rebuilt with tracing active.
        # This guards against modules that imported llm_router before setup_langsmith() ran.
        try:
            from ai_runtime.llm_router import reset_chat_traceable_cache  # type: ignore[import]

            reset_chat_traceable_cache()
        except Exception:
            pass

        logger.info(
            "LangSmith tracing enabled: project=%s endpoint=%s",
            os.environ["LANGSMITH_PROJECT"],
            os.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com"),
        )
        return True
    except Exception as exc:
        logger.warning("LangSmith setup failed (non-fatal): %s", exc)
        return False


# ---------------------------------------------------------------------------
# OTEL helpers
# ---------------------------------------------------------------------------


def _get_tracer() -> Any:
    """Return OTEL tracer or None if OTEL is not configured."""
    try:
        from opentelemetry import trace  # type: ignore[import-untyped]

        return trace.get_tracer("ai_runtime")
    except Exception:
        return None


def get_current_trace_ids() -> tuple[str | None, str | None]:
    """Return (trace_id_hex, span_id_hex) from the current OTEL context."""
    try:
        from opentelemetry import trace  # type: ignore[import-untyped]

        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx and ctx.is_valid:
            trace_id = format(ctx.trace_id, "032x")
            span_id = format(ctx.span_id, "016x")
            return trace_id, span_id
    except Exception:
        pass
    return None, None


@contextmanager
def llm_call_span(
    alias: str,
    *,
    feature_name: str = "unknown",
    agent_key: str = "unknown",
    model: str | None = None,
) -> Generator[Any, None, None]:
    """Context manager that wraps an LLM call in an OTEL span."""
    tracer = _get_tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(
        f"llm.call.{alias}",
        attributes={
            "ai.alias": alias,
            "ai.feature_name": feature_name,
            "ai.agent_key": agent_key,
            "ai.model": model or "",
        },
    ) as span:
        yield span


@contextmanager
def agent_node_span(
    node_name: str,
    *,
    agent_key: str = "unknown",
    feature_name: str = "unknown",
) -> Generator[Any, None, None]:
    """Context manager for a LangGraph node execution span."""
    tracer = _get_tracer()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(
        f"agent.node.{node_name}",
        attributes={
            "ai.node": node_name,
            "ai.agent_key": agent_key,
            "ai.feature_name": feature_name,
        },
    ) as span:
        yield span


# ---------------------------------------------------------------------------
# LangSmith run metadata helpers
# ---------------------------------------------------------------------------


def get_langsmith_run_id() -> str | None:
    """Get the current LangSmith run ID from LangChain callback context."""
    if not _langsmith_enabled():
        return None
    try:
        from langchain_core.tracers.context import get_callback_manager  # type: ignore[import-untyped]

        manager = get_callback_manager()
        if manager and hasattr(manager, "run_id"):
            return str(manager.run_id)
    except Exception:
        pass
    return None


def build_langsmith_tags(
    *,
    feature_name: str = "unknown",
    agent_key: str = "unknown",
    model_alias: str = "unknown",
    provider: str | None = None,
    profile_id: str = "default",
    pipeline_stage: str = "unknown",
    env: str | None = None,
) -> list[str]:
    """Build LangSmith run tags from safe metadata (no PII or secrets)."""
    tags = [
        f"feature:{feature_name}",
        f"agent:{agent_key}",
        f"alias:{model_alias}",
        f"stage:{pipeline_stage}",
        f"profile:{profile_id}",
    ]
    if provider:
        tags.append(f"provider:{provider}")
    env_name = env or os.environ.get("ENVIRONMENT", "unknown")
    tags.append(f"env:{env_name}")
    return tags


def build_langsmith_metadata(
    *,
    call_id: str,
    trace_id: str | None = None,
    feature_name: str = "unknown",
    agent_key: str = "unknown",
    model_alias: str = "unknown",
    resolved_model: str | None = None,
    provider: str | None = None,
    profile_id: str = "default",
    pipeline_stage: str = "unknown",
    purpose: str = "",
    fallback_used: bool = False,
    fallback_from: str | None = None,
    fallback_to: str | None = None,
    org_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Build LangSmith run metadata dict from safe metadata."""
    meta: dict[str, Any] = {
        "call_id": call_id,
        "feature_name": feature_name,
        "agent_key": agent_key,
        "model_alias": model_alias,
        "pipeline_stage": pipeline_stage,
        "profile_id": profile_id,
        "fallback_used": fallback_used,
    }
    if trace_id:
        meta["otel_trace_id"] = trace_id
    if resolved_model:
        meta["resolved_model"] = resolved_model
    if provider:
        meta["provider"] = provider
    if purpose:
        meta["purpose"] = purpose
    if fallback_from:
        meta["fallback_from"] = fallback_from
    if fallback_to:
        meta["fallback_to"] = fallback_to

    # Only include org/project IDs if policy allows
    if os.environ.get("LANGSMITH_TAG_ORG_ID", "false").lower() in ("1", "true", "yes"):
        if org_id:
            meta["org_id"] = org_id
        if project_id:
            meta["project_id"] = project_id

    return meta


# ---------------------------------------------------------------------------
# LangSmith usage reporting
# ---------------------------------------------------------------------------


def resolve_llm_cost_usd(
    *,
    total_cost: float | None,
    resolved_model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    """Return LiteLLM cost when present; otherwise estimate from platform pricing."""
    if total_cost is not None:
        return total_cost
    try:
        from services.metrics.model_pricing import compute_cost_usd

        return compute_cost_usd(resolved_model, input_tokens, output_tokens)
    except Exception:
        return None


def build_usage_metadata(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    total_tokens: int | None = None,
    total_cost: float | None = None,
    resolved_model: str | None = None,
) -> dict[str, Any]:
    """Build LangSmith ``usage_metadata`` (tokens + cost only)."""
    usage: dict[str, Any] = {}
    if input_tokens is not None:
        usage["input_tokens"] = input_tokens
    if output_tokens is not None:
        usage["output_tokens"] = output_tokens
    if total_tokens is not None:
        usage["total_tokens"] = total_tokens
    elif input_tokens is not None and output_tokens is not None:
        usage["total_tokens"] = input_tokens + output_tokens
    cost = resolve_llm_cost_usd(
        total_cost=total_cost,
        resolved_model=resolved_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    if cost is not None:
        usage["total_cost"] = cost
    return usage


def build_ls_model_metadata(
    *,
    resolved_model: str | None = None,
    provider: str | None = None,
) -> dict[str, Any]:
    """Build run ``metadata`` fields for LangSmith model identification (``ls_*``)."""
    meta: dict[str, Any] = {}
    if resolved_model:
        model_name = resolved_model.split("/")[-1] if "/" in resolved_model else resolved_model
        meta["ls_model_name"] = model_name
    if provider:
        meta["ls_provider"] = provider
    elif resolved_model and "/" in resolved_model:
        meta["ls_provider"] = resolved_model.split("/")[0]
    return meta


def report_usage_to_langsmith(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    total_tokens: int | None = None,
    total_cost: float | None = None,
    resolved_model: str | None = None,
    provider: str | None = None,
) -> None:
    """Patch the current LangSmith run with token counts and cost.

    Tokens and cost appear in the LangSmith UI when:
    - The call runs inside a ``@traceable(run_type="llm")`` context (see llm_router), and/or
    - The traced function returns a dict containing ``usage_metadata``.

    ``total_cost`` is written directly — no LangSmith Settings → Models pricing rows
    are required. When LiteLLM does not return ``response_cost``, cost is estimated
    from ``services.metrics.model_pricing``.
    """
    if not _langsmith_enabled():
        return
    usage_metadata = build_usage_metadata(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        total_cost=total_cost,
        resolved_model=resolved_model,
    )
    if not usage_metadata:
        return
    try:
        from langsmith import get_current_run_tree  # type: ignore[import-untyped]

        run = get_current_run_tree()
        if run is None:
            if usage_metadata.get("total_tokens"):
                logger.warning(
                    "report_usage_to_langsmith: no active LangSmith run but tokens=%s — "
                    "ensure LANGSMITH_TRACING=true is set before the first llm_router import",
                    usage_metadata.get("total_tokens"),
                )
            else:
                logger.debug(
                    "report_usage_to_langsmith: no active LangSmith run (tokens=%s)",
                    usage_metadata.get("total_tokens"),
                )
            return

        run.set(usage_metadata=usage_metadata)
        ls_meta = build_ls_model_metadata(resolved_model=resolved_model, provider=provider)
        if ls_meta:
            existing = dict(run.metadata or {})
            existing.update(ls_meta)
            run.set(metadata=existing)
    except Exception as exc:
        logger.debug("report_usage_to_langsmith failed (non-fatal): %s", exc)


def finalize_langsmith_trace_usage(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    total_cost: float | None = None,
    resolved_model: str | None = None,
    provider: str | None = None,
    langsmith_run_id: str | None = None,
) -> None:
    """Patch the root LangGraph trace with aggregated agent token/cost totals.

    Called after ``graph.ainvoke()`` returns.  Two paths are attempted:

    * **Path 1 (run tree):** when this function is called from inside a
      ``@traceable`` scope (e.g. a parent agent), ``get_current_run_tree()``
      returns the active run and ``usage_metadata`` is set directly.
    * **Path 2 (Client):** when ``langsmith_run_id`` is a valid LangSmith run
      UUID (e.g. obtained from callbacks), the root run is patched via the
      LangSmith REST Client.  This is a belt-and-suspenders complement to the
      automatic aggregation that LangSmith performs from ``run_type="llm"``
      children.

    In the common case (top-level ``LangGraphRuntime.run()``), neither path
    succeeds because the graph context has already closed — that is fine because
    LangSmith automatically aggregates token/cost totals from every
    ``llm_router.chat`` child run.
    """
    if not _langsmith_enabled():
        return
    usage_metadata = build_usage_metadata(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_cost=total_cost,
        resolved_model=resolved_model,
    )
    if not usage_metadata:
        return

    # Path 1: active run tree (inside a @traceable context)
    try:
        from langsmith import get_current_run_tree  # type: ignore[import-untyped]

        run = get_current_run_tree()
        if run is not None:
            run.set(usage_metadata=usage_metadata)
            ls_meta = build_ls_model_metadata(resolved_model=resolved_model, provider=provider)
            if ls_meta:
                existing = dict(run.metadata or {})
                existing.update(ls_meta)
                run.set(metadata=existing)
            return
    except Exception:
        pass

    # Path 2: direct Client update using a caller-supplied LangSmith run UUID.
    # Only attempted when langsmith_run_id is a real LangSmith run UUID (not our
    # internal call_id). Skip silently when absent — the child-run aggregation
    # already ensures the root shows correct token/cost totals in the UI.
    if langsmith_run_id:
        try:
            from langsmith import Client  # type: ignore[import-untyped]

            client = Client()
            ls_meta = build_ls_model_metadata(resolved_model=resolved_model, provider=provider)
            extra: dict[str, Any] = {"usage_metadata": usage_metadata}
            if ls_meta:
                extra["metadata"] = ls_meta
            client.update_run(langsmith_run_id, extra=extra)
            logger.debug(
                "finalize_langsmith_trace_usage: patched run %s via Client (tokens=%s)",
                langsmith_run_id,
                usage_metadata.get("total_tokens"),
            )
        except Exception as exc:
            logger.debug("finalize_langsmith_trace_usage Client patch failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# LangSmith RunnableConfig helper
# ---------------------------------------------------------------------------


def get_langsmith_config(
    *,
    call_id: str,
    trace_id: str | None = None,
    feature_name: str = "unknown",
    agent_key: str = "unknown",
    model_alias: str = "unknown",
    resolved_model: str | None = None,
    provider: str | None = None,
    profile_id: str = "default",
    pipeline_stage: str = "unknown",
    purpose: str = "",
    fallback_used: bool = False,
    org_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any] | None:
    """Return a LangChain RunnableConfig dict for LangSmith if tracing is enabled."""
    if not _langsmith_enabled():
        return None
    try:
        tags = build_langsmith_tags(
            feature_name=feature_name,
            agent_key=agent_key,
            model_alias=model_alias,
            provider=provider,
            profile_id=profile_id,
            pipeline_stage=pipeline_stage,
        )
        metadata = build_langsmith_metadata(
            call_id=call_id,
            trace_id=trace_id,
            feature_name=feature_name,
            agent_key=agent_key,
            model_alias=model_alias,
            resolved_model=resolved_model,
            provider=provider,
            profile_id=profile_id,
            pipeline_stage=pipeline_stage,
            purpose=purpose,
            fallback_used=fallback_used,
            org_id=org_id,
            project_id=project_id,
        )
        return {
            "tags": tags,
            "metadata": metadata,
            "run_name": f"{feature_name}.{agent_key}.{model_alias}",
        }
    except Exception as exc:
        logger.debug("Could not build LangSmith config: %s", exc)
        return None
