"""
Sub-agent launch tool for AI runtime.

Provides the `launch_subagent` tool that replaces the Claude SDK `Task` tool.
This allows an orchestrator agent to invoke named sub-agents (run in parallel
by the LangGraph runtime via asyncio.gather).

The tool is registered with alias "Task" so prompts that reference the SDK
Task tool continue to work without modification.
"""

from __future__ import annotations

import logging
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)


@agent_tool(
    "launch_subagent",
    description=(
        "Launch a named sub-agent to perform a specialized analysis task. "
        "The sub-agent runs with its own system prompt and returns a result string. "
        "Use this to delegate focused sub-tasks (e.g. specialist threat analysis). "
        "When launching multiple sub-agents (e.g. all seven threat specialists), "
        "issue every Task call in the same assistant turn so they run in parallel. "
        "Equivalent to the Task tool in Claude Agent SDK. "
        "For threat modeling, valid agent_name values are: "
        "UntrustedInputFlow, AuthorizationInvariant, IntegrityBoundary, "
        "RuntimeExposure, StateMachine, DangerousCapability, AISurface "
        "(snake_case also accepted: untrusted_input_flow, authorization_invariant, etc.)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "agent_name": {
                "type": "string",
                "description": (
                    "Name of the sub-agent to launch. For threat modeling use one of: "
                    "UntrustedInputFlow, AuthorizationInvariant, IntegrityBoundary, "
                    "RuntimeExposure, StateMachine, DangerousCapability, AISurface."
                ),
            },
            "task_description": {
                "type": "string",
                "description": (
                    "Specific instructions for the sub-agent: what to focus on, "
                    "which files/components to prioritise, and what archetype to apply. "
                    "The sub-agent automatically inherits the parent codebase context "
                    "(manifest, architecture diagram, repo paths) so you do not need "
                    "to repeat the full manifest here — just state the focus."
                ),
            },
            "context": {
                "type": "string",
                "description": "Optional extra context/data to pass to the sub-agent.",
            },
        },
        "required": ["agent_name", "task_description"],
    },
    aliases=["Task"],
)
async def launch_subagent(
    agent_name: str,
    task_description: str,
    context: str | None = None,
    **_: Any,
) -> str:
    """Launch a named sub-agent.

    In the LangGraph runtime, this tool call is intercepted by the graph runner
    which queues the sub-agent for parallel execution via asyncio.gather.
    This function is the fallback implementation when called outside the graph.
    """
    logger.info("launch_subagent: agent=%s task_len=%d", agent_name, len(task_description))
    # The LangGraph runtime intercepts this tool call and handles it via graph nodes.
    # If called directly (e.g. in tests), return a placeholder.
    return (
        f"[SUB-AGENT QUEUED: {agent_name}]\n"
        f"Task: {task_description[:200]}\n"
        f"Context provided: {'yes' if context else 'no'}\n"
        "(Sub-agent result will be merged by orchestrator)"
    )


@agent_tool(
    "run_child_agent",
    description=(
        "Run a child agent synchronously and return its output. "
        "Use for sequential sub-agent invocation when order matters."
    ),
    parameters={
        "type": "object",
        "properties": {
            "agent_name": {
                "type": "string",
                "description": "Name of the child agent.",
            },
            "prompt": {
                "type": "string",
                "description": "Full prompt/instructions for the child agent.",
            },
        },
        "required": ["agent_name", "prompt"],
    },
)
async def run_child_agent(
    agent_name: str,
    prompt: str,
    **_: Any,
) -> str:
    """Run a child agent and return its output."""
    logger.info("run_child_agent: agent=%s", agent_name)
    return f"[CHILD AGENT: {agent_name}]\nPrompt: {prompt[:200]}\n(Child agent result placeholder)"
