"""
LiteLLM + LangGraph runner for Metrics Intelligence.

Replaces the ``claude_agent_sdk`` runner with the provider-neutral
``ai_runtime`` agent runtime. Agent keys, prompts, and tool lists are
unchanged. Model aliases map to ``agent_fast`` (Haiku equivalent).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Literal

from policy_intelligence.json_extract import parse_json_object

from metrics_intelligence.agent_definitions import (
    create_metrics_intelligence_agents,
)

logger = logging.getLogger(__name__)

MetricsAgentKey = Literal[
    "prompt_intent_classifier",
    "session_work_classifier",
    "feature_tag_enricher",
]

_DEFAULT_TIMEOUT = float(os.getenv("METRICS_INTELLIGENCE_TIMEOUT_SECONDS", "30"))


class MetricsIntelligenceRetryableError(RuntimeError):
    """Transient provider error that should be retried."""


async def run_metrics_intelligence_agent_async(
    *,
    agent_key: MetricsAgentKey,
    user_message: str,
    org_id: str | None = None,
    model: str | None = None,
) -> str:
    """Run one ai_runtime agent session for the specified metrics agent."""
    try:
        from observability.ai_observability import AIWorkflowTracker
        from observability.context import set_context
    except ImportError:
        return await _run_metrics_intelligence_impl(
            agent_key=agent_key,
            user_message=user_message,
            org_id=org_id,
            model=model,
        )

    if org_id:
        set_context(org_id=org_id)

    with AIWorkflowTracker(
        f"metrics_intelligence.{agent_key}",
        metadata={"agent_key": agent_key, "org_id": org_id or ""},
    ):
        return await _run_metrics_intelligence_impl(
            agent_key=agent_key,
            user_message=user_message,
            org_id=org_id,
            model=model,
        )


async def _run_metrics_intelligence_impl(
    *,
    agent_key: MetricsAgentKey,
    user_message: str,
    org_id: str | None,
    model: str | None,
) -> str:
    from ai_runtime import agent_runtime
    from ai_runtime.schemas import AgentRequest, LLMCallMetadata

    agents_map = create_metrics_intelligence_agents()
    if agent_key not in agents_map:
        raise KeyError(f"Unknown agent_key: {agent_key!r}")

    spec = agents_map[agent_key]
    model_alias = model or spec.model_alias

    request = AgentRequest(
        agent_key=agent_key,
        system_prompt=spec.prompt,
        user_prompt=user_message,
        model_alias=model_alias,
        tools=list(spec.tools),
        timeout_seconds=_DEFAULT_TIMEOUT,
        metadata=LLMCallMetadata(
            org_id=org_id,
            feature_name="metrics_intelligence",
            agent_key=agent_key,
            pipeline_stage="metrics",
            purpose=spec.description,
        ),
    )
    logger.info(
        "metrics_intelligence_agent_start agent_key=%s model_alias=%s org_id=%s",
        agent_key,
        model_alias,
        org_id,
    )
    try:
        response = await asyncio.wait_for(
            agent_runtime.run(request),
            timeout=_DEFAULT_TIMEOUT + 5,
        )
        result = response.result_text or ""
        logger.info(
            "metrics_intelligence_agent_done agent_key=%s tokens=%s latency_ms=%s",
            agent_key,
            response.total_tokens,
            response.latency_ms,
        )
        return result
    except Exception as exc:
        logger.error("metrics_intelligence_agent_error agent_key=%s: %s", agent_key, exc)
        raise MetricsIntelligenceRetryableError(str(exc)) from exc


def run_metrics_intelligence_agent(
    *,
    agent_key: MetricsAgentKey,
    user_message: str,
    org_id: str | None = None,
    model: str | None = None,
) -> str:
    """Synchronous wrapper around the async agent runner."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(
            run_metrics_intelligence_agent_async(
                agent_key=agent_key,
                user_message=user_message,
                org_id=org_id,
                model=model,
            )
        )

    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(
            run_metrics_intelligence_agent_async(
                agent_key=agent_key,
                user_message=user_message,
                org_id=org_id,
                model=model,
            )
        )
    finally:
        loop.close()


def run_json_agent(
    *,
    agent_key: MetricsAgentKey,
    user_message: str,
    org_id: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Run agent and parse result as JSON, with one retry on parse failure."""
    text = run_metrics_intelligence_agent(
        agent_key=agent_key,
        user_message=user_message,
        org_id=org_id,
        model=model,
    )
    try:
        return parse_json_object(text)
    except (ValueError, json.JSONDecodeError):
        retry_message = (
            "Your previous response was not valid JSON. "
            "Return ONLY one JSON object with no markdown fences or prose.\n\n"
            f"{user_message}"
        )
        retry_text = run_metrics_intelligence_agent(
            agent_key=agent_key,
            user_message=retry_message,
            org_id=org_id,
            model=model,
        )
        return parse_json_object(retry_text)
