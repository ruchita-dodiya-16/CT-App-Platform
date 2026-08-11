"""
Central LLM router for the AI runtime.

All LLM calls from business logic MUST go through this module.
No business code imports provider SDKs directly.

Supported call types:
  - chat()      — Standard chat completion
  - structured()— JSON/schema-constrained output
  - embed()     — Text embeddings
  - stream()    — Streaming chat (returns async generator)

Routing:
  All calls go through LiteLLM Python SDK pointed at the LiteLLM proxy.
  The proxy holds all provider credentials (ADR-008).
  Direct SDK routing is available for dev/local if ROUTING_MODE=litellm_direct.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from typing import Any, AsyncGenerator, Type

from ai_runtime.audit import build_audit_record, write_audit_record_async
from ai_runtime.config import get_alias_config, get_litellm_base_url, get_profile
from ai_runtime.errors import (
    AliasNotFoundError,
    LLMFallbackError,
    LLMInvalidResponseError,
    LLMRouterError,
    LLMTimeoutError,
    ProfileNotFoundError,
)
from ai_runtime.schemas import (
    AuditStatus,
    LLMCallMetadata,
    LLMChatResponse,
    LLMEmbedResponse,
    RequestType,
)
from ai_runtime.telemetry import (
    get_current_trace_ids,
    get_langsmith_run_id,
    llm_call_span,
    report_usage_to_langsmith,
    resolve_llm_cost_usd,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 529}


# ---------------------------------------------------------------------------
# LiteLLM client helpers
# ---------------------------------------------------------------------------


def _get_litellm_api_base(profile_id: str | None = None) -> str:
    return get_litellm_base_url(profile_id)


def _get_master_key() -> str | None:
    return os.environ.get("LITELLM_MASTER_KEY")


_PROVIDER_KEY_ENV_MAP = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "azure": "AZURE_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "google": "GEMINI_API_KEY",
    "voyage": "VOYAGE_API_KEY",
}


def _resolve_fallback_api_key(model_name: str, primary_key: str | None) -> str | None:
    """Resolve the correct API key for a fallback model based on its provider prefix."""
    provider = model_name.split("/")[0].lower() if "/" in model_name else ""
    env_var = _PROVIDER_KEY_ENV_MAP.get(provider)
    if env_var:
        key = os.environ.get(env_var)
        if key:
            return key
    master = _get_master_key()
    if master:
        return master
    return None


def _fallback_key_available(model_name: str, primary_key: str | None) -> bool:
    """Return True if a usable API key exists for this fallback model."""
    key = _resolve_fallback_api_key(model_name, primary_key)
    if not key:
        return False
    # Reject cross-provider key reuse: if provider is openai/azure but key starts
    # with Anthropic prefix (sk-ant-), it will fail.
    provider = model_name.split("/")[0].lower() if "/" in model_name else ""
    if provider in ("openai", "azure") and key.startswith("sk-ant-"):
        return False
    if provider == "anthropic" and not key.startswith("sk-ant-"):
        return False
    return True


def _resolve_litellm_api_base(
    profile: Any,
    alias_cfg: Any,
    profile_id: str | None,
) -> str | None:
    """Return api_base for LiteLLM only when the active profile routes through the proxy."""
    if profile.routing_mode == "litellm_proxy":
        return alias_cfg.api_base or get_litellm_base_url(profile_id)
    if profile.routing_mode == "openai_compatible":
        return alias_cfg.api_base
    # litellm_direct: use provider default endpoints (Anthropic/OpenAI APIs).
    return alias_cfg.api_base or None


def _build_litellm_kwargs(
    model: str,
    messages: list[dict[str, Any]],
    *,
    temperature: float,
    max_tokens: int,
    timeout: float,
    api_base: str | None,
    api_key: str | None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    response_format: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    kw: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": timeout,
    }
    if api_base:
        kw["api_base"] = api_base
    if api_key:
        kw["api_key"] = api_key
    if tools:
        kw["tools"] = tools
        if tool_choice:
            kw["tool_choice"] = tool_choice
    if response_format:
        kw["response_format"] = response_format
    if extra:
        kw.update({k: v for k, v in extra.items() if k not in kw})
    return kw


def _usage_field(usage: Any, attr: str, key: str) -> int | None:
    """Read a token-count field from an object or dict, returning None if absent."""
    if isinstance(usage, dict):
        v = usage.get(key) if usage.get(key) is not None else usage.get(attr)
    else:
        v = getattr(usage, attr, None)
    return int(v) if v is not None else None


def _extract_usage(response: Any) -> dict[str, Any]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    return {
        "input_tokens": _usage_field(usage, "prompt_tokens", "input_tokens"),
        "output_tokens": _usage_field(usage, "completion_tokens", "output_tokens"),
        "total_tokens": _usage_field(usage, "total_tokens", "total_tokens"),
    }


def _extract_cost(response: Any) -> float | None:
    return getattr(response, "_hidden_params", {}).get("response_cost")


def _extract_model_info(response: Any) -> tuple[str | None, str | None]:
    model = getattr(response, "model", None)
    # Provider usually encoded in model string, e.g. "anthropic/claude-sonnet-4-5"
    provider: str | None = None
    if model and "/" in model:
        provider = model.split("/")[0]
    return model, provider


def _extract_litellm_request_id(response: Any) -> str | None:
    try:
        return getattr(response, "_hidden_params", {}).get("litellm_call_id")
    except Exception:
        return None


def _extract_tool_calls(response: Any) -> list[dict[str, Any]]:
    try:
        choice = response.choices[0]
        raw_calls = getattr(choice.message, "tool_calls", None) or []
        result: list[dict[str, Any]] = []
        for tc in raw_calls:
            result.append(
                {
                    "id": getattr(tc, "id", str(uuid.uuid4())),
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                }
            )
        return result
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Internal retry helper
# ---------------------------------------------------------------------------


async def _call_with_retry(
    litellm_kwargs: dict[str, Any],
    *,
    retries: int,
    timeout_s: float,
    deadline_monotonic: float | None = None,
) -> Any:
    """Call litellm.acompletion with exponential backoff retries.

    If deadline_monotonic is set, attempts that would exceed the deadline are
    skipped and LLMTimeoutError is raised immediately, allowing the outer stage
    finally-block to run artifact recovery without waiting for more retries.
    """
    try:
        import litellm  # type: ignore[import-untyped]
    except ImportError as exc:
        raise LLMRouterError("litellm is not installed. Add 'litellm' to backend/requirements.txt.") from exc

    last_exc: Exception | None = None
    for attempt in range(max(1, retries + 1)):
        # Skip this attempt if it would run past the stage deadline
        if deadline_monotonic is not None:
            remaining = deadline_monotonic - time.monotonic()
            if remaining <= 0:
                raise LLMTimeoutError(f"Stage deadline exceeded before LLM attempt {attempt + 1}")
            # Use whichever is smaller: configured timeout or remaining budget
            effective_timeout = min(timeout_s, remaining)
        else:
            effective_timeout = timeout_s

        try:
            return await asyncio.wait_for(
                litellm.acompletion(**litellm_kwargs),
                timeout=effective_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise LLMTimeoutError(f"LLM call timed out after {effective_timeout:.0f}s (attempt {attempt + 1})") from exc
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in _RETRYABLE_STATUS_CODES and attempt < retries:
                delay = 2.0 * (2**attempt)
                # Skip backoff sleep if it would consume remaining budget
                if deadline_monotonic is not None:
                    budget_after_sleep = deadline_monotonic - time.monotonic() - delay
                    if budget_after_sleep <= 0:
                        logger.warning(
                            "LLM call attempt %d/%d failed (status=%s); skipping retry "
                            "— insufficient stage budget remaining",
                            attempt + 1,
                            retries + 1,
                            status_code,
                        )
                        raise
                logger.warning(
                    "LLM call attempt %d/%d failed (status=%s); retrying in %.1fs: %s",
                    attempt + 1,
                    retries + 1,
                    status_code,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
                last_exc = exc
                continue
            raise
    assert last_exc is not None
    raise last_exc


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------


async def _chat_impl(
    alias: str,
    messages: list[dict[str, Any]],
    *,
    profile_id: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    metadata: LLMCallMetadata | None = None,
    timeout_override: float | None = None,
    max_tokens_override: int | None = None,
    temperature_override: float | None = None,
    deadline_monotonic: float | None = None,
) -> LLMChatResponse:
    """Perform a chat completion through the LiteLLM proxy.

    Args:
        alias: Model alias from the active LLM profile.
        messages: OpenAI-format message list.
        profile_id: Override the active profile ID.
        tools: Tool definitions in OpenAI format.
        tool_choice: Tool choice strategy.
        metadata: Call metadata for audit logging.
        timeout_override: Override alias timeout.
        max_tokens_override: Override alias max_tokens.
        temperature_override: Override alias temperature.
        deadline_monotonic: time.monotonic() stage deadline; retry attempts that would
            exceed this deadline are skipped to avoid burning budget.

    Returns:
        LLMChatResponse with content, usage, and metadata.
    """
    if metadata is None:
        metadata = LLMCallMetadata()

    call_id = str(uuid.uuid4())
    trace_id, span_id = get_current_trace_ids()
    langsmith_run_id = get_langsmith_run_id()
    start_ms = time.monotonic()

    # Capture best-effort profile info for failure audit records before profile is resolved
    _audit_profile_id = profile_id or os.environ.get("LLM_PROFILE_ID", "default")
    _audit_routing_mode = "litellm_proxy"

    with llm_call_span(
        alias,
        feature_name=metadata.feature_name,
        agent_key=metadata.agent_key,
    ):
        try:
            try:
                alias_cfg = get_alias_config(alias, profile_id=profile_id)
                profile = get_profile(profile_id)
            except (AliasNotFoundError, ProfileNotFoundError) as exc:
                raise LLMRouterError(str(exc)) from exc

            _audit_profile_id = profile.profile_id
            _audit_routing_mode = profile.routing_mode

            api_base = _resolve_litellm_api_base(profile, alias_cfg, profile_id)
            api_key = None
            if alias_cfg.api_key_env:
                api_key = os.environ.get(alias_cfg.api_key_env)
            if not api_key:
                api_key = _get_master_key()

            temperature = temperature_override if temperature_override is not None else alias_cfg.temperature
            max_tokens = max_tokens_override if max_tokens_override is not None else alias_cfg.max_tokens
            timeout_s = timeout_override if timeout_override is not None else alias_cfg.timeout_seconds

            litellm_kwargs = _build_litellm_kwargs(
                model=alias_cfg.model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout_s,
                api_base=api_base,
                api_key=api_key,
                tools=tools,
                tool_choice=tool_choice,
            )

            fallback_used = False
            fallback_from: str | None = None
            fallback_to: str | None = None
            response_obj: Any = None
            last_exc: Exception | None = None

            # Build list of models to try (primary + fallbacks)
            models_to_try = [alias_cfg.model] + (alias_cfg.fallback_models if alias_cfg.allow_fallback else [])

            for model_name in models_to_try:
                if model_name != alias_cfg.model and not _fallback_key_available(model_name, api_key):
                    logger.warning("Skipping fallback model=%s (no usable API key available)", model_name)
                    continue
                try:
                    kw = dict(litellm_kwargs)
                    kw["model"] = model_name
                    if model_name != alias_cfg.model:
                        kw["api_key"] = _resolve_fallback_api_key(model_name, api_key)
                    response_obj = await _call_with_retry(
                        kw,
                        retries=alias_cfg.retries,
                        timeout_s=timeout_s,
                        deadline_monotonic=deadline_monotonic,
                    )
                    if model_name != alias_cfg.model:
                        fallback_used = True
                        fallback_from = alias_cfg.model
                        fallback_to = model_name
                    break
                except (LLMTimeoutError, Exception) as exc:
                    last_exc = exc
                    if not alias_cfg.allow_fallback or model_name == models_to_try[-1]:
                        raise
                    logger.warning(
                        "LLM call failed for model=%s alias=%s; trying fallback: %s",
                        model_name,
                        alias,
                        exc,
                    )
                    continue

            if response_obj is None:
                raise LLMFallbackError(f"All models exhausted for alias={alias}: {last_exc}")

            # Extract response data
            try:
                content = response_obj.choices[0].message.content or ""
            except Exception:
                content = ""

            tool_calls = _extract_tool_calls(response_obj)
            usage = _extract_usage(response_obj)
            resolved_model, provider = _extract_model_info(response_obj)
            cost = resolve_llm_cost_usd(
                total_cost=_extract_cost(response_obj),
                resolved_model=resolved_model,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
            )
            litellm_request_id = _extract_litellm_request_id(response_obj)
            latency_ms = int((time.monotonic() - start_ms) * 1000)

            response = LLMChatResponse(
                content=content,
                tool_calls=tool_calls,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                estimated_cost_usd=cost,
                resolved_model=resolved_model,
                provider=provider,
                call_id=call_id,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                fallback_from=fallback_from,
                fallback_to=fallback_to,
                litellm_request_id=litellm_request_id,
            )

            # Audit — fire and forget; fallback_success when primary was bypassed
            audit_record = build_audit_record(
                call_id=call_id,
                request_type=RequestType.chat.value,
                model_alias=alias,
                profile_id=profile.profile_id,
                routing_mode=profile.routing_mode,
                metadata=metadata,
                prompt_messages=messages,
                response_content=content,
                resolved_model=resolved_model,
                provider=provider,
                status=AuditStatus.fallback_success.value if fallback_used else AuditStatus.success.value,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                estimated_cost_usd=cost,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                fallback_from=fallback_from,
                fallback_to=fallback_to,
                litellm_request_id=litellm_request_id,
                trace_id=trace_id,
                span_id=span_id,
                langsmith_run_id=langsmith_run_id,
            )
            await write_audit_record_async(audit_record)

            report_usage_to_langsmith(
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                total_cost=cost,
                resolved_model=resolved_model,
                provider=provider,
            )

            return response

        except Exception as exc:
            # Always write an audit record for error paths so every LLM request is accounted for.
            # Audit failure must never suppress the original exception.
            latency_ms = int((time.monotonic() - start_ms) * 1000)
            status = AuditStatus.timeout.value if isinstance(exc, LLMTimeoutError) else AuditStatus.failure.value
            try:
                failure_record = build_audit_record(
                    call_id=call_id,
                    request_type=RequestType.chat.value,
                    model_alias=alias,
                    profile_id=_audit_profile_id,
                    routing_mode=_audit_routing_mode,
                    metadata=metadata,
                    prompt_messages=messages,
                    status=status,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    span_id=span_id,
                    langsmith_run_id=langsmith_run_id,
                )
                await write_audit_record_async(failure_record)
            except Exception as audit_exc:
                logger.warning("Failed to write failure audit record call_id=%s: %s", call_id, audit_exc)
            raise


async def _structured_impl(
    alias: str,
    messages: list[dict[str, Any]],
    *,
    schema: Type[Any] | None = None,
    profile_id: str | None = None,
    metadata: LLMCallMetadata | None = None,
    timeout_override: float | None = None,
) -> LLMChatResponse:
    """Chat completion with JSON/structured output mode.

    Adds response_format={"type": "json_object"} and optionally validates
    the response against a Pydantic schema.
    """
    if metadata is None:
        metadata = LLMCallMetadata()

    call_id = str(uuid.uuid4())
    trace_id, span_id = get_current_trace_ids()
    langsmith_run_id = get_langsmith_run_id()
    start_ms = time.monotonic()

    _audit_profile_id = profile_id or os.environ.get("LLM_PROFILE_ID", "default")
    _audit_routing_mode = "litellm_proxy"

    with llm_call_span(
        alias,
        feature_name=metadata.feature_name,
        agent_key=metadata.agent_key,
    ):
        try:
            try:
                alias_cfg = get_alias_config(alias, profile_id=profile_id)
                profile = get_profile(profile_id)
            except (AliasNotFoundError, ProfileNotFoundError) as exc:
                raise LLMRouterError(str(exc)) from exc

            _audit_profile_id = profile.profile_id
            _audit_routing_mode = profile.routing_mode

            api_base = _resolve_litellm_api_base(profile, alias_cfg, profile_id)
            api_key = None
            if alias_cfg.api_key_env:
                api_key = os.environ.get(alias_cfg.api_key_env)
            if not api_key:
                api_key = _get_master_key()

            timeout_s = timeout_override if timeout_override is not None else alias_cfg.timeout_seconds

            # Force JSON mode if model supports it
            response_format: dict[str, Any] | None = None
            if alias_cfg.supports_json:
                response_format = {"type": "json_object"}

            litellm_kwargs = _build_litellm_kwargs(
                model=alias_cfg.model,
                messages=messages,
                temperature=0.0,  # deterministic for structured output
                max_tokens=alias_cfg.max_tokens,
                timeout=timeout_s,
                api_base=api_base,
                api_key=api_key,
                response_format=response_format,
            )

            models_to_try = [alias_cfg.model] + (alias_cfg.fallback_models if alias_cfg.allow_fallback else [])
            fallback_used = False
            fallback_from: str | None = None
            fallback_to: str | None = None
            response_obj: Any = None

            for model_name in models_to_try:
                try:
                    kw = dict(litellm_kwargs)
                    kw["model"] = model_name
                    response_obj = await _call_with_retry(kw, retries=alias_cfg.retries, timeout_s=timeout_s)
                    if model_name != alias_cfg.model:
                        fallback_used = True
                        fallback_from = alias_cfg.model
                        fallback_to = model_name
                    break
                except Exception as exc:
                    if not alias_cfg.allow_fallback or model_name == models_to_try[-1]:
                        raise
                    logger.warning("Structured call failed model=%s alias=%s: %s", model_name, alias, exc)
                    continue

            if response_obj is None:
                raise LLMFallbackError(f"All models failed for structured alias={alias}")

            try:
                content = response_obj.choices[0].message.content or ""
            except Exception:
                content = ""

            # Optionally validate against schema
            if schema is not None:
                import json as _json

                try:
                    parsed = _json.loads(content)
                    if hasattr(schema, "model_validate"):
                        schema.model_validate(parsed)
                except Exception as exc:
                    raise LLMInvalidResponseError(
                        f"Structured response does not match schema {schema.__name__}: {exc}"
                    ) from exc

            usage = _extract_usage(response_obj)
            resolved_model, provider = _extract_model_info(response_obj)
            cost = resolve_llm_cost_usd(
                total_cost=_extract_cost(response_obj),
                resolved_model=resolved_model,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
            )
            litellm_request_id = _extract_litellm_request_id(response_obj)
            latency_ms = int((time.monotonic() - start_ms) * 1000)

            response = LLMChatResponse(
                content=content,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                estimated_cost_usd=cost,
                resolved_model=resolved_model,
                provider=provider,
                call_id=call_id,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                fallback_from=fallback_from,
                fallback_to=fallback_to,
                litellm_request_id=litellm_request_id,
            )

            audit_record = build_audit_record(
                call_id=call_id,
                request_type=RequestType.structured.value,
                model_alias=alias,
                profile_id=profile.profile_id,
                routing_mode=profile.routing_mode,
                metadata=metadata,
                prompt_messages=messages,
                response_content=content,
                resolved_model=resolved_model,
                provider=provider,
                status=AuditStatus.fallback_success.value if fallback_used else AuditStatus.success.value,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                estimated_cost_usd=cost,
                latency_ms=latency_ms,
                fallback_used=fallback_used,
                fallback_from=fallback_from,
                fallback_to=fallback_to,
                litellm_request_id=litellm_request_id,
                trace_id=trace_id,
                span_id=span_id,
                langsmith_run_id=langsmith_run_id,
            )
            await write_audit_record_async(audit_record)

            report_usage_to_langsmith(
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                total_tokens=usage.get("total_tokens"),
                total_cost=cost,
                resolved_model=resolved_model,
                provider=provider,
            )

            return response

        except Exception as exc:
            latency_ms = int((time.monotonic() - start_ms) * 1000)
            status = AuditStatus.timeout.value if isinstance(exc, LLMTimeoutError) else AuditStatus.failure.value
            try:
                failure_record = build_audit_record(
                    call_id=call_id,
                    request_type=RequestType.structured.value,
                    model_alias=alias,
                    profile_id=_audit_profile_id,
                    routing_mode=_audit_routing_mode,
                    metadata=metadata,
                    prompt_messages=messages,
                    status=status,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    span_id=span_id,
                    langsmith_run_id=langsmith_run_id,
                )
                await write_audit_record_async(failure_record)
            except Exception as audit_exc:
                logger.warning("Failed to write failure audit record call_id=%s: %s", call_id, audit_exc)
            raise


async def embed(
    alias: str,
    input: list[str],
    *,
    profile_id: str | None = None,
    metadata: LLMCallMetadata | None = None,
) -> LLMEmbedResponse:
    """Generate embeddings through the LiteLLM proxy."""
    if metadata is None:
        metadata = LLMCallMetadata()

    call_id = str(uuid.uuid4())
    trace_id, span_id = get_current_trace_ids()
    langsmith_run_id = get_langsmith_run_id()
    start_ms = time.monotonic()

    _audit_profile_id = profile_id or os.environ.get("LLM_PROFILE_ID", "default")
    _audit_routing_mode = "litellm_proxy"

    try:
        import litellm  # type: ignore[import-untyped]
    except ImportError as exc:
        raise LLMRouterError("litellm not installed") from exc

    try:
        try:
            alias_cfg = get_alias_config(alias, profile_id=profile_id)
            profile = get_profile(profile_id)
        except (AliasNotFoundError, ProfileNotFoundError) as exc:
            raise LLMRouterError(str(exc)) from exc

        _audit_profile_id = profile.profile_id
        _audit_routing_mode = profile.routing_mode

        api_base = _resolve_litellm_api_base(profile, alias_cfg, profile_id)
        api_key = _get_master_key()

        embed_kw: dict[str, Any] = {
            "model": alias_cfg.model,
            "input": input,
            "api_key": api_key,
            "timeout": alias_cfg.timeout_seconds,
        }
        if api_base:
            embed_kw["api_base"] = api_base

        try:
            response_obj = await asyncio.wait_for(
                litellm.aembedding(
                    **embed_kw,
                    timeout=alias_cfg.timeout_seconds,
                ),
                timeout=alias_cfg.timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            raise LLMTimeoutError("Embedding call timed out") from exc

        vectors = [item["embedding"] for item in response_obj.data]
        latency_ms = int((time.monotonic() - start_ms) * 1000)
        usage = _extract_usage(response_obj)

        # Audit the embedding request — store input hash, not raw input
        input_text = "\n".join(input)
        input_hash_msg = [{"role": "user", "content": input_text}] if input_text else None
        audit_record = build_audit_record(
            call_id=call_id,
            request_type=RequestType.embedding.value,
            model_alias=alias,
            profile_id=profile.profile_id,
            routing_mode=profile.routing_mode,
            metadata=metadata,
            prompt_messages=input_hash_msg,
            resolved_model=alias_cfg.model,
            status=AuditStatus.success.value,
            input_tokens=usage.get("input_tokens"),
            latency_ms=latency_ms,
            trace_id=trace_id,
            span_id=span_id,
            langsmith_run_id=langsmith_run_id,
        )
        await write_audit_record_async(audit_record)

        return LLMEmbedResponse(
            vectors=vectors,
            input_tokens=usage.get("input_tokens"),
            resolved_model=alias_cfg.model,
            call_id=call_id,
            latency_ms=latency_ms,
        )

    except Exception as exc:
        latency_ms = int((time.monotonic() - start_ms) * 1000)
        status = AuditStatus.timeout.value if isinstance(exc, LLMTimeoutError) else AuditStatus.failure.value
        try:
            failure_record = build_audit_record(
                call_id=call_id,
                request_type=RequestType.embedding.value,
                model_alias=alias,
                profile_id=_audit_profile_id,
                routing_mode=_audit_routing_mode,
                metadata=metadata,
                status=status,
                error_type=type(exc).__name__,
                error_message=str(exc),
                latency_ms=latency_ms,
                trace_id=trace_id,
                span_id=span_id,
                langsmith_run_id=langsmith_run_id,
            )
            await write_audit_record_async(failure_record)
        except Exception as audit_exc:
            logger.warning("Failed to write embed failure audit record call_id=%s: %s", call_id, audit_exc)
        raise


async def stream(
    alias: str,
    messages: list[dict[str, Any]],
    *,
    profile_id: str | None = None,
    metadata: LLMCallMetadata | None = None,
) -> AsyncGenerator[str, None]:
    """Stream chat completion tokens. Yields text chunks.

    Audit record is written at stream completion (success) or on failure.
    Content is not buffered — only timing and status are recorded.
    """
    if metadata is None:
        metadata = LLMCallMetadata()

    try:
        import litellm  # type: ignore[import-untyped]
    except ImportError as exc:
        raise LLMRouterError("litellm not installed") from exc

    call_id = str(uuid.uuid4())
    trace_id, span_id = get_current_trace_ids()
    langsmith_run_id = get_langsmith_run_id()
    start_ms = time.monotonic()

    _audit_profile_id = profile_id or os.environ.get("LLM_PROFILE_ID", "default")
    _audit_routing_mode = "litellm_proxy"

    try:
        alias_cfg = get_alias_config(alias, profile_id=profile_id)
        profile = get_profile(profile_id)
    except (AliasNotFoundError, ProfileNotFoundError) as exc:
        raise LLMRouterError(str(exc)) from exc

    _audit_profile_id = profile.profile_id
    _audit_routing_mode = profile.routing_mode

    api_base = _resolve_litellm_api_base(profile, alias_cfg, profile_id)
    api_key = _get_master_key()

    stream_kw: dict[str, Any] = {
        "model": alias_cfg.model,
        "messages": messages,
        "temperature": alias_cfg.temperature,
        "max_tokens": alias_cfg.max_tokens,
        "api_key": api_key,
        "stream": True,
        "timeout": alias_cfg.timeout_seconds,
    }
    if api_base:
        stream_kw["api_base"] = api_base

    response = await litellm.acompletion(**stream_kw)

    async def _generate() -> AsyncGenerator[str, None]:
        try:
            async for chunk in response:
                try:
                    delta = chunk.choices[0].delta.content
                    if delta:
                        yield delta
                except Exception:
                    continue
            # Stream completed successfully
            latency_ms = int((time.monotonic() - start_ms) * 1000)
            try:
                audit_record = build_audit_record(
                    call_id=call_id,
                    request_type=RequestType.streaming.value,
                    model_alias=alias,
                    profile_id=_audit_profile_id,
                    routing_mode=_audit_routing_mode,
                    metadata=metadata,
                    prompt_messages=messages,
                    resolved_model=alias_cfg.model,
                    status=AuditStatus.success.value,
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    span_id=span_id,
                    langsmith_run_id=langsmith_run_id,
                )
                await write_audit_record_async(audit_record)
            except Exception as audit_exc:
                logger.warning("Failed to write stream completion audit call_id=%s: %s", call_id, audit_exc)
        except Exception as exc:
            # Stream failed mid-way — write failure audit and re-raise
            latency_ms = int((time.monotonic() - start_ms) * 1000)
            try:
                failure_record = build_audit_record(
                    call_id=call_id,
                    request_type=RequestType.streaming.value,
                    model_alias=alias,
                    profile_id=_audit_profile_id,
                    routing_mode=_audit_routing_mode,
                    metadata=metadata,
                    prompt_messages=messages,
                    status=AuditStatus.failure.value,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    latency_ms=latency_ms,
                    trace_id=trace_id,
                    span_id=span_id,
                    langsmith_run_id=langsmith_run_id,
                )
                await write_audit_record_async(failure_record)
            except Exception as audit_exc:
                logger.warning("Failed to write stream failure audit call_id=%s: %s", call_id, audit_exc)
            raise

    return _generate()


_CHAT_IMPL: Any = None
_STRUCTURED_IMPL: Any = None


def reset_chat_traceable_cache() -> None:
    """Clear the cached traceable wrappers so they are rebuilt on next call.

    Called by ``setup_langsmith()`` to ensure the ``@traceable`` wrappers are
    created after LangSmith environment variables are set, regardless of which
    process first imported this module.
    """
    global _CHAT_IMPL, _STRUCTURED_IMPL
    _CHAT_IMPL = None
    _STRUCTURED_IMPL = None


def _get_chat_impl() -> Any:
    """Return cached chat impl, wrapped as LangSmith ``run_type=llm`` when tracing is on."""
    global _CHAT_IMPL
    if _CHAT_IMPL is not None:
        return _CHAT_IMPL
    try:
        if os.environ.get("LANGSMITH_TRACING", "false").lower() in ("1", "true", "yes"):
            from langsmith import traceable

            _CHAT_IMPL = traceable(run_type="llm", name="llm_router.chat")(_chat_impl)
            return _CHAT_IMPL
    except Exception as exc:
        logger.debug("LangSmith traceable wrapper unavailable: %s", exc)
    _CHAT_IMPL = _chat_impl
    return _CHAT_IMPL


def _get_structured_impl() -> Any:
    """Return cached structured impl, wrapped as LangSmith ``run_type=llm`` when tracing is on."""
    global _STRUCTURED_IMPL
    if _STRUCTURED_IMPL is not None:
        return _STRUCTURED_IMPL
    try:
        if os.environ.get("LANGSMITH_TRACING", "false").lower() in ("1", "true", "yes"):
            from langsmith import traceable

            _STRUCTURED_IMPL = traceable(run_type="llm", name="llm_router.structured")(_structured_impl)
            return _STRUCTURED_IMPL
    except Exception as exc:
        logger.debug("LangSmith traceable wrapper unavailable: %s", exc)
    _STRUCTURED_IMPL = _structured_impl
    return _STRUCTURED_IMPL


async def chat(
    alias: str,
    messages: list[dict[str, Any]],
    **kwargs: Any,
) -> LLMChatResponse:
    """Chat completion — LangSmith ``run_type=llm`` when ``LANGSMITH_TRACING`` is enabled."""
    return await _get_chat_impl()(alias, messages, **kwargs)


async def structured(
    alias: str,
    messages: list[dict[str, Any]],
    **kwargs: Any,
) -> LLMChatResponse:
    """Structured chat completion — LangSmith ``run_type=llm`` when ``LANGSMITH_TRACING`` is enabled."""
    return await _get_structured_impl()(alias, messages, **kwargs)
