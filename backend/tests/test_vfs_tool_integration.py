"""
Tests: VFS tools discoverable and callable through agent_runtime tool registry.

Verifies the full contract:
  - vfs_* tools are registered in tool_contracts.TOOL_REGISTRY
  - Each tool has correct parameter schema (project_id required)
  - Tools can be executed via execute_tool()
  - tools/__init__.py imports vfs module
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

MOCK_PROJECT_ID = 9902
MOCK_REPO = "org/my-service"


def _make_vfs_ctx():
    ctx = MagicMock()
    ctx.list_repos.return_value = [MOCK_REPO]

    async def mock_read_file(repo, path):
        return f"# content of {path}\ndef main(): pass"

    async def mock_glob(repo, pattern):
        return "src/main.py\nsrc/utils.py"

    async def mock_grep(repo, pattern, file_glob=""):
        return "src/main.py:5: def main(): pass"

    async def mock_list_directory(repo, path):
        return "dir  src\nfile  README.md"

    async def mock_read_files_batch(repo, paths):
        return json.dumps({p: f"# {p}" for p in paths})

    ctx.read_file = mock_read_file
    ctx.glob = mock_glob
    ctx.grep = mock_grep
    ctx.list_directory = mock_list_directory
    ctx.read_files_batch = mock_read_files_batch
    return ctx


@pytest.fixture(autouse=True)
def register_mock_vfs():
    """Register mock VFS context for test project ID."""
    from project_analysis.vfs_tools import register_vfs_context

    ctx = _make_vfs_ctx()
    register_vfs_context(MOCK_PROJECT_ID, ctx)
    yield
    try:
        from project_analysis.vfs_tools import unregister_vfs_context

        unregister_vfs_context(MOCK_PROJECT_ID)
    except Exception:
        pass


class TestVfsToolsInRegistry:
    def test_all_vfs_tools_in_registry(self):
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import TOOL_REGISTRY

        expected_tools = [
            "vfs_read_file",
            "vfs_glob",
            "vfs_grep",
            "vfs_list_directory",
            "vfs_read_files_batch",
            "vfs_get_repo_info",
            "vfs_list_repos",
        ]
        for name in expected_tools:
            assert name in TOOL_REGISTRY, f"Tool '{name}' not found in TOOL_REGISTRY"

    def test_vfs_tools_init_imports_vfs_module(self):
        """ai_runtime/tools/__init__.py must import the vfs module."""
        import ai_runtime.tools as tools_pkg

        assert hasattr(tools_pkg, "vfs"), (
            "ai_runtime/tools/__init__.py does not import vfs module. VFS tools will not be registered."
        )

    def test_vfs_tool_schemas_have_project_id(self):
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import get_tool_definitions

        schemas = get_tool_definitions(
            [
                "vfs_read_file",
                "vfs_glob",
                "vfs_grep",
                "vfs_list_directory",
                "vfs_read_files_batch",
            ]
        )
        for schema in schemas:
            name = schema["function"]["name"]
            params = schema["function"]["parameters"]
            assert "project_id" in params.get("properties", {}), (
                f"Tool '{name}' is missing 'project_id' in parameter schema. "
                "Agents need project_id to look up VFS context."
            )
            assert "project_id" in params.get("required", []), (
                f"Tool '{name}': project_id must be required (not optional)"
            )


class TestVfsToolExecution:
    def test_vfs_list_repos_callable(self):
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(execute_tool("vfs_list_repos", {"project_id": MOCK_PROJECT_ID}))
        assert MOCK_REPO in result

    def test_vfs_glob_callable(self):
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(
            execute_tool(
                "vfs_glob",
                {
                    "project_id": MOCK_PROJECT_ID,
                    "repo": MOCK_REPO,
                    "pattern": "**/*.py",
                },
            )
        )
        assert "src/main.py" in result

    def test_vfs_read_file_callable(self):
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(
            execute_tool(
                "vfs_read_file",
                {
                    "project_id": MOCK_PROJECT_ID,
                    "repo": MOCK_REPO,
                    "path": "src/main.py",
                },
            )
        )
        assert "def main" in result or "content" in result

    def test_vfs_read_files_batch_with_json_string_paths(self):
        """Batch reader accepts JSON-encoded string for paths (LLM sometimes does this)."""
        import json as _json

        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(
            execute_tool(
                "vfs_read_files_batch",
                {
                    "project_id": MOCK_PROJECT_ID,
                    "repo": MOCK_REPO,
                    "paths": _json.dumps(["src/main.py", "src/utils.py"]),
                },
            )
        )
        data = _json.loads(result)
        assert isinstance(data, dict)
        assert len(data) == 2

    def test_vfs_tool_missing_context_returns_error(self):
        """Calling VFS tool for unknown project_id returns error, not exception."""
        import ai_runtime.tools  # noqa: F401
        from ai_runtime.tool_contracts import execute_tool

        result = asyncio.run(execute_tool("vfs_list_repos", {"project_id": 99999}))
        assert "error" in result.lower() or "not found" in result.lower()
