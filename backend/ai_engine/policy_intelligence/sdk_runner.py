"""
Claude Agent SDK runner for Policy + Intelligence.

This runner follows the same Claude SDK session style used by
``backend/project_analysis/meta_orchestrator_agent.py``:
- build one ``ClaudeAgentOptions`` object per run
- stream ``client.receive_response()``
- log SDK messages and usage
- inject MCP tools explicitly for the distiller agent
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any, Literal

from policy_intelligence.agent_definitions import create_policy_intelligence_agents

logger = logging.getLogger(__name__)

# Per-thread accumulator for LLM token usage. The SDK call is synchronous from
# a caller's perspective (run_until_complete on the calling thread), so a
# thread-local lets callers read the usage of the run(s) they just triggered
# without threading an out-param through every layer. Callers reset before a
# logical operation and pop the aggregate afterwards.
_usage_tls = threading.local()


def reset_token_usage() -> None:
    """Clear the per-thread token-usage accumulator before a logical op."""
    _usage_tls.usage = None


def get_token_usage() -> dict[str, Any] | None:
    """Return the accumulated token usage for this thread, or ``None``."""
    return getattr(_usage_tls, "usage", None)


def _record_token_usage(model_name: str | None, usage: dict[str, Any] | None) -> None:
    if not usage:
        return
    prev = getattr(_usage_tls, "usage", None) or {
        "model_id": None,
        "input_tokens": 0,
        "output_tokens": 0,
    }
    _usage_tls.usage = {
        "model_id": model_name or prev.get("model_id"),
        "input_tokens": int(prev.get("input_tokens") or 0) + int(usage.get("input_tokens") or 0),
        "output_tokens": int(prev.get("output_tokens") or 0) + int(usage.get("output_tokens") or 0),
    }


_OVERLOAD_MAX_ATTEMPTS = int(os.getenv("POLICY_INTELLIGENCE_OVERLOAD_MAX_ATTEMPTS", "3"))
_OVERLOAD_BASE_DELAY_SECONDS = float(os.getenv("POLICY_INTELLIGENCE_OVERLOAD_BASE_DELAY_SECONDS", "2.0"))


class PolicyIntelligenceRetryableError(RuntimeError):
    """Transient SDK/provider error that should be retried."""


def _looks_like_retryable_sdk_error(text: str) -> bool:
    s = (text or "").strip().lower()
    return any(
        token in s
        for token in (
            "api error: 529",
            '"type":"overloaded_error"',
            '"type": "overloaded_error"',
            "overloaded_error",
            'message":"overloaded"',
            'message": "overloaded"',
        )
    )


def _retry_delay_seconds(attempt: int) -> float:
    return _OVERLOAD_BASE_DELAY_SECONDS * (2 ** max(attempt - 1, 0))


PolicyAgentKey = Literal[
    "policy_distiller",
    "project_policy",
    "intent_analyzer",
    "guidance_agent",
    "validation_agent",
    "secure_intent_classifier",
    "secure_plan_critic",
    "secure_diff_candidate_generator",
    "secure_graph_verifier",
]


def _model_candidates(agent_key: PolicyAgentKey, primary_model: str) -> list[str]:
    candidates = [primary_model]
    if agent_key == "policy_distiller":
        fallback = os.getenv(
            "POLICY_INTELLIGENCE_OVERLOAD_FALLBACK_MODEL_POLICY_DISTILLER",
            "claude-haiku-4-5",
        ).strip()
        if fallback and fallback not in candidates:
            candidates.append(fallback)
    return candidates


def _extract_text_from_sdk_message(message: Any) -> str:
    if message is None:
        return ""
    if hasattr(message, "result") and isinstance(message.result, str) and message.result.strip():
        return message.result.strip()
    if hasattr(message, "content") and isinstance(message.content, list):
        parts: list[str] = []
        for block in message.content:
            if hasattr(block, "text"):
                parts.append(str(block.text))
            elif hasattr(block, "content"):
                parts.append(str(block.content))
        return "\n".join(parts)
    return str(message)


def _usage_get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _extract_usage_from_message(message: Any) -> dict[str, Any] | None:
    usage = getattr(message, "usage", None)
    if usage is None:
        return None
    return {
        "input_tokens": _usage_get(usage, "input_tokens", 0) or 0,
        "output_tokens": _usage_get(usage, "output_tokens", 0) or 0,
        "cache_creation_input_tokens": _usage_get(usage, "cache_creation_input_tokens", 0) or 0,
        "cache_read_input_tokens": _usage_get(usage, "cache_read_input_tokens", 0) or 0,
        "total_cost_usd": _usage_get(message, "total_cost_usd", None),
    }


def _log_sdk_message(agent_key: PolicyAgentKey, message: Any) -> None:
    if message is None:
        return
    msg_type = type(message).__name__
    text = _extract_text_from_sdk_message(message)
    if text:
        for line in text.splitlines():
            logger.info("[policy_sdk %s %s] %s", agent_key, msg_type, line)
    else:
        logger.info("[policy_sdk %s %s] %s", agent_key, msg_type, str(message)[:500])

    usage = _extract_usage_from_message(message)
    if usage is None:
        return
    logger.info(
        "[policy_sdk %s %s] usage: input_tokens=%s cache_creation_input_tokens=%s "
        "cache_read_input_tokens=%s output_tokens=%s cost_usd=%s",
        agent_key,
        msg_type,
        usage["input_tokens"],
        usage["cache_creation_input_tokens"],
        usage["cache_read_input_tokens"],
        usage["output_tokens"],
        usage["total_cost_usd"],
    )


async def run_policy_intelligence_agent_async(
    *,
    agent_key: PolicyAgentKey,
    user_message: str,
    org_id: str | None = None,
    cwd: str | None = None,
    model: str | None = None,
    workflow_id: str | None = None,
) -> str:
    """
    Run one SDK session with all policy agents registered and the active agent's
    prompt as ``system_prompt`` (Claude Agent SDK: ``ClaudeAgentOptions`` +
    ``ClaudeSDKClient``).
    """
    from observability.ai_observability import AIWorkflowTracker
    from observability.context import set_context

    if org_id:
        set_context(org_id=org_id)

    async def _run() -> str:
        return await _run_policy_intelligence_impl(
            agent_key=agent_key,
            user_message=user_message,
            org_id=org_id,
            cwd=cwd,
            model=model,
        )

    with AIWorkflowTracker(
        f"policy_intelligence.{agent_key}",
        metadata={"agent_key": agent_key, "org_id": org_id or ""},
    ):
        return await _run()


async def _run_policy_intelligence_impl(
    *,
    agent_key: PolicyAgentKey,
    user_message: str,
    org_id: str | None,
    cwd: str | None,
    model: str | None,
) -> str:
    """Internal implementation — called from within the AIWorkflowTracker span."""
    try:
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, create_sdk_mcp_server
    except ImportError as e:
        raise RuntimeError("claude_agent_sdk is not installed") from e

    agents_map = create_policy_intelligence_agents()
    if agent_key not in agents_map:
        raise KeyError(f"Unknown agent_key: {agent_key!r}")

    agent_def = agents_map[agent_key]
    primary_model = (
        model
        or getattr(agent_def, "model", None)
        or os.getenv("POLICY_INTELLIGENCE_SDK_MODEL", "").strip()
        or "claude-haiku-4-5"
    )
    workdir = cwd or os.getcwd()

    async def _run_once(model_name: str) -> str:
        options_kw: dict[str, Any] = {
            "agents": agents_map,
            "model": model_name,
            "cwd": workdir,
            "setting_sources": ["project"],
            "system_prompt": agent_def.prompt,
        }
        if agent_key == "policy_distiller" and org_id:
            try:
                from policy_intelligence.tools import get_policy_intelligence_tools

                pi_tools = get_policy_intelligence_tools()
                if pi_tools:
                    pi_server = create_sdk_mcp_server(
                        name="pitools",
                        version="1.0.0",
                        tools=pi_tools,
                    )
                    options_kw["mcp_servers"] = {"pitools": pi_server}
                    options_kw["allowed_tools"] = [
                        "mcp__pitools__list_org_workspace",
                        "mcp__pitools__read_org_workspace_file",
                        "mcp__pitools__write_org_rules_file",
                        "mcp__pitools__validate_org_rules_file",
                    ]
                    options_kw["disallowed_tools"] = [
                        "Bash",
                        "Write",
                        "Edit",
                        "NotebookEdit",
                        "Read",
                        "Glob",
                        "Grep",
                        "WebFetch",
                        "WebSearch",
                        "Task",
                    ]
            except Exception as exc:
                logger.debug("Policy distiller MCP tools not available: %s", exc)

        options = ClaudeAgentOptions(**options_kw)
        collected: list[str] = []
        final_result_text = ""
        logger.info(
            "policy_intel_sdk_session_start agent_key=%s model=%s workdir=%s",
            agent_key,
            model_name,
            workdir,
        )
        logger.info(
            "policy_intel_sdk_query agent_key=%s prompt_preview=%r",
            agent_key,
            user_message[:2000],
        )
        async with ClaudeSDKClient(options=options) as client:
            await client.query(prompt=user_message)
            async for message in client.receive_response():
                _log_sdk_message(agent_key, message)
                # Only the ResultMessage carries the session-total usage; other
                # message types may report per-turn usage which would double count.
                if type(message).__name__ == "ResultMessage":
                    _record_token_usage(model_name, _extract_usage_from_message(message))
                text = _extract_text_from_sdk_message(message)
                if text:
                    if type(message).__name__ == "ResultMessage":
                        final_result_text = text
                    else:
                        collected.append(text)

        text = final_result_text or "\n".join(collected).strip()
        if _looks_like_retryable_sdk_error(text):
            raise PolicyIntelligenceRetryableError(text)
        return text

    candidates = _model_candidates(agent_key, primary_model)
    last_exc: BaseException | None = None
    for model_index, model_name in enumerate(candidates, start=1):
        for attempt in range(1, _OVERLOAD_MAX_ATTEMPTS + 1):
            try:
                return await _run_once(model_name)
            except PolicyIntelligenceRetryableError as exc:
                last_exc = exc
                is_last_attempt = attempt == _OVERLOAD_MAX_ATTEMPTS
                has_fallback_left = model_index < len(candidates)
                if is_last_attempt and not has_fallback_left:
                    break
                if is_last_attempt and has_fallback_left:
                    logger.warning(
                        "policy_intel_sdk_overloaded agent_key=%s model=%s attempts=%s; switching to fallback model=%s",
                        agent_key,
                        model_name,
                        attempt,
                        candidates[model_index],
                    )
                    break
                delay = _retry_delay_seconds(attempt)
                logger.warning(
                    "policy_intel_sdk_overloaded agent_key=%s model=%s attempt=%s/%s; retrying in %.1fs",
                    agent_key,
                    model_name,
                    attempt,
                    _OVERLOAD_MAX_ATTEMPTS,
                    delay,
                )
                await asyncio.sleep(delay)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Policy intelligence SDK session failed without a result")


def run_policy_intelligence_agent(
    *,
    agent_key: PolicyAgentKey,
    user_message: str,
    org_id: str | None = None,
    cwd: str | None = None,
    model: str | None = None,
) -> str:
    """Synchronous wrapper for :func:`run_policy_intelligence_agent_async`."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            run_policy_intelligence_agent_async(
                agent_key=agent_key,
                user_message=user_message,
                org_id=org_id,
                cwd=cwd,
                model=model,
            )
        )

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            run_policy_intelligence_agent_async(
                agent_key=agent_key,
                user_message=user_message,
                org_id=org_id,
                cwd=cwd,
                model=model,
            )
        )
    finally:
        loop.close()
