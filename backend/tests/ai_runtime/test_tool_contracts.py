"""Unit tests for ai_runtime.tool_contracts — provider-neutral tool registry."""

from __future__ import annotations

import pytest

from ai_runtime.tool_contracts import ToolDefinition, ToolRegistry, agent_tool, registry


def test_tool_registry_register_and_lookup() -> None:
    """ToolRegistry.register() adds a tool and get() retrieves it."""
    registry = ToolRegistry()

    async def my_tool(args: dict) -> dict:
        return {"result": args.get("input", "")}

    definition = ToolDefinition(
        name="my_test_tool",
        description="A test tool",
        parameters={"input": str},
        fn=my_tool,
        aliases=["mcp__test__my_test_tool"],
    )
    registry.register(definition)

    found = registry.get("my_test_tool")
    assert found is not None
    assert found.name == "my_test_tool"


def test_tool_registry_lookup_by_mcp_alias() -> None:
    """ToolRegistry.get() resolves MCP-style aliases."""
    registry = ToolRegistry()

    async def aliased_tool(args: dict) -> dict:
        return {}

    definition = ToolDefinition(
        name="save_artifact",
        description="Save an artifact",
        parameters={},
        fn=aliased_tool,
        aliases=["mcp__patools__save_analysis_artifact"],
    )
    registry.register(definition)

    found = registry.get("mcp__patools__save_analysis_artifact")
    assert found is not None
    assert found.name == "save_artifact"


def test_tool_registry_returns_none_for_unknown_tool() -> None:
    registry = ToolRegistry()
    assert registry.get("nonexistent_tool_xyz") is None


def test_global_registry_has_filesystem_tools() -> None:
    """The global registry (populated by tools/__init__.py) includes filesystem tools."""
    from ai_runtime.tools import __init__ as _  # noqa: F401 — triggers registration

    tool = registry.get("read_file")
    assert tool is not None, "read_file tool must be registered in registry"


def test_global_registry_has_mcp_aliases() -> None:
    """MCP-style aliases like mcp__patools__save_analysis_artifact must resolve."""
    from ai_runtime.tools import __init__ as _  # noqa: F401

    tool = registry.get("mcp__patools__save_analysis_artifact")
    assert tool is not None, "MCP alias mcp__patools__save_analysis_artifact must be registered"


@pytest.mark.asyncio
async def test_tool_function_executes() -> None:
    """Registered tool functions are callable and return expected results."""
    registry = ToolRegistry()

    async def echo_tool(args: dict) -> dict:
        return {"echo": args.get("value")}

    registry.register(ToolDefinition(
        name="echo",
        description="Echo input",
        parameters={"value": str},
        fn=echo_tool,
        aliases=[],
    ))

    tool_def = registry.get("echo")
    assert tool_def is not None
    result = await tool_def.fn({"value": "hello"})
    assert result == {"echo": "hello"}
