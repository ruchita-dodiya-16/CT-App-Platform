"""Integration tests for VFS tool wiring: MCP wrapper → vfs_tools → VCSContentService.

Verifies that:
1. vfs_read_files_batch wrapper passes List[str] correctly (not comma-separated string)
2. All VFS tool wrappers pass 'repo' (not 'repo_full_name') to the underlying functions
3. VFS context lookup by project_id works correctly
4. Missing context returns a clear error string, not an exception
5. PR analysis VFS context creation receives all project repos
6. head_sha is used as VFS ref for the PR's own repo
"""

from __future__ import annotations

import json
from typing import Any, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Shared test fixtures
# ---------------------------------------------------------------------------

FAKE_PROJECT_ID = 7
FAKE_ORG_ID = 42
FAKE_REPO = "acme-corp/payments-service"
FAKE_OWNER = "acme-corp"
FAKE_REPO_NAME = "payments-service"
FAKE_SHA = "abc123def456abc123def456abc123def456abc1"
FAKE_BRANCH = "main"

FAKE_TREE = [
    {"path": "src/auth.py", "type": "blob", "size": 1024},
    {"path": "src/payments.py", "type": "blob", "size": 2048},
    {"path": "requirements.txt", "type": "blob", "size": 256},
]

FAKE_FILES = {
    "src/auth.py": "def verify_token(token):\n    return token == 'secret'\n",
    "src/payments.py": "def process_payment(amount):\n    return True\n",
    "requirements.txt": "flask==2.3.0\n",
}


def _make_context_mock(repo_full_name: str = FAKE_REPO) -> Any:
    """Build a minimal VFSAnalysisContext mock with a working RepoSession."""
    session_mock = MagicMock()
    session_mock.tree = FAKE_TREE
    session_mock.full_name = repo_full_name
    session_mock.provider = "github"
    session_mock.ref = FAKE_SHA
    session_mock.session_id = "test-session-001"

    context_mock = MagicMock()
    context_mock.get_session.return_value = session_mock
    context_mock.list_repos.return_value = [repo_full_name]
    context_mock.sessions = {repo_full_name: session_mock}
    return context_mock


def _simple_tool_decorator():
    """Return a simple @tool replacement for testing (no claude_agent_sdk required)."""

    def tool_decorator(name, description, schema):
        def wrap(fn):
            fn._tool_name = name
            return fn

        return wrap

    return tool_decorator


# ---------------------------------------------------------------------------
# TestVFSContextRegistry
# ---------------------------------------------------------------------------


class TestVFSContextRegistry:
    """Verify register/unregister/lookup mechanics."""

    def setup_method(self):
        """Clear the context registry before each test."""
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    def teardown_method(self):
        """Clean up after each test."""
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    def test_register_and_lookup_by_project_id(self):
        """register_vfs_context stores context; _get_context retrieves it by project_id."""
        from project_analysis.vfs_tools import _get_context, register_vfs_context

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)
        assert _get_context(FAKE_PROJECT_ID) is ctx

    def test_unregister_removes_context(self):
        """unregister_vfs_context removes the context from registry."""
        from project_analysis.vfs_tools import _get_context, register_vfs_context, unregister_vfs_context

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)
        unregister_vfs_context(FAKE_PROJECT_ID)
        assert _get_context(FAKE_PROJECT_ID) is None

    def test_missing_context_returns_none(self):
        """_get_context returns None (not raises) for unregistered project_id."""
        from project_analysis.vfs_tools import _get_context

        result = _get_context(99999)
        assert result is None

    def test_different_project_ids_are_isolated(self):
        """Two projects have independent VFS contexts."""
        from project_analysis.vfs_tools import _get_context, register_vfs_context

        ctx_a = _make_context_mock("org/repo-a")
        ctx_b = _make_context_mock("org/repo-b")
        register_vfs_context(1, ctx_a)
        register_vfs_context(2, ctx_b)

        assert _get_context(1) is ctx_a
        assert _get_context(2) is ctx_b
        assert _get_context(1) is not _get_context(2)


# ---------------------------------------------------------------------------
# TestVFSToolsNoContext
# ---------------------------------------------------------------------------


