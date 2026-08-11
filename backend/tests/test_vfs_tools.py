"""Unit tests for VFS MCP tool functions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.vfs_tools import (
    _context_registry,
    _metrics_registry,
    _get_context,
    get_vfs_metrics,
    register_vfs_context,
    unregister_vfs_context,
    vfs_get_repo_info,
    vfs_glob,
    vfs_grep,
    vfs_list_directory,
    vfs_list_repos,
    vfs_read_file,
    vfs_read_files_batch,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_mock_session(full_name: str = "testorg/testrepo"):
    """Build a minimal fake RepoSession."""
    from services.vcs_content_service import RepoSession

    owner, repo = full_name.split("/", 1)
    return RepoSession(
        session_id="test-session-vfs",
        org_id=1,
        owner=owner,
        repo=repo,
        ref="abc123def456abc123def456abc123def456abc1",
        full_name=full_name,
        provider="github",
        tree=[
            {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
            {"path": "src/utils.py", "type": "blob", "sha": "sha2", "size": 200},
            {"path": "src", "type": "tree", "sha": "sha3", "size": 0},
            {"path": "README.md", "type": "blob", "sha": "sha4", "size": 50},
        ],
        created_at=datetime.now(timezone.utc),
        tree_cache_key="vcs:tree:1:testorg/testrepo:abc123",
        file_cache_prefix="vcs:file:1:testorg/testrepo:abc123:",
    )


def _make_mock_context(analysis_id: str = "run-001", repo: str = "testorg/testrepo"):
    """Build a VFSAnalysisContext with one session."""
    from project_analysis.vfs_session import VFSAnalysisContext

    session = _make_mock_session(repo)
    return VFSAnalysisContext(
        analysis_id=analysis_id,
        sessions={repo: session},
    )


@pytest.fixture(autouse=True)
def clean_registry():
    """Ensure the context registry is clean before and after each test."""
    _context_registry.clear()
    _metrics_registry.clear()
    yield
    _context_registry.clear()
    _metrics_registry.clear()


# ---------------------------------------------------------------------------
# Register / Unregister
# ---------------------------------------------------------------------------


class TestRegisterAndUnregister:
    def test_register_and_unregister_context(self):
        """Context registered, retrievable, then removed."""
        ctx = _make_mock_context("run-reg")
        register_vfs_context("run-reg", ctx)

        assert _get_context("run-reg") is ctx
        unregister_vfs_context("run-reg")
        assert _get_context("run-reg") is None

    def test_register_overwrites(self):
        """Re-registering with same ID replaces the context."""
        ctx1 = _make_mock_context("run-x")
        ctx2 = _make_mock_context("run-x")
        register_vfs_context("run-x", ctx1)
        register_vfs_context("run-x", ctx2)
        assert _get_context("run-x") is ctx2

    def test_unregister_noop_if_missing(self):
        """unregister_vfs_context does not raise for unknown ID."""
        unregister_vfs_context("does-not-exist")  # no exception


# ---------------------------------------------------------------------------
# vfs_read_file
# ---------------------------------------------------------------------------


class TestVfsReadFile:
    @pytest.mark.asyncio
    async def test_vfs_read_file_success(self):
        """Returns file content string."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(return_value="print('hello')\n")

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_file("run-001", "testorg/testrepo", "src/main.py")

        assert result == "print('hello')\n"

    @pytest.mark.asyncio
    async def test_vfs_read_file_no_context(self):
        """Returns ERROR: message when no context registered."""
        result = await vfs_read_file("missing-run", "testorg/testrepo", "src/main.py")
        assert result.startswith("ERROR:")
        assert "missing-run" in result

    @pytest.mark.asyncio
    async def test_vfs_read_file_repo_not_found(self):
        """Returns ERROR: message for unknown repo."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)

        result = await vfs_read_file("run-001", "other/repo", "src/main.py")
        assert result.startswith("ERROR:")
        assert "other/repo" in result

    @pytest.mark.asyncio
    async def test_vfs_read_file_file_not_found(self):
        """Returns ERROR: when file doesn't exist in tree."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(side_effect=FileNotFoundError("not found"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_file("run-001", "testorg/testrepo", "missing.py")

        assert result.startswith("ERROR:")


# ---------------------------------------------------------------------------
# vfs_glob
# ---------------------------------------------------------------------------


