"""
Policy intelligence tools for AI runtime agents.

Wraps existing policy_intelligence/tools.py functions under provider-neutral
tool contracts with MCP-style aliases.

MCP aliases registered:
  mcp__pitools__list_org_workspace     -> list_org_workspace
  mcp__pitools__read_org_workspace_file -> read_org_workspace_file
  mcp__pitools__write_org_rules_file   -> write_org_rules_file
  mcp__pitools__validate_org_rules_file -> validate_org_rules_file
"""

from __future__ import annotations

import logging
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)


@agent_tool(
    "list_org_workspace",
    description="List files and directories in the organization workspace.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "path": {
                "type": "string",
                "description": "Relative path within org workspace.",
            },
        },
        "required": ["org_id"],
    },
    aliases=["mcp__pitools__list_org_workspace"],
)
async def list_org_workspace(
    org_id: int,
    path: str | None = None,
    **_: Any,
) -> str:
    """List org workspace contents."""
    try:
        from ai_engine.policy_intelligence import tools as pi_tools  # type: ignore[import-untyped]

        args = {"org_id": org_id, "path": path or "."}
        result = await pi_tools.list_org_workspace(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("list_org_workspace failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "read_org_workspace_file",
    description="Read a file from the organization workspace.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "path": {"type": "string", "description": "File path within org workspace."},
        },
        "required": ["org_id", "path"],
    },
    aliases=["mcp__pitools__read_org_workspace_file"],
)
async def read_org_workspace_file(
    org_id: int,
    path: str,
    **_: Any,
) -> str:
    """Read a file from the org workspace."""
    try:
        from ai_engine.policy_intelligence import tools as pi_tools  # type: ignore[import-untyped]

        args = {"org_id": org_id, "path": path}
        result = await pi_tools.read_org_workspace_file(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("read_org_workspace_file failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "write_org_rules_file",
    description="Write or update a rules file in the organization workspace.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "filename": {"type": "string", "description": "Rules filename."},
            "content": {"type": "string", "description": "Rules file content."},
        },
        "required": ["org_id", "filename", "content"],
    },
    aliases=["mcp__pitools__write_org_rules_file"],
)
async def write_org_rules_file(
    org_id: int,
    filename: str,
    content: str,
    **_: Any,
) -> str:
    """Write a rules file to the org workspace."""
    try:
        from ai_engine.policy_intelligence import tools as pi_tools  # type: ignore[import-untyped]

        args = {"org_id": org_id, "filename": filename, "content": content}
        result = await pi_tools.write_org_rules_file(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("write_org_rules_file failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "validate_org_rules_file",
    description="Validate a rules file in the organization workspace for correct syntax.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "filename": {"type": "string", "description": "Rules filename to validate."},
        },
        "required": ["org_id", "filename"],
    },
    aliases=["mcp__pitools__validate_org_rules_file"],
)
async def validate_org_rules_file(
    org_id: int,
    filename: str,
    **_: Any,
) -> str:
    """Validate a rules file in the org workspace."""
    try:
        from ai_engine.policy_intelligence import tools as pi_tools  # type: ignore[import-untyped]

        args = {"org_id": org_id, "filename": filename}
        result = await pi_tools.validate_org_rules_file(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("validate_org_rules_file failed: %s", exc)
        return f"ERROR: {exc}"