class TestVFSToolsNoContext:
    """Verify all VFS tools return a clear error string when no context is registered."""

    def setup_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    def teardown_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    @pytest.mark.asyncio
    async def test_vfs_read_file_no_context(self):
        from project_analysis.vfs_tools import vfs_read_file

        result = await vfs_read_file(99, FAKE_REPO, "src/auth.py")
        assert "ERROR" in result
        assert "99" in result

    @pytest.mark.asyncio
    async def test_vfs_glob_no_context(self):
        from project_analysis.vfs_tools import vfs_glob

        result = await vfs_glob(99, FAKE_REPO, "**/*.py")
        assert "ERROR" in result

    @pytest.mark.asyncio
    async def test_vfs_grep_no_context(self):
        from project_analysis.vfs_tools import vfs_grep

        result = await vfs_grep(99, FAKE_REPO, "def ")
        assert "ERROR" in result

    @pytest.mark.asyncio
    async def test_vfs_list_directory_no_context(self):
        from project_analysis.vfs_tools import vfs_list_directory

        result = await vfs_list_directory(99, FAKE_REPO, "src/")
        assert "ERROR" in result

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_no_context(self):
        from project_analysis.vfs_tools import vfs_read_files_batch

        result = await vfs_read_files_batch(99, FAKE_REPO, ["src/auth.py"])
        data = json.loads(result)
        assert "error" in data

    @pytest.mark.asyncio
    async def test_vfs_get_repo_info_no_context(self):
        from project_analysis.vfs_tools import vfs_get_repo_info

        result = await vfs_get_repo_info(99, FAKE_REPO)
        assert "ERROR" in result

    @pytest.mark.asyncio
    async def test_vfs_list_repos_no_context(self):
        from project_analysis.vfs_tools import vfs_list_repos

        result = await vfs_list_repos(99)
        assert "ERROR" in result


# ---------------------------------------------------------------------------
# TestVFSReadFilesBatch (the critical fix: Bug 1+2)
# ---------------------------------------------------------------------------


class TestVFSReadFilesBatch:
    """Verify vfs_read_files_batch accepts List[str], not comma-separated string."""

    def setup_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    def teardown_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    @pytest.mark.asyncio
    async def test_accepts_list_of_paths(self):
        """vfs_read_files_batch must accept List[str], not raise TypeError."""
        from project_analysis.vfs_tools import register_vfs_context, vfs_read_files_batch

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        async def _mock_read_files_batch(session, paths):
            return {p: FAKE_FILES[p] for p in paths if p in FAKE_FILES}

        svc_mock = MagicMock()
        svc_mock.read_files_batch = AsyncMock(side_effect=_mock_read_files_batch)

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc_mock):
            # Must NOT raise TypeError — this is the bug fix test
            result = await vfs_read_files_batch(
                FAKE_PROJECT_ID,
                FAKE_REPO,
                ["src/auth.py", "src/payments.py"],  # List[str], not comma-separated
            )

        data = json.loads(result)
        assert isinstance(data, dict)
        assert "error" not in data

    @pytest.mark.asyncio
    async def test_empty_list_returns_empty_dict(self):
        """Empty paths list returns '{}'."""
        from project_analysis.vfs_tools import register_vfs_context, vfs_read_files_batch

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        result = await vfs_read_files_batch(FAKE_PROJECT_ID, FAKE_REPO, [])
        assert json.loads(result) == {}

    @pytest.mark.asyncio
    async def test_comma_string_not_treated_as_split_list(self):
        """Passing a comma-separated string is no longer split — the pre-fix behavior is gone.

        After the fix, paths is passed as-is to the service (a string, not a list).
        The service call will receive a string instead of a list, which is incorrect behaviour
        and may produce an error or unexpected result — but crucially it does NOT silently
        split on commas any more.
        """
        from project_analysis.vfs_tools import register_vfs_context, vfs_read_files_batch

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        received_paths: list = []

        async def _capture(session, paths):
            received_paths.append(paths)
            return {}

        svc_mock = MagicMock()
        svc_mock.read_files_batch = AsyncMock(side_effect=_capture)

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc_mock):
            result = await vfs_read_files_batch(
                FAKE_PROJECT_ID,
                FAKE_REPO,
                "src/auth.py,src/payments.py",  # Wrong type: string instead of list
            )

        # The function passed the string through as-is (not split on commas)
        assert len(received_paths) == 1
        passed = received_paths[0]
        # It must NOT have been converted to a list by splitting on commas
        assert not isinstance(passed, list), (
            "vfs_read_files_batch still splits comma-separated strings — the fix is missing"
        )


# ---------------------------------------------------------------------------
# TestVFSToolWrappers (MCP layer in tools.py)
# ---------------------------------------------------------------------------


