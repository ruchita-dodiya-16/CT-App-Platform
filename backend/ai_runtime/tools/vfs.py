"""
VFS tools for AI runtime agents — zero-clone repo source access.

Wraps the VFS tool functions from ``project_analysis.vfs_tools`` and registers
them in the global tool registry so LangGraph agents can call them by name.

Registered tool names and their aliases:
  vfs_read_file          — read a single file from a VFS repo
  vfs_glob               — glob files in a VFS repo
  vfs_grep               — grep files in a VFS repo
  vfs_list_directory     — list a directory in a VFS repo
  vfs_read_files_batch   — read multiple files at once
  vfs_get_repo_info      — get repo metadata
  vfs_list_repos         — list all repos in the VFS context

All tools require ``project_id`` (int) which matches the VFS context registered
via ``register_vfs_context(project_id, context)`` at analysis-run start.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from ai_runtime.tool_contracts import agent_tool

logger = logging.getLogger(__name__)


@agent_tool(
    "vfs_read_file",
    description=(
        "Read a single source file from the virtual filesystem (zero-clone repo access). "
        "Use this instead of Read for any file inside a repository. "
        "Read/Glob/Grep are only for workspace-local paths (analysis/, inputs/, runtime_configs/)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID (shown in the task prompt).",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
            "path": {
                "type": "string",
                "description": 'File path relative to repo root, e.g. "src/main.py".',
            },
        },
        "required": ["project_id", "repo", "path"],
    },
)
async def _vfs_read_file(project_id: int, repo: str, path: str, **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_read_file

    return await vfs_read_file(int(project_id), repo, path)


@agent_tool(
    "vfs_glob",
    description=(
        "Find files matching a glob pattern in a VFS repo. "
        "Use this to enumerate source files. Returns newline-separated paths."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
            "pattern": {
                "type": "string",
                "description": 'Glob pattern, e.g. "**/*.py".',
            },
        },
        "required": ["project_id", "repo", "pattern"],
    },
)
async def _vfs_glob(project_id: int, repo: str, pattern: str, **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_glob

    return await vfs_glob(int(project_id), repo, pattern)


@agent_tool(
    "vfs_grep",
    description=(
        "Search for a regex pattern in files within a VFS repo. "
        "Returns matching lines as 'path:line: content' plus a policy footer when results "
        "are truncated. Without file_glob, only runtime/deployment config paths are scanned "
        "(Dockerfile, compose, env, CI YAML, etc.) — never the full repo. "
        "Always pass a narrow file_glob when searching source (e.g. '**/*.py'). "
        "Prefer vfs_glob + vfs_read_file for config file discovery."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
            "pattern": {
                "type": "string",
                "description": "Python regex pattern to search for.",
            },
            "file_glob": {
                "type": "string",
                "description": (
                    'fnmatch glob to filter files, e.g. "**/Dockerfile*" or "**/*.py". '
                    "If omitted, scans only runtime/deployment config paths (bounded)."
                ),
            },
        },
        "required": ["project_id", "repo", "pattern"],
    },
)
async def _vfs_grep(project_id: int, repo: str, pattern: str, file_glob: str = "", **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_grep

    return await vfs_grep(int(project_id), repo, pattern, file_glob=file_glob or "")


@agent_tool(
    "vfs_list_directory",
    description=(
        "List directory contents in a VFS repo. "
        "Returns one entry per line: 'type  name'. "
        "Use this to explore repo structure."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
            "path": {
                "type": "string",
                "description": "Directory path relative to repo root. Empty string for root.",
            },
        },
        "required": ["project_id", "repo"],
    },
)
async def _vfs_list_directory(project_id: int, repo: str, path: str = "", **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_list_directory

    return await vfs_list_directory(int(project_id), repo, path)


@agent_tool(
    "vfs_read_files_batch",
    description=(
        "Read multiple files at once from a VFS repo. "
        "Returns a JSON object mapping path -> content. "
        "Preferred over vfs_read_file when reading several files (lower API overhead)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
            "paths": {
                "oneOf": [
                    {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of file paths relative to repo root.",
                    },
                    {
                        "type": "string",
                        "description": "JSON-encoded array of file paths.",
                    },
                ],
                "description": "File paths to read (list or JSON-encoded list).",
            },
        },
        "required": ["project_id", "repo", "paths"],
    },
)
async def _vfs_read_files_batch(project_id: int, repo: str, paths: Any, **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_read_files_batch

    # Accept JSON-encoded string (LLM sometimes stringifies the array)
    if isinstance(paths, str):
        try:
            paths = json.loads(paths)
        except (json.JSONDecodeError, ValueError):
            # Single path string — wrap in list
            paths = [paths]

    if not isinstance(paths, list):
        paths = list(paths)

    return await vfs_read_files_batch(int(project_id), repo, paths)


@agent_tool(
    "vfs_get_repo_info",
    description=(
        "Get metadata about a VFS repo session: owner, repo name, ref (branch/SHA), provider, and total file count."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
            "repo": {
                "type": "string",
                "description": 'Full repo name, e.g. "owner/repo".',
            },
        },
        "required": ["project_id", "repo"],
    },
)
async def _vfs_get_repo_info(project_id: int, repo: str, **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_get_repo_info

    return await vfs_get_repo_info(int(project_id), repo)


@agent_tool(
    "vfs_list_repos",
    description=(
        "List all repos registered in the VFS context for this analysis project. "
        "Returns newline-separated full repo names (owner/repo). "
        "Call this first to discover which repos are available."
    ),
    parameters={
        "type": "object",
        "properties": {
            "project_id": {
                "type": "integer",
                "description": "The analysis project ID.",
            },
        },
        "required": ["project_id"],
    },
)
async def _vfs_list_repos(project_id: int, **_: Any) -> str:
    from project_analysis.vfs_tools import vfs_list_repos

    return await vfs_list_repos(int(project_id))
