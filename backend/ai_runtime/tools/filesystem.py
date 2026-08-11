"""
Filesystem tools for AI runtime agents.

Provides sandboxed read_file, glob_files, and grep_code tools that agents
can use to inspect project workspaces.

These are registered with MCP-style aliases so agent prompts that reference
Read, Glob, Grep continue to work without modification.
"""

from __future__ import annotations

import fnmatch
import logging
import os
import re
from pathlib import Path
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)

_MAX_FILE_BYTES = 512 * 1024  # 512 KB per file read
_MAX_GREP_RESULTS = 200
_MAX_GLOB_RESULTS = 500


def _resolve_safe(workspace_root: Path, requested: str) -> Path | None:
    """Resolve path within workspace root; return None if path escapes."""
    candidate = Path(requested)
    if not candidate.is_absolute():
        candidate = workspace_root / candidate
    try:
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(workspace_root.resolve())
        return resolved
    except ValueError:
        return None


@agent_tool(
    "read_file",
    description=(
        "Read the content of a file from the project workspace. "
        "Returns file content as text. Paths must be within the project workspace."
    ),
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to the file, relative to project workspace root.",
            },
            "workspace_root": {
                "type": "string",
                "description": "Absolute path to workspace root (injected by runtime).",
            },
        },
        "required": ["path"],
    },
    aliases=["Read"],
)
async def read_file(
    path: str,
    workspace_root: str | None = None,
    **_: Any,
) -> str:
    """Read a file from the project workspace."""
    root = Path(workspace_root) if workspace_root else Path.cwd()
    resolved = _resolve_safe(root, path)
    if resolved is None:
        return f"ACCESS BLOCKED: Path '{path}' resolves outside workspace root."
    if not resolved.exists():
        return f"NOT FOUND: '{path}' does not exist."
    if resolved.is_dir():
        return f"IS DIRECTORY: '{path}' is a directory, not a file."
    size = resolved.stat().st_size
    if size > _MAX_FILE_BYTES:
        return (
            f"FILE TOO LARGE: '{path}' is {size} bytes (limit {_MAX_FILE_BYTES}). "
            "Use grep_code to search for specific content."
        )
    try:
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"ERROR: Could not read '{path}': {exc}"


@agent_tool(
    "glob_files",
    description=(
        "Find files matching a glob pattern within the project workspace. "
        "Returns a list of matching file paths."
    ),
    parameters={
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern, e.g. '**/*.py', 'src/*.ts'.",
            },
            "workspace_root": {
                "type": "string",
                "description": "Absolute path to workspace root (injected by runtime).",
            },
        },
        "required": ["pattern"],
    },
    aliases=["Glob"],
)
async def glob_files(
    pattern: str,
    workspace_root: str | None = None,
    **_: Any,
) -> str:
    """Find files matching a glob pattern within the workspace."""
    root = Path(workspace_root) if workspace_root else Path.cwd()
    if not root.is_dir():
        return f"ERROR: Workspace root '{root}' is not a directory."
    try:
        matches: list[str] = []
        for hit in root.rglob(pattern.lstrip("/")):
            try:
                rel = hit.relative_to(root).as_posix()
            except ValueError:
                continue
            matches.append(rel)
            if len(matches) >= _MAX_GLOB_RESULTS:
                break
        if not matches:
            return f"No files found matching pattern: {pattern}"
        result = f"Found {len(matches)} file(s) matching '{pattern}':\n"
        result += "\n".join(matches)
        if len(matches) >= _MAX_GLOB_RESULTS:
            result += f"\n(results truncated at {_MAX_GLOB_RESULTS})"
        return result
    except Exception as exc:
        return f"ERROR: glob failed: {exc}"


@agent_tool(
    "grep_code",
    description=(
        "Search for a pattern in files within the project workspace. "
        "Returns matching lines with file path and line number."
    ),
    parameters={
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Regular expression or literal string to search for.",
            },
            "file_glob": {
                "type": "string",
                "description": "Glob pattern to filter files, e.g. '*.py'. Defaults to all files.",
            },
            "case_insensitive": {
                "type": "boolean",
                "description": "Case-insensitive search. Default false.",
            },
            "workspace_root": {
                "type": "string",
                "description": "Absolute path to workspace root (injected by runtime).",
            },
        },
        "required": ["pattern"],
    },
    aliases=["Grep"],
)
async def grep_code(
    pattern: str,
    file_glob: str | None = None,
    case_insensitive: bool = False,
    workspace_root: str | None = None,
    **_: Any,
) -> str:
    """Search for a regex pattern across workspace files."""
    root = Path(workspace_root) if workspace_root else Path.cwd()
    if not root.is_dir():
        return f"ERROR: Workspace root '{root}' is not a directory."

    flags = re.IGNORECASE if case_insensitive else 0
    try:
        compiled = re.compile(pattern, flags)
    except re.error as exc:
        return f"ERROR: Invalid regex pattern '{pattern}': {exc}"

    results: list[str] = []
    glob_pattern = file_glob or "**/*"

    for file_path in root.rglob(glob_pattern.lstrip("/")):
        if not file_path.is_file():
            continue
        # Skip binary-like files
        try:
            size = file_path.stat().st_size
            if size > _MAX_FILE_BYTES:
                continue
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            if compiled.search(line):
                try:
                    rel = file_path.relative_to(root).as_posix()
                except ValueError:
                    continue
                results.append(f"{rel}:{lineno}: {line.rstrip()}")
                if len(results) >= _MAX_GREP_RESULTS:
                    break
        if len(results) >= _MAX_GREP_RESULTS:
            break

    if not results:
        return f"No matches found for pattern: {pattern}"
    output = f"Found {len(results)} match(es) for '{pattern}':\n"
    output += "\n".join(results)
    if len(results) >= _MAX_GREP_RESULTS:
        output += f"\n(results truncated at {_MAX_GREP_RESULTS})"
    return output