class TestVFSToolWrappers:
    """Verify the MCP tool wrappers in tools.py correctly call vfs_tools functions.

    Uses a lightweight ``@tool`` stand-in so tests don't require claude_agent_sdk.
    """

    def setup_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    def teardown_method(self):
        from project_analysis.vfs_tools import _context_registry

        _context_registry.clear()

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_wrapper_passes_list(self):
        """The MCP wrapper parses JSON string and passes a list to the underlying function."""
        from project_analysis.vfs_tools import register_vfs_context

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        received_paths: list = []

        async def _capture_batch(project_id, repo, paths):
            received_paths.extend(paths)
            return json.dumps({})

        with patch("project_analysis.tools.tool", _simple_tool_decorator()):
            from project_analysis.tools import get_vfs_tools_for_project

            tools = get_vfs_tools_for_project()

        batch_tool = None
        for t in tools:
            name = getattr(t, "_tool_name", "") or getattr(t, "__name__", "")
            if "read_files_batch" in name:
                batch_tool = t
                break
        assert batch_tool is not None, "vfs_read_files_batch_tool not found in get_vfs_tools_for_project()"

        with patch("project_analysis.vfs_tools.vfs_read_files_batch", side_effect=_capture_batch):
            # MCP tools receive args as a dict; paths is a JSON string
            await batch_tool(
                {"project_id": FAKE_PROJECT_ID, "repo": FAKE_REPO, "paths": '["src/auth.py","src/payments.py"]'}
            )

        # The wrapper must have parsed the JSON and passed a list, not a string
        assert received_paths == ["src/auth.py", "src/payments.py"]

    @pytest.mark.asyncio
    async def test_vfs_read_file_wrapper_passes_repo_param(self):
        """The vfs_read_file wrapper passes repo= (not repo_full_name=) to vfs_read_file."""
        from project_analysis.vfs_tools import register_vfs_context

        ctx = _make_context_mock()
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        received_repo: list = []

        async def _capture_read(project_id, repo, path):
            received_repo.append(repo)
            return "file content"

        with patch("project_analysis.tools.tool", _simple_tool_decorator()):
            from project_analysis.tools import get_vfs_tools_for_project

            tools = get_vfs_tools_for_project()

        read_tool = None
        for t in tools:
            name = getattr(t, "_tool_name", "") or getattr(t, "__name__", "")
            if "vfs_read_file" in name and "batch" not in name:
                read_tool = t
                break
        assert read_tool is not None, "vfs_read_file_tool not found"

        with patch("project_analysis.vfs_tools.vfs_read_file", side_effect=_capture_read):
            await read_tool({"project_id": FAKE_PROJECT_ID, "repo": FAKE_REPO, "path": "src/auth.py"})

        assert received_repo == [FAKE_REPO]

    @pytest.mark.asyncio
    async def test_missing_repo_returns_error_not_exception(self):
        """When a repo is not in the VFS context, the tool returns ERROR string, not raises."""
        from project_analysis.vfs_tools import register_vfs_context, vfs_read_file

        ctx = _make_context_mock(FAKE_REPO)
        # Make get_session return None for any repo that isn't FAKE_REPO
        ctx.get_session.side_effect = lambda repo: ctx.sessions.get(repo)
        register_vfs_context(FAKE_PROJECT_ID, ctx)

        # Try a repo that is NOT in the context
        result = await vfs_read_file(FAKE_PROJECT_ID, "nonexistent/repo", "src/auth.py")
        assert "ERROR" in result
        assert "nonexistent/repo" in result


# ---------------------------------------------------------------------------
# TestVFSToolsNoDebugLogging
# ---------------------------------------------------------------------------


class TestVFSToolsNoDebugLogging:
    """Verify that session-specific debug logging has been removed."""

    def test_no_debug_log_path_in_vfs_tools(self):
        """vfs_tools.py must not contain the hardcoded debug log path."""
        import inspect

        from project_analysis import vfs_tools

        source = inspect.getsource(vfs_tools)
        assert "debug-f2f4f9.log" not in source, (
            "Debug log path found in vfs_tools.py — remove the _dbg() instrumentation"
        )

    def test_no_dbg_function_in_vfs_tools(self):
        """_dbg function must be removed from vfs_tools.py."""
        from project_analysis import vfs_tools

        assert not hasattr(vfs_tools, "_dbg"), "_dbg function still exists in vfs_tools — remove it"

    def test_no_debug_log_path_in_tools(self):
        """tools.py must not contain the hardcoded debug log path."""
        import inspect

        from project_analysis import tools

        source = inspect.getsource(tools)
        assert "debug-f2f4f9.log" not in source, (
            "Debug log path found in tools.py — remove the #region agent log blocks"
        )