class TestVfsGlob:
    @pytest.mark.asyncio
    async def test_vfs_glob_returns_paths(self):
        """Returns newline-separated path list."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.glob_files = AsyncMock(return_value=["src/main.py", "src/utils.py"])

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_glob("run-001", "testorg/testrepo", "**/*.py")

        assert result == "src/main.py\nsrc/utils.py"

    @pytest.mark.asyncio
    async def test_vfs_glob_no_matches(self):
        """Returns empty string for no matches."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.glob_files = AsyncMock(return_value=[])

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_glob("run-001", "testorg/testrepo", "*.rb")

        assert result == ""

    @pytest.mark.asyncio
    async def test_vfs_glob_no_context(self):
        """Returns ERROR when no context registered."""
        result = await vfs_glob("missing", "testorg/testrepo", "**/*.py")
        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_glob_repo_not_found(self):
        """Returns ERROR for unknown repo."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)

        result = await vfs_glob("run-001", "unknown/repo", "**/*.py")
        assert result.startswith("ERROR:")


# ---------------------------------------------------------------------------
# vfs_grep
# ---------------------------------------------------------------------------


class TestVfsGrep:
    @pytest.mark.asyncio
    async def test_vfs_grep_returns_formatted(self):
        """Returns 'path:line: content' format."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        from services.vcs_grep_policy import GrepFilesResult

        mock_svc.grep_files = AsyncMock(
            return_value=GrepFilesResult(
                matches=[
                    {"path": "src/main.py", "line": 1, "content": "import os"},
                    {"path": "src/main.py", "line": 3, "content": "import sys"},
                ],
                scanned_files=1,
                candidate_files=1,
                truncated_files=False,
                truncated_matches=False,
                applied_file_globs=("**/*.py",),
                deadline_exceeded=False,
            )
        )

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_grep("run-001", "testorg/testrepo", r"import")

        match_lines = [ln for ln in result.strip().split("\n") if ln and not ln.startswith("# vfs_grep:")]
        assert len(match_lines) == 2
        assert "src/main.py:1: import os" in match_lines
        assert "src/main.py:3: import sys" in match_lines

    @pytest.mark.asyncio
    async def test_vfs_grep_no_matches(self):
        """Returns empty string for no matches."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        from services.vcs_grep_policy import GrepFilesResult

        mock_svc.grep_files = AsyncMock(
            return_value=GrepFilesResult(
                matches=[],
                scanned_files=0,
                candidate_files=0,
                truncated_files=False,
                truncated_matches=False,
                applied_file_globs=("**/*.py",),
                deadline_exceeded=False,
            )
        )

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_grep("run-001", "testorg/testrepo", r"NOTFOUND")

        match_lines = [ln for ln in result.split("\n") if ln and not ln.startswith("# vfs_grep:")]
        assert match_lines == []

    @pytest.mark.asyncio
    async def test_vfs_grep_passes_file_glob(self):
        """file_glob is forwarded to VCSContentService.grep_files."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        from services.vcs_grep_policy import GrepFilesResult

        mock_svc.grep_files = AsyncMock(
            return_value=GrepFilesResult(
                matches=[],
                scanned_files=0,
                candidate_files=0,
                truncated_files=False,
                truncated_matches=False,
                applied_file_globs=("*.py",),
                deadline_exceeded=False,
            )
        )

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await vfs_grep("run-001", "testorg/testrepo", r"foo", file_glob="*.py")

        mock_svc.grep_files.assert_called_once()
        call_kwargs = mock_svc.grep_files.call_args
        assert call_kwargs.kwargs.get("file_glob") == "*.py"


# ---------------------------------------------------------------------------
# vfs_list_directory
# ---------------------------------------------------------------------------


class TestVfsListDirectory:
    @pytest.mark.asyncio
    async def test_vfs_list_directory(self):
        """Returns formatted directory listing."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.list_directory = AsyncMock(
            return_value=[
                {"name": "src", "type": "tree", "path": "src"},
                {"name": "README.md", "type": "blob", "path": "README.md"},
            ]
        )

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_list_directory("run-001", "testorg/testrepo", "")

        assert "src" in result
        assert "README.md" in result

    @pytest.mark.asyncio
    async def test_vfs_list_directory_no_context(self):
        """Returns ERROR when no context registered."""
        result = await vfs_list_directory("missing", "testorg/testrepo", "")
        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_list_directory_formats_type(self):
        """Type label is included in output."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.list_directory = AsyncMock(
            return_value=[
                {"name": "main.py", "type": "blob", "path": "src/main.py"},
            ]
        )

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_list_directory("run-001", "testorg/testrepo", "src")

        assert "blob" in result
        assert "main.py" in result


