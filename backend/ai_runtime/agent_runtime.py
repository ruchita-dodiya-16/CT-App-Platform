"""
Provider-neutral agent runtime interface.

Business logic calls agent_runtime.run() instead of ClaudeSDKClient.
The concrete implementation (LangGraph) is selected based on config.

Usage::

    from ai_runtime.agent_runtime import run, run_parallel

    response = await run(AgentRequest(
        agent_key="meta_orchestrator",
        system_prompt=build_prompt(...),
        user_prompt="Begin analysis...",
        model_alias="agent_reasoner",
        tools=[
            "save_analysis_artifact",
            "mcp__patools__save_analysis_artifact",  # alias works too
        ],
        metadata=LLMCallMetadata(
            feature_name="project_analysis",
            agent_key="meta_orchestrator",
            purpose="Run full project security analysis",
        ),
    ))
"""

from __future__ import annotations

import abc
import logging
import os
from typing import Any

from ai_runtime.schemas import AgentRequest, AgentResponse

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------


class AgentRuntime(abc.ABC):
    """Abstract provider-neutral agent runtime."""

    @abc.abstractmethod
    async def run(self, request: AgentRequest) -> AgentResponse:
        """Execute an agent and return its response."""

    @abc.abstractmethod
    async def run_parallel(
        self,
        requests: list[AgentRequest],
    ) -> list[AgentResponse]:
        """Execute multiple agents in parallel and return all responses."""


# ---------------------------------------------------------------------------
# Runtime factory
# ---------------------------------------------------------------------------


def _get_runtime() -> AgentRuntime:
    """Return the configured agent runtime implementation."""
    orchestrator = os.environ.get("AI_RUNTIME_ORCHESTRATOR", "langgraph").lower()

    if orchestrator == "langgraph":
        from ai_runtime.langgraph_runtime import LangGraphRuntime
        return LangGraphRuntime()
    else:
        # During migration, may still fall back to SDK path.
        # This will be removed in Phase 7.
        logger.warning(
            "AI_RUNTIME_ORCHESTRATOR=%s is not 'langgraph'. "
            "Falling back to LangGraph runtime (SDK path removed).",
            orchestrator,
        )
        from ai_runtime.langgraph_runtime import LangGraphRuntime
        return LangGraphRuntime()


# ---------------------------------------------------------------------------
# Public module-level functions
# ---------------------------------------------------------------------------


async def run(request: AgentRequest) -> AgentResponse:
    """Execute an agent using the configured runtime.

    This is the primary entry point for all agent execution.
    """
    runtime = _get_runtime()
    return await runtime.run(request)


async def run_parallel(requests: list[AgentRequest]) -> list[AgentResponse]:
    """Execute multiple agents in parallel using the configured runtime."""
    runtime = _get_runtime()
    return await runtime.run_parallel(requests)
