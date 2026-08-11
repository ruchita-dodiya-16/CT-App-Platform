# SCA v2.5 - Spec §5 Agent runner (provider-agnostic via ai_runtime)
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Literal

from ai_engine.sca_intelligence.agent_definitions import create_sca_intelligence_agents

logger = logging.getLogger("sca_ai.sdk")

_OVERLOAD_MAX_ATTEMPTS = int(os.getenv("SCA_AI_SDK_OVERLOAD_MAX_ATTEMPTS", "3"))
_OVERLOAD_BASE_DELAY_SECONDS = float(os.getenv("SCA_AI_SDK_OVERLOAD_BASE_DELAY_SECONDS", "2.0"))

SCAAgentKey = Literal["explainer", "remediator", "pr_comment", "semantic_reachability", "copilot"]


class SCAAIRetryableError(RuntimeError):
    """Transient provider error that should be retried."""


def _retry_delay_seconds(attempt: int) -> float:
    return _OVERLOAD_BASE_DELAY_SECONDS * (2 ** max(attempt - 1, 0))


def _truncate_log_text(text: str, max_chars: int = 280) -> str:
    """Avoid logging verbatim model/user content at INFO (PII-secrets posture)."""
    s = text.replace("\n", "\\n")
    if len(s) <= max_chars:
        return s
    return f"{s[:max_chars]}...[truncated]"


async def run_sca_ai_agent_async(
    *,
    agent_key: SCAAgentKey,
    system_prompt: str,
    user_message: str,
    org_id: int,
    model: str | None = None,
    mcp_tools: list[Any] | None = None,
) -> str:
    """Run a SCA intelligence agent using the provider-agnostic ai_runtime."""
    from observability.ai_observability import AIWorkflowTracker
    from observability.context import set_context

    set_context(org_id=str(org_id))
    with AIWorkflowTracker(f"sca_ai.{agent_key}", metadata={"agent_key": agent_key, "org_id": str(org_id)}):
        return await _run_sca_ai_impl(
            agent_key=agent_key,
            system_prompt=system_prompt,
            user_message=user_message,
            model=model,
            mcp_tools=mcp_tools,
            org_id=org_id,
        )


async def _run_sca_ai_impl(
    *,
    agent_key: SCAAgentKey,
    system_prompt: str,
    user_message: str,
    model: str | None,
    mcp_tools: list[Any] | None,
    org_id: int = 0,
) -> str:
    """Internal: run via ai_runtime agent_runtime."""
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata

    agents_map = create_sca_intelligence_agents()
    if agent_key not in agents_map:
        raise KeyError(f"Unknown agent_key: {agent_key!r}")

    agent_spec = agents_map[agent_key]
    workdir = os.getcwd()

    model_alias = agent_spec.model_alias if hasattr(agent_spec, "model_alias") else "agent_fast"

    request = AgentRequest(
        agent_key=agent_key,
        system_prompt=system_prompt or agent_spec.prompt,
        user_prompt=user_message,
        model_alias=model_alias,
        tools=list(agent_spec.tools),
        cwd=workdir,
        metadata=LLMCallMetadata(
            org_id=str(org_id),
            feature_name="sca_intelligence",
            agent_key=agent_key,
            pipeline_stage=agent_key,
            purpose=f"Run SCA intelligence agent: {agent_key}",
        ),
    )

    logger.info(
        "sca_ai_langgraph_start agent_key=%s alias=%s workdir=%s",
        agent_key,
        model_alias,
        workdir,
    )
    logger.info(
        "sca_ai_langgraph_query agent_key=%s user_message_chars=%s",
        agent_key,
        len(user_message or ""),
    )

    last_exc: BaseException | None = None
    for attempt in range(1, _OVERLOAD_MAX_ATTEMPTS + 1):
        try:
            response = await agent_runtime.run(request)
            logger.info(
                "sca_ai_langgraph_done agent_key=%s latency_ms=%s tokens=%s",
                agent_key,
                response.latency_ms,
                response.total_tokens,
            )
            return response.result_text
        except Exception as exc:
            last_exc = exc
            if attempt == _OVERLOAD_MAX_ATTEMPTS:
                break
            delay = _retry_delay_seconds(attempt)
            logger.warning(
                "sca_ai_langgraph_error agent_key=%s attempt=%s/%s retrying_in=%.1fs: %s",
                agent_key,
                attempt,
                _OVERLOAD_MAX_ATTEMPTS,
                delay,
                exc,
            )
            await asyncio.sleep(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("SCA AI agent failed without a result")


def run_sca_ai_agent(
    *,
    agent_key: SCAAgentKey,
    system_prompt: str,
    user_message: str,
    org_id: int,
    model: str | None = None,
    mcp_tools: list[Any] | None = None,
) -> str:
    """Synchronous wrapper for :func:`run_sca_ai_agent_async`."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            run_sca_ai_agent_async(
                agent_key=agent_key,
                system_prompt=system_prompt,
                user_message=user_message,
                org_id=org_id,
                model=model,
                mcp_tools=mcp_tools,
            )
        )

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            run_sca_ai_agent_async(
                agent_key=agent_key,
                system_prompt=system_prompt,
                user_message=user_message,
                org_id=org_id,
                model=model,
                mcp_tools=mcp_tools,
            )
        )
    finally:
        loop.close()