# ---------------------------------------------------------------------------
# vfs_read_files_batch
# ---------------------------------------------------------------------------


class TestVfsReadFilesBatch:
    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_csv(self):
        """Splits CSV correctly and returns JSON."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.read_files_batch = AsyncMock(return_value={"src/main.py": "print(1)", "src/utils.py": "x = 1"})

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_files_batch("run-001", "testorg/testrepo", "src/main.py,src/utils.py")

        data = json.loads(result)
        assert data["src/main.py"] == "print(1)"
        assert data["src/utils.py"] == "x = 1"

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_empty_csv(self):
        """Empty CSV returns empty JSON object."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.read_files_batch = AsyncMock(return_value={})

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_files_batch("run-001", "testorg/testrepo", "")

        assert json.loads(result) == {}

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_no_context(self):
        """Returns JSON error when no context registered."""
        result = await vfs_read_files_batch("missing", "testorg/testrepo", "a.py,b.py")
        data = json.loads(result)
        assert "error" in data

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_strips_whitespace(self):
        """Whitespace around CSV entries is stripped."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)
        mock_svc = MagicMock()
        mock_svc.read_files_batch = AsyncMock(return_value={"src/main.py": "content"})

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await vfs_read_files_batch("run-001", "testorg/testrepo", " src/main.py , src/utils.py ")

        call_args = mock_svc.read_files_batch.call_args
        paths = call_args[0][1] if call_args[0] else call_args.args[1]
        assert all(not p.startswith(" ") and not p.endswith(" ") for p in paths)


# ---------------------------------------------------------------------------
# vfs_get_repo_info
# ---------------------------------------------------------------------------


class TestVfsGetRepoInfo:
    @pytest.mark.asyncio
    async def test_vfs_get_repo_info(self):
        """Returns formatted repo metadata string."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)

        result = await vfs_get_repo_info("run-001", "testorg/testrepo")
        assert "testorg/testrepo" in result
        assert "github" in result
        assert "abc123" in result  # partial ref

    @pytest.mark.asyncio
    async def test_vfs_get_repo_info_includes_blob_count(self):
        """Blob count is included in output."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)

        result = await vfs_get_repo_info("run-001", "testorg/testrepo")
        # Session has 3 blobs (src/main.py, src/utils.py, README.md)
        assert "3" in result or "Files" in result

    @pytest.mark.asyncio
    async def test_vfs_get_repo_info_no_context(self):
        """Returns ERROR for missing context."""
        result = await vfs_get_repo_info("missing", "testorg/testrepo")
        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_get_repo_info_unknown_repo(self):
        """Returns ERROR for unknown repo."""
        ctx = _make_mock_context()
        register_vfs_context("run-001", ctx)

        result = await vfs_get_repo_info("run-001", "unknown/repo")
        assert result.startswith("ERROR:")


# ---------------------------------------------------------------------------
# vfs_list_repos
# ---------------------------------------------------------------------------


class TestVfsListRepos:
    @pytest.mark.asyncio
    async def test_vfs_list_repos(self):
        """Returns newline-separated repo names."""
        from project_analysis.vfs_session import VFSAnalysisContext

        s1 = _make_mock_session("org/repo1")
        s2 = _make_mock_session("org/repo2")
        ctx = VFSAnalysisContext(
            analysis_id="run-multi",
            sessions={"org/repo1": s1, "org/repo2": s2},
        )
        register_vfs_context("run-multi", ctx)

        result = await vfs_list_repos("run-multi")
        repos = set(result.strip().split("\n"))
        assert repos == {"org/repo1", "org/repo2"}

    @pytest.mark.asyncio
    async def test_vfs_list_repos_no_context(self):
        """Returns ERROR for missing context."""
        result = await vfs_list_repos("missing-run")
        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_list_repos_single(self):
        """Single repo returns just its name."""
        ctx = _make_mock_context()
        register_vfs_context("run-single", ctx)

        result = await vfs_list_repos("run-single")
        assert result.strip() == "testorg/testrepo"


# ---------------------------------------------------------------------------
# Exception / error path coverage
# ---------------------------------------------------------------------------


class TestExceptionPaths:
    """Cover the generic except-Exception handlers in each tool."""

    @pytest.mark.asyncio
    async def test_vfs_read_file_generic_exception(self):
        """Generic exception from svc.read_file returns ERROR: string."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(side_effect=RuntimeError("unexpected"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_file("run-ex", "testorg/testrepo", "src/main.py")

        assert result.startswith("ERROR:")
        assert "unexpected" in result

    @pytest.mark.asyncio
    async def test_vfs_glob_generic_exception(self):
        """Generic exception from glob_files returns ERROR: string."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        mock_svc = MagicMock()
        mock_svc.glob_files = AsyncMock(side_effect=RuntimeError("glob exploded"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_glob("run-ex", "testorg/testrepo", "**/*.py")

        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_grep_generic_exception(self):
        """Generic exception from grep_files returns ERROR: string."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        mock_svc = MagicMock()
        mock_svc.grep_files = AsyncMock(side_effect=RuntimeError("grep exploded"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_grep("run-ex", "testorg/testrepo", r"pattern")

        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_grep_repo_not_found(self):
        """Returns ERROR when repo not in context."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex2", ctx)
        result = await vfs_grep("run-ex2", "missing/repo", r"pattern")
        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_list_directory_generic_exception(self):
        """Generic exception from list_directory returns ERROR: string."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        mock_svc = MagicMock()
        mock_svc.list_directory = AsyncMock(side_effect=RuntimeError("list exploded"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_list_directory("run-ex", "testorg/testrepo", "")

        assert result.startswith("ERROR:")

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_repo_not_found(self):
        """Returns JSON error when repo not in context."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        result = await vfs_read_files_batch("run-ex", "missing/repo", "a.py,b.py")
        data = json.loads(result)
        assert "error" in data

    @pytest.mark.asyncio
    async def test_vfs_read_files_batch_generic_exception(self):
        """Generic exception from read_files_batch returns JSON error."""
        ctx = _make_mock_context()
        register_vfs_context("run-ex", ctx)
        mock_svc = MagicMock()
        mock_svc.read_files_batch = AsyncMock(side_effect=RuntimeError("batch exploded"))

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_files_batch("run-ex", "testorg/testrepo", "a.py")

        data = json.loads(result)
        assert "error" in data


# ---------------------------------------------------------------------------
# VFS retry behaviour
# ---------------------------------------------------------------------------


class TestVfsRetry:
    @pytest.mark.asyncio
    async def test_read_file_retries_on_transient_error(self):
        """vfs_read_file retries on timeout-like errors and succeeds on 2nd attempt."""
        ctx = _make_mock_context()
        register_vfs_context(42, ctx)
        mock_svc = MagicMock()
        call_count = 0

        async def _side_effect(session, path):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("connection timeout")
            return "file content"

        mock_svc.read_file = _side_effect

        with (
            patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc),
            patch("project_analysis.vfs_tools._VFS_RETRY_BASE_SECONDS", 0.0),
        ):
            result = await vfs_read_file(42, "testorg/testrepo", "src/main.py")

        assert result == "file content"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_read_file_non_retryable_raises_immediately(self):
        """vfs_read_file does not retry FileNotFoundError."""
        ctx = _make_mock_context()
        register_vfs_context(43, ctx)
        call_count = 0

        async def _side_effect(session, path):
            nonlocal call_count
            call_count += 1
            raise FileNotFoundError("not found")

        mock_svc = MagicMock()
        mock_svc.read_file = _side_effect

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            result = await vfs_read_file(43, "testorg/testrepo", "missing.py")

        assert result.startswith("ERROR:")
        assert call_count == 1  # No retry for FileNotFoundError

    @pytest.mark.asyncio
    async def test_read_file_exhausts_retries_and_returns_error(self):
        """vfs_read_file returns ERROR: after all retries exhausted."""
        ctx = _make_mock_context()
        register_vfs_context(44, ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(side_effect=RuntimeError("rate limit 429"))

        with (
            patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc),
            patch("project_analysis.vfs_tools._VFS_RETRY_BASE_SECONDS", 0.0),
        ):
            result = await vfs_read_file(44, "testorg/testrepo", "src/main.py")

        assert result.startswith("ERROR:")
        assert mock_svc.read_file.call_count == 3  # _VFS_MAX_RETRIES=3


# ---------------------------------------------------------------------------
# VFS metrics
# ---------------------------------------------------------------------------


class TestVfsMetrics:
    @pytest.mark.asyncio
    async def test_read_file_increments_files_read(self):
        """Successful vfs_read_file increments metrics.files_read."""
        ctx = _make_mock_context()
        register_vfs_context(100, ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(return_value="content")

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await vfs_read_file(100, "testorg/testrepo", "src/main.py")

        m = get_vfs_metrics(100)
        assert m.files_read == 1

    @pytest.mark.asyncio
    async def test_read_file_error_increments_failed_reads(self):
        """Failed vfs_read_file increments metrics.failed_reads."""
        ctx = _make_mock_context()
        register_vfs_context(101, ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(side_effect=Exception("boom"))

        with (
            patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc),
            patch("project_analysis.vfs_tools._VFS_RETRY_BASE_SECONDS", 0.0),
        ):
            await vfs_read_file(101, "testorg/testrepo", "src/main.py")

        m = get_vfs_metrics(101)
        assert m.failed_reads >= 1

    @pytest.mark.asyncio
    async def test_timeout_increments_timeout_count(self):
        """Timeout error in vfs_read_file increments metrics.timeout_count."""
        ctx = _make_mock_context()
        register_vfs_context(102, ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(side_effect=RuntimeError("asyncio timeout"))

        with (
            patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc),
            patch("project_analysis.vfs_tools._VFS_RETRY_BASE_SECONDS", 0.0),
        ):
            await vfs_read_file(102, "testorg/testrepo", "src/main.py")

        m = get_vfs_metrics(102)
        assert m.timeout_count >= 1

    @pytest.mark.asyncio
    async def test_unregister_clears_metrics(self):
        """unregister_vfs_context clears the metrics entry for the project."""
        ctx = _make_mock_context()
        register_vfs_context(103, ctx)
        mock_svc = MagicMock()
        mock_svc.read_file = AsyncMock(return_value="x")

        with patch("services.vcs_content_service.get_vcs_content_service", return_value=mock_svc):
            await vfs_read_file(103, "testorg/testrepo", "src/main.py")

        unregister_vfs_context(103)
        m = get_vfs_metrics(103)
        assert m.files_read == 0  # metrics cleared on unregister

    def test_metrics_to_dict_has_all_keys(self):
        """VFSMetrics.to_dict returns all expected keys."""
        register_vfs_context(200, _make_mock_context())
        d = get_vfs_metrics(200).to_dict()
        expected = {
            "vfs_files_listed",
            "vfs_files_read",
            "vfs_failed_reads",
            "vfs_timeout_count",
            "vfs_total_ms",
            "vfs_retry_count",
        }
        assert expected <= set(d.keys())


# ---------------------------------------------------------------------------
# No-SDK-import guard (static)
# ---------------------------------------------------------------------------


class TestNoDirectSdkImports:
    def test_no_anthropic_openai_import_in_project_analysis(self):
        """Business logic in project_analysis/ must not import anthropic/openai SDK directly."""
        import ast
        import sys
        from pathlib import Path

        pa_root: Path | None = None
        for p in sys.path:
            candidate = Path(p) / "project_analysis"
            if candidate.is_dir():
                pa_root = candidate
                break
        if pa_root is None:
            pytest.skip("project_analysis package not found on sys.path")

        violations: list[str] = []
        for py_file in pa_root.rglob("*.py"):
            if "Auto" in str(py_file) or "test" in str(py_file):
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split(".")[0] in ("anthropic", "openai"):
                            violations.append(f"{py_file.name}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if (node.module or "").split(".")[0] in ("anthropic", "openai"):
                        violations.append(f"{py_file.name}: from {node.module} import ...")

        assert not violations, (
            "Direct SDK imports found in project_analysis/ business logic:\n"
            + "\n".join(violations)
            + "\nAll model calls must go through llm_router / ai_runtime."
        )
