"""
Logging helpers for agent runtime messages in policy intelligence flows.

Provider-agnostic replacement for the former Claude Agent SDK message logger.
Emits concise, scan-friendly lines at INFO so intermediate agent activity is
visible in container logs.
"""

from __future__ import annotations

import logging
from typing import Any

_MAX_LINE_LEN = 12_000
_MAX_TEXT_PREVIEW = 4_000


def _truncate(text: Any, limit: int = _MAX_TEXT_PREVIEW) -> str:
    text = str(text)
    return text if len(text) <= limit else text[:limit] + "... [truncated]"


def collect_policy_sdk_message_lines(msg: Any) -> list[str]:
    """Convert one agent runtime message into concise log lines."""
    lines: list[str] = []

    try:
        from ai_runtime.schemas import AgentResponse, ToolCall, ToolResult

        if isinstance(msg, AgentResponse):
            lines.append("--- Agent Response ---")
            if msg.content:
                lines.append(f"Agent: {_truncate(msg.content)}")
            for tc in msg.tool_calls or []:
                lines.append(f"Using tool: {tc.name}")
                if tc.arguments:
                    lines.append(f"  Input: {_truncate(tc.arguments)}")
            if msg.usage:
                u = msg.usage
                lines.append(
                    "Usage: "
                    f"input={u.get('input_tokens', 'N/A')} "
                    f"output={u.get('output_tokens', 'N/A')} "
                    f"cost_usd={u.get('cost_usd', 'N/A')}"
                )
            return lines

        if isinstance(msg, ToolCall):
            lines.append(f"--- Tool Call: {msg.name} ---")
            if msg.arguments:
                lines.append(f"  Input: {_truncate(msg.arguments)}")
            return lines

        if isinstance(msg, ToolResult):
            lines.append(f"--- Tool Result: {msg.tool_call_id} ---")
            if msg.result:
                lines.append(f"Tool Result: {_truncate(msg.result)}")
            elif msg.error:
                lines.append(f"Tool Error: {_truncate(msg.error)}")
            return lines

    except ImportError:
        pass

    # Fallback for plain dict/string messages
    lines.append(f"--- Message type={type(msg).__name__} ---")
    lines.append(_truncate(msg))
    return lines


def display_policy_message(
    msg: Any,
    *,
    logger: logging.Logger | None = None,
    agent_key: str | None = None,
    level: int = logging.INFO,
) -> None:
    """Log one agent runtime message for policy intelligence flows."""
    lines = collect_policy_sdk_message_lines(msg)
    prefix = f"[policy_intel agent={agent_key}] " if agent_key else "[policy_intel] "
    target_logger = logger or logging.getLogger(__name__)
    for line in lines:
        text = prefix + line
        if len(text) > _MAX_LINE_LEN:
            text = text[:_MAX_LINE_LEN] + "... [truncated]"
        target_logger.log(level, "%s", text)
