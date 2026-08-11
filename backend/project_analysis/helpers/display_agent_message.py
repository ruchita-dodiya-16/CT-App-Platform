"""
Display helpers for agent runtime messages (provider-agnostic).

Supports AgentResponse, ToolCall, ToolResult from ai_runtime.schemas.
Kept for debugging and dev tooling; not called in production flows.
"""
from __future__ import annotations

from typing import Any


def display_message(msg: Any) -> None:
    """Display an agent runtime message to stdout for debugging."""
    from ai_runtime.schemas import AgentResponse, ToolCall, ToolResult

    if isinstance(msg, AgentResponse):
        print("\n--- Agent Response ---")
        if msg.content:
            print(f"Agent: {msg.content}")
        if msg.tool_calls:
            for tc in msg.tool_calls:
                print(f"Using tool: {tc.name}")
                if tc.arguments:
                    print(f"  Input: {tc.arguments}")
        if msg.usage:
            u = msg.usage
            print(f"  Input Tokens:  {u.get('input_tokens', 'N/A')}")
            print(f"  Output Tokens: {u.get('output_tokens', 'N/A')}")
            total = u.get("input_tokens", 0) + u.get("output_tokens", 0)
            print(f"  Total Tokens:  {total}")

    elif isinstance(msg, ToolCall):
        print(f"\n--- Tool Call: {msg.name} ---")
        if msg.arguments:
            print(f"  Args: {msg.arguments}")

    elif isinstance(msg, ToolResult):
        print(f"\n--- Tool Result: {msg.tool_call_id} ---")
        if msg.result:
            print(f"  Result: {msg.result}")
        elif msg.error:
            print(f"  Error: {msg.error}")

    else:
        print(f"\n--- Unknown Message type={type(msg).__name__} ---")
        print(str(msg))
