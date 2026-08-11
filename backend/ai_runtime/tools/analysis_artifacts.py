"""
Analysis artifact tools for AI runtime agents.

These wrap the existing project_analysis/tools.py functions and
register them under both canonical names and MCP-style aliases so
agent prompts continue to work without modification.

MCP name aliases registered:
  mcp__patools__save_analysis_artifact  -> save_analysis_artifact
  mcp__patools__read_analysis_artifact  -> read_analysis_artifact
  mcp__patools__validate_mermaid_diagram -> validate_mermaid_diagram
  mcp__patools__list_analysis_outputs   -> list_analysis_outputs
  mcp__patools__verify_analysis_artifacts -> verify_analysis_artifacts
  mcp__patools__list_project_workspace  -> list_project_workspace
  mcp__prtools__save_pr_analysis_artifact -> save_pr_analysis_artifact
  mcp__prtools__read_pr_analysis_artifact -> read_pr_analysis_artifact
"""

from __future__ import annotations

import logging
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Project analysis artifact tools
# ---------------------------------------------------------------------------


@agent_tool(
    "save_analysis_artifact",
    description=(
        "Save a file to the project analysis folder. "
        "Only these filenames are allowed: architecture.mmd, threat_model.json, "
        "validated_deduplicated_threat_model.json. "
        "Path is project_workspace/<project_id>/analysis/."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID (integer)."},
            "filename": {
                "type": "string",
                "description": "Filename: architecture.mmd, threat_model.json, or validated_deduplicated_threat_model.json.",
            },
            "content": {"type": "string", "description": "Full file content to write."},
        },
        "required": ["project_id", "filename", "content"],
    },
    aliases=["mcp__patools__save_analysis_artifact"],
)
async def save_analysis_artifact(
    project_id: int,
    filename: str,
    content: str,
    **_: Any,
) -> str:
    """Save content to the project analysis folder."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id, "filename": filename, "content": content}
        result = await pa_tools.save_analysis_artifact(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("save_analysis_artifact failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "read_analysis_artifact",
    description=(
        "Read a file from the project analysis folder. "
        "Allowed files: architecture.mmd, threat_model.json, "
        "validated_deduplicated_threat_model.json."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "filename": {"type": "string", "description": "Filename to read."},
        },
        "required": ["project_id", "filename"],
    },
    aliases=["mcp__patools__read_analysis_artifact"],
)
async def read_analysis_artifact(
    project_id: int,
    filename: str,
    **_: Any,
) -> str:
    """Read a file from the project analysis folder."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id, "filename": filename}
        result = await pa_tools.read_analysis_artifact(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        logger.error("read_analysis_artifact failed: %s", exc)
        return f"ERROR: {exc}"


@agent_tool(
    "validate_mermaid_diagram",
    description=(
        "Validate Mermaid diagram syntax for an architecture diagram file "
        "in the project analysis folder."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "filename": {"type": "string", "description": "Filename (e.g. architecture.mmd)."},
        },
        "required": ["project_id", "filename"],
    },
    aliases=["mcp__patools__validate_mermaid_diagram"],
)
async def validate_mermaid_diagram(
    project_id: int,
    filename: str,
    **_: Any,
) -> str:
    """Validate a Mermaid diagram file."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id, "filename": filename}
        result = await pa_tools.validate_mermaid_diagram(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"


@agent_tool(
    "list_analysis_outputs",
    description=(
        "List files in the project analysis output folder and report missing required "
        "artifacts for the active pipeline stage (or full pipeline when unscoped)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "pipeline_stage": {
                "type": "string",
                "description": (
                    "Optional scope: architecture, threat_modeler, or verification. "
                    "When omitted, uses PROJECT_ANALYSIS_PIPELINE_STAGE if set by the runner."
                ),
            },
        },
        "required": ["project_id"],
    },
    aliases=["mcp__patools__list_analysis_outputs"],
)
async def list_analysis_outputs(
    project_id: int,
    pipeline_stage: str | None = None,
    **_: Any,
) -> str:
    """List all analysis output files for a project."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args: dict[str, Any] = {"project_id": project_id}
        if pipeline_stage:
            args["pipeline_stage"] = pipeline_stage
        result = await pa_tools.list_analysis_outputs(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"


@agent_tool(
    "verify_analysis_artifacts",
    description="Verify that all required analysis artifacts exist and are non-empty.",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
        },
        "required": ["project_id"],
    },
    aliases=["mcp__patools__verify_analysis_artifacts"],
)
async def verify_analysis_artifacts(
    project_id: int,
    **_: Any,
) -> str:
    """Verify analysis artifacts exist and are non-empty."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id}
        result = await pa_tools.verify_analysis_artifacts(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"


@agent_tool(
    "list_project_workspace",
    description="List files and directories in the project workspace.",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "path": {
                "type": "string",
                "description": "Relative path within workspace. Defaults to root.",
            },
        },
        "required": ["project_id"],
    },
    aliases=["mcp__patools__list_project_workspace"],
)
async def list_project_workspace(
    project_id: int,
    path: str | None = None,
    **_: Any,
) -> str:
    """List workspace entries for a project."""
    try:
        from project_analysis import tools as pa_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id, "path": path or "."}
        result = await pa_tools.list_project_workspace(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"


# ---------------------------------------------------------------------------
# PR analysis artifact tools
# ---------------------------------------------------------------------------


@agent_tool(
    "save_pr_analysis_artifact",
    description="Save a file to the PR analysis output folder.",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "pr_number": {"type": "integer", "description": "PR number."},
            "filename": {"type": "string", "description": "Filename to save."},
            "content": {"type": "string", "description": "Full file content."},
        },
        "required": ["project_id", "pr_number", "filename", "content"],
    },
    aliases=["mcp__prtools__save_pr_analysis_artifact"],
)
async def save_pr_analysis_artifact(
    project_id: int,
    pr_number: int,
    filename: str,
    content: str,
    **_: Any,
) -> str:
    """Save content to the PR analysis folder."""
    try:
        from project_analysis import pr_tools  # type: ignore[import-untyped]

        args = {
            "project_id": project_id,
            "pr_number": pr_number,
            "filename": filename,
            "content": content,
        }
        result = await pr_tools.save_pr_analysis_artifact(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"


@agent_tool(
    "read_pr_analysis_artifact",
    description="Read a file from the PR analysis output folder.",
    parameters={
        "type": "object",
        "properties": {
            "project_id": {"type": "integer", "description": "Project ID."},
            "pr_number": {"type": "integer", "description": "PR number."},
            "filename": {"type": "string", "description": "Filename to read."},
        },
        "required": ["project_id", "pr_number", "filename"],
    },
    aliases=["mcp__prtools__read_pr_analysis_artifact"],
)
async def read_pr_analysis_artifact(
    project_id: int,
    pr_number: int,
    filename: str,
    **_: Any,
) -> str:
    """Read a file from the PR analysis folder."""
    try:
        from project_analysis import pr_tools  # type: ignore[import-untyped]

        args = {"project_id": project_id, "pr_number": pr_number, "filename": filename}
        result = await pr_tools.read_pr_analysis_artifact(args)
        texts = [c.get("text", "") for c in result.get("content", [])]
        return "\n".join(texts)
    except Exception as exc:
        return f"ERROR: {exc}"
