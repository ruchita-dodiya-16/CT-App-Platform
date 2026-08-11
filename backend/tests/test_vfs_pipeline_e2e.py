"""
End-to-end test: VFS pipeline from context creation through agent tool access to cleanup.

Tests the full flow:
  VFSAnalysisContext creation → register_vfs_context → VFS tool calls
  → unregister_vfs_context → verify cleanup

Because vfs_session.py and vfs_tools.py are not yet implemented (Phase 2 of
the zero-clone migration), these tests use stub implementations that match
the planned interface. They serve as executable specifications: once the
real modules exist, replace the stubs and verify the tests still pass.

Expected interface:
  vfs_tools.register_vfs_context(project_id, analysis_id, context)
  vfs_tools.unregister_vfs_context(project_id)
  vfs_tools.vfs_read_file(project_id, repo_name, path) -> str
  vfs_tools.vfs_glob(project_id, repo_name, pattern) -> str (newline-separated)
  vfs_tools.vfs_grep(project_id, repo_name, pattern) -> str ("path:line: content")
  vfs_tools.vfs_read_files_batch(project_id, repo_name, paths) -> str (JSON)
  vfs_tools.vfs_list_repos(project_id) -> str (newline-separated)
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import re
import sys
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

# ---------------------------------------------------------------------------
# Stub implementations of the planned VFS modules
# The real modules will live at:
#   project_analysis/vfs_session.py
#   project_analysis/vfs_tools.py
#   services/vcs_content_service.py
# ---------------------------------------------------------------------------


class _StubRepoSession:
    """Minimal stub matching the planned RepoSession interface."""

    def __init__(
        self,
        org_id: int,
        owner: str,
        repo: str,
        ref: str,
        files: dict[str, str] | None = None,
    ):
        self.session_id = f"stub-session-{owner}-{repo}"
        self.org_id = org_id
        self.owner = owner
        self.repo = repo
        self.ref = ref
        self.full_name = f"{owner}/{repo}"
        self.provider = "github"
        self._files: dict[str, str] = files or {}
        self.tree = [
            {"path": p, "type": "blob", "sha": f"sha-{i}", "size": len(c)}
            for i, (p, c) in enumerate(self._files.items())
        ]

    async def read_file(self, path: str) -> str:
        if path not in self._files:
            raise FileNotFoundError(f"File not found in VFS: {path}")
        return self._files[path]

    async def read_files_batch(self, paths: list[str]) -> dict[str, str]:
        return {p: self._files[p] for p in paths if p in self._files}

    def glob(self, pattern: str) -> list[str]:
        return [p for p in self._files if fnmatch.fnmatch(p, pattern)]

    async def grep(self, pattern: str, file_glob: str | None = None) -> list[dict]:
        results = []
        compiled = re.compile(pattern)
        for path, content in self._files.items():
            if file_glob and not fnmatch.fnmatch(path, file_glob):
                continue
            for lineno, line in enumerate(content.splitlines(), start=1):
                if compiled.search(line):
                    results.append({"path": path, "line": lineno, "content": line})
        return results


class _StubVFSAnalysisContext:
    """Minimal stub matching the planned VFSAnalysisContext interface."""

    def __init__(self, analysis_id: str, project_id: int, org_id: int, sessions: dict[str, _StubRepoSession]):
        self.analysis_id = analysis_id
        self.project_id = project_id
        self.org_id = org_id
        self._sessions: dict[str, _StubRepoSession] = sessions  # full_name -> session

    def list_repos(self) -> list[str]:
        return list(self._sessions.keys())

    def get_session(self, repo_full_name: str) -> _StubRepoSession | None:
        return self._sessions.get(repo_full_name)

    def to_repo_context_list(self) -> list[dict]:
        return [
            {
                "full_name": s.full_name,
                "vfs_session_id": s.session_id,
                "commit_sha": s.ref,
                "ref": s.ref,
                "owner": s.owner,
                "repo": s.repo,
                "provider": s.provider,
            }
            for s in self._sessions.values()
        ]


# ---------------------------------------------------------------------------
# Stub VFS tools (matching planned vfs_tools.py interface)
# ---------------------------------------------------------------------------


class _StubVFSToolRegistry:
    """In-process registry for VFS contexts; mimics planned vfs_tools module."""

    def __init__(self):
        self._registry: dict[int, _StubVFSAnalysisContext] = {}

    def register_vfs_context(self, project_id: int, analysis_id: str, context: _StubVFSAnalysisContext) -> None:
        self._registry[project_id] = context

    def unregister_vfs_context(self, project_id: int) -> None:
        self._registry.pop(project_id, None)

    def _get_ctx(self, project_id: int) -> _StubVFSAnalysisContext | None:
        return self._registry.get(project_id)

    def _get_session(self, project_id: int, repo_name: str) -> _StubRepoSession | None:
        ctx = self._get_ctx(project_id)
        if ctx is None:
            return None
        return ctx.get_session(repo_name)

    def vfs_read_file(self, project_id: int, repo_name: str, path: str) -> str:
        session = self._get_session(project_id, repo_name)
        if session is None:
            return f"ERROR: No VFS context registered for project {project_id}"
        try:
            return asyncio.get_event_loop().run_until_complete(session.read_file(path))
        except FileNotFoundError as e:
            return f"ERROR: {e}"

    def vfs_glob(self, project_id: int, repo_name: str, pattern: str) -> str:
        session = self._get_session(project_id, repo_name)
        if session is None:
            return f"ERROR: No VFS context registered for project {project_id}"
        matches = session.glob(pattern)
        return "\n".join(sorted(matches))

    def vfs_grep(self, project_id: int, repo_name: str, pattern: str, file_glob: str | None = None) -> str:
        session = self._get_session(project_id, repo_name)
        if session is None:
            return f"ERROR: No VFS context registered for project {project_id}"
        results = asyncio.get_event_loop().run_until_complete(session.grep(pattern, file_glob))
        lines = [f"{r['path']}:{r['line']}: {r['content']}" for r in results]
        return "\n".join(lines)

    def vfs_read_files_batch(self, project_id: int, repo_name: str, paths: list[str]) -> str:
        session = self._get_session(project_id, repo_name)
        if session is None:
            return json.dumps({"error": f"No VFS context for project {project_id}"})
        files = asyncio.get_event_loop().run_until_complete(session.read_files_batch(paths))
        return json.dumps(files)

    def vfs_list_repos(self, project_id: int) -> str:
        ctx = self._get_ctx(project_id)
        if ctx is None:
            return f"ERROR: No VFS context registered for project {project_id}"
        return "\n".join(sorted(ctx.list_repos()))


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def registry():
    """Fresh VFS tool registry for each test."""
    return _StubVFSToolRegistry()


@pytest.fixture
def mock_vfs_context():
    """Fixture: single-repo VFS context with a few source files."""
    session = _StubRepoSession(
        org_id=1,
        owner="testorg",
        repo="testrepo",
        ref="abc123def456abc123def4",
        files={
            "src/main.py": "def main():\n    pass\n",
            "src/utils.py": "def helper():\n    return 42\n",
            "src/auth.py": "def authenticate(user, token):\n    if not token:\n        raise ValueError('no token')\n    return True\n",
            "README.md": "# Test Repo\nThis is a test.\n",
            "tests/test_main.py": "import pytest\n\ndef test_main():\n    pass\n",
        },
    )
    return _StubVFSAnalysisContext(
        analysis_id="analysis-123",
        project_id=1,
        org_id=1,
        sessions={"testorg/testrepo": session},
    )


@pytest.fixture
def multi_repo_context():
    """Fixture: three-repo VFS context."""
    sessions = {
        "myorg/backend": _StubRepoSession(
            org_id=2,
            owner="myorg",
            repo="backend",
            ref="sha-backend",
            files={"backend/api.py": "# backend API\n", "backend/models.py": "# models\n"},
        ),
        "myorg/frontend": _StubRepoSession(
            org_id=2,
            owner="myorg",
            repo="frontend",
            ref="sha-frontend",
            files={"src/App.tsx": "export default App;\n", "src/index.tsx": "import App;\n"},
        ),
        "myorg/shared": _StubRepoSession(
            org_id=2,
            owner="myorg",
            repo="shared",
            ref="sha-shared",
            files={"lib/utils.ts": "export const noop = () => {};\n"},
        ),
    }
    return _StubVFSAnalysisContext(
        analysis_id="analysis-456",
        project_id=2,
        org_id=2,
        sessions=sessions,
    )


# ---------------------------------------------------------------------------
# test_full_vfs_pipeline
# ---------------------------------------------------------------------------


class TestFullVfsPipeline:
    """Test the complete VFS lifecycle: register → use → unregister."""

    def test_full_vfs_pipeline(self, registry, mock_vfs_context):
        """Register → read → glob → grep → unregister → verify cleanup."""
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"

        # 1. Register context
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)
        assert registry._get_ctx(project_id) is not None, "Context must be registered"

        # 2. Read a file
        content = registry.vfs_read_file(project_id, repo, "src/main.py")
        assert content == "def main():\n    pass\n", f"Unexpected content: {content!r}"

        # 3. Glob for Python files
        py_files = registry.vfs_glob(project_id, repo, "**/*.py")
        # Result is newline-separated
        found = set(py_files.splitlines())
        assert "src/main.py" in found
        assert "src/auth.py" in found
        assert "README.md" not in found, "Non-Python files must not match *.py glob"

        # 4. Grep for function definitions
        grep_result = registry.vfs_grep(project_id, repo, r"def \w+\(")
        assert "def main" in grep_result or "src/main.py" in grep_result, (
            f"grep should find function definitions, got: {grep_result!r}"
        )

        # 5. Unregister
        registry.unregister_vfs_context(project_id)
        assert registry._get_ctx(project_id) is None, "Context must be removed after unregister"

        # 6. Subsequent tool call returns ERROR (not raises)
        result = registry.vfs_read_file(project_id, repo, "src/main.py")
        assert result.startswith("ERROR"), f"After unregister, tool must return ERROR message, got: {result!r}"


# ---------------------------------------------------------------------------
# test_vfs_glob_finds_python_files
# ---------------------------------------------------------------------------


class TestVfsGlobFindsPythonFiles:
    """vfs_glob with **/*.py returns only .py paths."""

    def test_glob_python_files_only(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_glob(project_id, repo, "**/*.py")
        paths = [p for p in result.splitlines() if p]

        assert len(paths) > 0, "Should find at least one .py file"
        for p in paths:
            assert p.endswith(".py"), f"Non-.py file matched: {p!r}"
        assert "README.md" not in paths

    def test_glob_returns_newline_separated(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_glob(project_id, repo, "src/*.py")
        # Must be newline-separated (not JSON, not comma-separated)
        assert isinstance(result, str)
        lines = [line for line in result.splitlines() if line]
        assert len(lines) >= 1

    def test_glob_no_match_returns_empty_string(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_glob(project_id, repo, "**/*.nonexistent")
        assert result.strip() == "", f"Expected empty result for no matches, got: {result!r}"

    def test_glob_mixed_extensions(self, registry):
        """Glob with mixed file types: only matching ones returned."""
        session = _StubRepoSession(
            org_id=1,
            owner="o",
            repo="r",
            ref="sha",
            files={
                "src/app.py": "# python\n",
                "src/index.ts": "// typescript\n",
                "src/styles.css": "body {}\n",
                "tests/test_app.py": "# test\n",
                "Dockerfile": "FROM python:3.12\n",
            },
        )
        ctx = _StubVFSAnalysisContext("a1", 10, 1, {"o/r": session})
        registry.register_vfs_context(10, "a1", ctx)

        py_result = registry.vfs_glob(10, "o/r", "**/*.py")
        py_files = set(py_result.splitlines())
        assert "src/app.py" in py_files
        assert "tests/test_app.py" in py_files
        assert "src/index.ts" not in py_files
        assert "Dockerfile" not in py_files


# ---------------------------------------------------------------------------
# test_vfs_grep_searches_content
# ---------------------------------------------------------------------------


class TestVfsGrepSearchesContent:
    """vfs_grep returns path:line: content format for matching lines."""

    def test_grep_finds_function_definitions(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_grep(project_id, repo, "def authenticate")
        assert "def authenticate" in result
        assert "src/auth.py" in result

    def test_grep_result_format(self, registry, mock_vfs_context):
        """Each match line is in 'path:line_number: content' format."""
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_grep(project_id, repo, "def ")
        for line in result.splitlines():
            if not line:
                continue
            # Format: path:lineno: content
            assert ":" in line, f"Result line must contain ':' separator: {line!r}"
            parts = line.split(":", 2)
            assert len(parts) >= 3, f"Result line must have path:line:content, got: {line!r}"
            try:
                int(parts[1])
            except ValueError:
                pytest.fail(f"Second part must be a line number, got: {parts[1]!r} in {line!r}")

    def test_grep_no_matches_returns_empty(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        result = registry.vfs_grep(project_id, repo, "THIS_PATTERN_DOES_NOT_EXIST_XYZ")
        assert result.strip() == "", f"Expected empty result, got: {result!r}"

    def test_grep_respects_file_glob(self, registry):
        """vfs_grep with file_glob only searches matching files."""
        session = _StubRepoSession(
            org_id=1,
            owner="o",
            repo="r",
            ref="sha",
            files={
                "src/main.py": "import os\nprint('hello')\n",
                "tests/test_main.py": "import pytest\nprint('test')\n",
                "README.md": "print this in readme\n",
            },
        )
        ctx = _StubVFSAnalysisContext("a2", 20, 1, {"o/r": session})
        registry.register_vfs_context(20, "a2", ctx)

        # Only search .py files
        result = registry.vfs_grep(20, "o/r", "print", file_glob="**/*.py")
        matched_paths = {line.split(":")[0] for line in result.splitlines() if line}

        assert "src/main.py" in matched_paths
        assert "tests/test_main.py" in matched_paths
        # README.md is not a .py file — must not be in results
        assert "README.md" not in matched_paths


# ---------------------------------------------------------------------------
# test_vfs_batch_read_efficiency
# ---------------------------------------------------------------------------


class TestVfsBatchReadEfficiency:
    """vfs_read_files_batch reads multiple files in one call."""

    def test_batch_read_returns_valid_json(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        paths = ["src/main.py", "src/auth.py"]
        result = registry.vfs_read_files_batch(project_id, repo, paths)

        # Must be valid JSON
        try:
            parsed = json.loads(result)
        except json.JSONDecodeError as e:
            pytest.fail(f"vfs_read_files_batch must return valid JSON, got: {result!r} ({e})")

        assert isinstance(parsed, dict), "Parsed JSON must be a dict"
        for path in paths:
            assert path in parsed, f"Expected {path!r} in result dict"

    def test_batch_read_all_requested_paths(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        all_paths = ["src/main.py", "src/utils.py", "src/auth.py", "README.md"]
        result = registry.vfs_read_files_batch(project_id, repo, all_paths)
        parsed = json.loads(result)

        assert len(parsed) == len(all_paths), f"Expected {len(all_paths)} files in result, got {len(parsed)}"

    def test_batch_read_missing_file_gracefully_excluded(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        paths = ["src/main.py", "nonexistent/file.py"]
        result = registry.vfs_read_files_batch(project_id, repo, paths)
        parsed = json.loads(result)

        assert "src/main.py" in parsed, "Existing file must be in batch result"
        assert "nonexistent/file.py" not in parsed, "Missing file must be excluded gracefully"

    def test_batch_read_returns_correct_content(self, registry, mock_vfs_context):
        project_id = mock_vfs_context.project_id
        repo = "testorg/testrepo"
        registry.register_vfs_context(project_id, mock_vfs_context.analysis_id, mock_vfs_context)

        paths = ["src/main.py"]
        result = registry.vfs_read_files_batch(project_id, repo, paths)
        parsed = json.loads(result)

        assert parsed["src/main.py"] == "def main():\n    pass\n"


# ---------------------------------------------------------------------------
# test_vfs_multi_repo_context
# ---------------------------------------------------------------------------


class TestVfsMultiRepoContext:
    """VFS context with multiple repos works correctly."""

    def test_vfs_list_repos_returns_all_repos(self, registry, multi_repo_context):
        project_id = multi_repo_context.project_id
        registry.register_vfs_context(project_id, multi_repo_context.analysis_id, multi_repo_context)

        result = registry.vfs_list_repos(project_id)
        repos = set(result.splitlines())

        assert "myorg/backend" in repos
        assert "myorg/frontend" in repos
        assert "myorg/shared" in repos
        assert len(repos) == 3, f"Expected 3 repos, got: {repos}"

    def test_vfs_read_file_works_for_each_repo(self, registry, multi_repo_context):
        project_id = multi_repo_context.project_id
        registry.register_vfs_context(project_id, multi_repo_context.analysis_id, multi_repo_context)

        # Read from backend repo
        backend_content = registry.vfs_read_file(project_id, "myorg/backend", "backend/api.py")
        assert "# backend API" in backend_content

        # Read from frontend repo
        frontend_content = registry.vfs_read_file(project_id, "myorg/frontend", "src/App.tsx")
        assert "export default App" in frontend_content

        # Read from shared repo
        shared_content = registry.vfs_read_file(project_id, "myorg/shared", "lib/utils.ts")
        assert "noop" in shared_content

    def test_vfs_repos_isolated_from_each_other(self, registry, multi_repo_context):
        """A file in one repo must not be accessible under a different repo name."""
        project_id = multi_repo_context.project_id
        registry.register_vfs_context(project_id, multi_repo_context.analysis_id, multi_repo_context)

        # backend file is NOT in frontend repo
        result = registry.vfs_read_file(project_id, "myorg/frontend", "backend/api.py")
        assert result.startswith("ERROR"), f"Cross-repo file access must return ERROR, got: {result!r}"

    def test_vfs_glob_scoped_to_repo(self, registry, multi_repo_context):
        """vfs_glob is scoped to a single repo."""
        project_id = multi_repo_context.project_id
        registry.register_vfs_context(project_id, multi_repo_context.analysis_id, multi_repo_context)

        py_files = registry.vfs_glob(project_id, "myorg/backend", "**/*.py")
        found = set(py_files.splitlines())

        # backend has .py files
        assert any(".py" in f for f in found)
        # frontend's .tsx files must not appear in backend glob
        assert not any(".tsx" in f for f in found)

    def test_to_repo_context_list_has_vfs_session_ids(self, multi_repo_context):
        """to_repo_context_list returns entries with vfs_session_id, no codebase_path."""
        context_list = multi_repo_context.to_repo_context_list()

        assert len(context_list) == 3
        for entry in context_list:
            assert "vfs_session_id" in entry, f"Entry must have vfs_session_id: {entry}"
            assert "codebase_path" not in entry, f"Entry must NOT have codebase_path: {entry}"
            assert "full_name" in entry
            assert "commit_sha" in entry
            assert "ref" in entry


# ---------------------------------------------------------------------------
# test_vfs_context_isolation_across_projects
# ---------------------------------------------------------------------------


class TestVfsContextIsolationAcrossProjects:
    """VFS contexts for different projects do not interfere."""

    def test_separate_projects_have_independent_contexts(self, registry):
        session_a = _StubRepoSession(org_id=1, owner="orgA", repo="repo1", ref="sha1", files={"a.py": "# orgA\n"})
        session_b = _StubRepoSession(org_id=2, owner="orgB", repo="repo2", ref="sha2", files={"b.py": "# orgB\n"})

        ctx_a = _StubVFSAnalysisContext("analysis-A", 100, 1, {"orgA/repo1": session_a})
        ctx_b = _StubVFSAnalysisContext("analysis-B", 200, 2, {"orgB/repo2": session_b})

        registry.register_vfs_context(100, "analysis-A", ctx_a)
        registry.register_vfs_context(200, "analysis-B", ctx_b)

        # Project 100 sees only orgA/repo1
        result_a = registry.vfs_read_file(100, "orgA/repo1", "a.py")
        assert "# orgA" in result_a

        # Project 200 sees only orgB/repo2
        result_b = registry.vfs_read_file(200, "orgB/repo2", "b.py")
        assert "# orgB" in result_b

        # Cross-project access must fail
        cross_result = registry.vfs_read_file(100, "orgB/repo2", "b.py")
        assert cross_result.startswith("ERROR"), "Cross-project access must be denied"

        # Unregister project A — project B is unaffected
        registry.unregister_vfs_context(100)
        result_b_after = registry.vfs_read_file(200, "orgB/repo2", "b.py")
        assert "# orgB" in result_b_after, "Project B context must survive project A unregister"
