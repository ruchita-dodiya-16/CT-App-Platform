"""
SCA Intelligence tools for AI runtime agents.

Wraps existing sca_intelligence/tools.py functions under provider-neutral
tool contracts. These tools are used by SCA analysis agents.
"""

from __future__ import annotations

import logging
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)


@agent_tool(
    "read_sca_workspace_file",
    description="Read a file from the SCA analysis workspace.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "filename": {"type": "string", "description": "File to read."},
        },
        "required": ["org_id", "filename"],
    },
)
async def read_sca_workspace_file(
    org_id: int,
    filename: str,
    **_: Any,
) -> str:
    """Read a file from the SCA workspace."""
    try:
        from ai_engine.sca_intelligence import tools as sca_tools_mod  # type: ignore[import-untyped]

        args = {"org_id": org_id, "filename": filename}
        result = await sca_tools_mod.read_sca_workspace_file(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("read_sca_workspace_file failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "write_sca_result_file",
    description="Write SCA analysis results to the workspace.",
    parameters={
        "type": "object",
        "properties": {
            "org_id": {"type": "integer", "description": "Organization ID."},
            "filename": {"type": "string", "description": "Output filename."},
            "content": {"type": "string", "description": "File content."},
        },
        "required": ["org_id", "filename", "content"],
    },
)
async def write_sca_result_file(
    org_id: int,
    filename: str,
    content: str,
    **_: Any,
) -> str:
    """Write SCA results to workspace."""
    try:
        from ai_engine.sca_intelligence import tools as sca_tools_mod  # type: ignore[import-untyped]

        args = {"org_id": org_id, "filename": filename, "content": content}
        result = await sca_tools_mod.write_sca_result_file(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("write_sca_result_file failed: %s", exc)
        return f"ERROR: {exc}"
