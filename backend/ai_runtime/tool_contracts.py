"""
Provider-neutral tool contracts for the AI runtime.

Tools registered here are used by LangGraph nodes and exposed to LLMs
through the standard OpenAI function-calling interface.

Key feature: MCP name aliasing
  Agent prompts reference tools by their old MCP names (e.g.
  `mcp__patools__save_analysis_artifact`). The ToolRegistry stores both the
  canonical name and MCP-style aliases so prompts work without modification.

Usage::

    from ai_runtime.tool_contracts import registry, get_tool_definitions

    tool_defs = get_tool_definitions(["save_analysis_artifact", "read_file"])
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Awaitable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool definition structure
# ---------------------------------------------------------------------------


class ToolDefinition:
    """Describes a single provider-neutral tool."""

    def __init__(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        fn: Callable[..., Awaitable[Any]],
        *,
        aliases: list[str] | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.parameters = parameters
        self.fn = fn
        self.aliases: list[str] = aliases or []

    def to_openai_schema(self, *, use_name: str | None = None) -> dict[str, Any]:
        """Return OpenAI function-calling schema for this tool."""
        return {
            "type": "function",
            "function": {
                "name": use_name or self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Central registry of all available agent tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._alias_map: dict[str, str] = {}  # alias -> canonical name

    def register(self, tool: ToolDefinition) -> ToolDefinition:
        """Register a tool and its aliases."""
        self._tools[tool.name] = tool
        for alias in tool.aliases:
            self._alias_map[alias] = tool.name
        return tool

    def get(self, name: str) -> ToolDefinition | None:
        """Look up tool by name or alias."""
        canonical = self._alias_map.get(name, name)
        return self._tools.get(canonical)

    def resolve_name(self, name: str) -> str:
        """Resolve alias to canonical name."""
        return self._alias_map.get(name, name)

    def get_definitions(self, names: list[str]) -> list[dict[str, Any]]:
        """Get OpenAI-format schemas for the requested tool names.

        Preserves the requested name (alias or canonical) in the schema so
        LLM tool calls use the same name the prompt references.
        """
        schemas: list[dict[str, Any]] = []
        for name in names:
            tool = self.get(name)
            if tool is None:
                logger.warning("Tool '%s' not found in registry; skipping.", name)
                continue
            schemas.append(tool.to_openai_schema(use_name=name))
        return schemas

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        """Execute a tool by name or alias."""
        tool = self.get(name)
        if tool is None:
            return f"ERROR: Tool '{name}' is not registered."
        try:
            result = tool.fn(**arguments)
            if asyncio.iscoroutine(result):
                return await result
            return result
        except Exception as exc:
            logger.error("Tool '%s' raised: %s", name, exc)
            return f"ERROR: Tool '{name}' failed: {exc}"

    @property
    def available_names(self) -> list[str]:
        return list(self._tools.keys()) + list(self._alias_map.keys())


# Global registry instance
registry = ToolRegistry()


# ---------------------------------------------------------------------------
# Decorator for registering tools
# ---------------------------------------------------------------------------


def agent_tool(
    name: str,
    description: str,
    parameters: dict[str, Any],
    *,
    aliases: list[str] | None = None,
) -> Callable[[Callable], Callable]:
    """Decorator that registers an async function as a tool in the global registry."""

    def decorator(fn: Callable) -> Callable:
        tool_def = ToolDefinition(
            name=name,
            description=description,
            parameters=parameters,
            fn=fn,
            aliases=aliases or [],
        )
        registry.register(tool_def)
        return fn

    return decorator


# ---------------------------------------------------------------------------
# Public helper
# ---------------------------------------------------------------------------


def get_tool_definitions(names: list[str]) -> list[dict[str, Any]]:
    """Get OpenAI-format tool schemas for the given tool names/aliases."""
    return registry.get_definitions(names)


async def execute_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Execute a registered tool by name or alias."""
    return await registry.call(name, arguments)
