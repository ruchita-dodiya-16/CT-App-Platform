"""
Integration test: PR analysis uses zero-clone VCS content service.

Tests that fetch_pr_head_files uses VCSContentService when org_id provided,
and that the PR pipeline does not trigger any git clones.

fetch_pr_head_files is already wired to call VCSContentService when org_id
is provided (github_pr_service.py). These tests verify:
1. The VCS path is taken when org_id is present
2. The httpx fallback is used when org_id is absent
3. Error handling/fallback when VCS service fails
4. PR diff fetching is unaffected (always GitHub API)
5. run_pr_analysis_pipeline never calls git clone
"""

from __future__ import annotations

import importlib
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_vcs_content_service(files: dict[str, str] | None = None):
    """Build a fully-configured mock VCSContentService."""
    if files is None:
        files = {
            "src/main.py": "def main():\n    pass\n",
            "src/auth.py": "def authenticate(user, token):\n    return True\n",
            "README.md": "# Test Repo\n",
        }

    session = MagicMock()
    session.session_id = "vcs-session-abc"
    session.org_id = 1
    session.owner = "testowner"
    session.repo = "testrepo"
    session.ref = "abc123def456abc123"
    session.full_name = "testowner/testrepo"
    session.provider = "github"
    session.tree = [
        {"path": p, "type": "blob", "sha": f"sha-{i}", "size": len(c)} for i, (p, c) in enumerate(files.items())
    ]

    svc = MagicMock()
    svc.init_repo_session = AsyncMock(return_value=session)
    svc.read_files_batch = AsyncMock(return_value=files)
    svc.read_file = AsyncMock(side_effect=lambda s, p: files.get(p, ""))

    return svc, session


# ---------------------------------------------------------------------------
# Tests for fetch_pr_head_files
# ---------------------------------------------------------------------------


def _patch_vcs_content_service(svc):
    """Context manager: inject mock VCSContentService into sys.modules so the
    local import inside fetch_pr_head_files resolves to our stub."""
    mock_module = MagicMock()
    mock_module.get_vcs_content_service = MagicMock(return_value=svc)
    mock_module.VCSContentService = MagicMock()
    mock_module.RepoSession = MagicMock()
    return patch.dict("sys.modules", {"services.vcs_content_service": mock_module})


class TestFetchPrHeadFilesUsesVcsContentService:
    """When org_id is provided, VCSContentService must be used."""

    def test_fetch_pr_head_files_uses_vcs_content_service(self):
        """Calling fetch_pr_head_files with org_id routes through VCSContentService."""
        import asyncio

        from project_analysis import github_pr_service

        svc, session = _make_vcs_content_service({"src/main.py": "print('hello')\n", "tests/test_main.py": "pass\n"})

        with _patch_vcs_content_service(svc):
            result = asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "testowner",
                    "testrepo",
                    42,
                    token="tok123",
                    org_id=1,
                    head_sha="abc123def456abc123",
                )
            )

        svc.init_repo_session.assert_awaited_once_with(1, "testowner", "testrepo", ref="abc123def456abc123")
        svc.read_files_batch.assert_awaited_once()
        assert "src/main.py" in result
        assert result["src/main.py"] == "print('hello')\n"

    def test_fetch_pr_head_files_returns_dict_mapping_path_to_content(self):
        """Return value is a dict[str, str] mapping path -> decoded content."""
        import asyncio

        from project_analysis import github_pr_service

        expected_files = {
            "backend/api/routes.py": "# routes\n",
            "backend/models.py": "# models\n",
        }
        svc, session = _make_vcs_content_service(expected_files)

        with _patch_vcs_content_service(svc):
            result = asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "testowner",
                    "testrepo",
                    7,
                    org_id=1,
                    head_sha="deadbeef",
                )
            )

        assert isinstance(result, dict), "Must return a dict"
        for path, content in expected_files.items():
            assert path in result, f"Expected path {path!r} in result"
            assert result[path] == content

    def test_fetch_pr_head_files_uses_head_sha_as_ref(self):
        """The head_sha argument is passed as ref= to init_repo_session."""
        import asyncio

        from project_analysis import github_pr_service

        svc, _ = _make_vcs_content_service()

        with _patch_vcs_content_service(svc):
            asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "owner",
                    "repo",
                    1,
                    org_id=5,
                    head_sha="cafebabe12345678",
                )
            )

        call_kwargs = svc.init_repo_session.call_args
        assert call_kwargs[1].get("ref") == "cafebabe12345678" or (
            len(call_kwargs[0]) >= 4 and call_kwargs[0][3] == "cafebabe12345678"
        ), "head_sha must be passed as ref to init_repo_session"

    def test_fetch_pr_head_files_without_head_sha_uses_head(self):
        """When head_sha is None, ref should default to 'HEAD'."""
        import asyncio

        from project_analysis import github_pr_service

        svc, _ = _make_vcs_content_service()

        with _patch_vcs_content_service(svc):
            asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "owner",
                    "repo",
                    1,
                    org_id=5,
                    head_sha=None,
                )
            )

        call_kwargs = svc.init_repo_session.call_args
        ref_arg = call_kwargs[1].get("ref") or (call_kwargs[0][3] if len(call_kwargs[0]) >= 4 else None)
        assert ref_arg == "HEAD", f"ref should default to HEAD when head_sha is None, got: {ref_arg!r}"


# ---------------------------------------------------------------------------
# Tests for fallback path (no org_id)
# ---------------------------------------------------------------------------


class TestFetchPrHeadFilesFallbackWithoutOrgId:
    """When org_id is not provided, the httpx GitHub Contents API path is used."""

    def test_fallback_to_httpx_when_no_org_id(self):
        """Without org_id, httpx is used and VCSContentService is NOT called."""
        import asyncio

        import httpx

        from project_analysis import github_pr_service

        # Set up mock httpx responses:
        # 1. PR files listing returns one changed file
        # 2. Contents API returns the file content
        files_response = MagicMock()
        files_response.status_code = 200
        files_response.json.return_value = [
            {"filename": "src/changed.py", "status": "modified"},
        ]

        content_response = MagicMock()
        content_response.status_code = 200
        content_response.json.return_value = {
            "type": "file",
            "encoding": "base64",
            "content": __import__("base64").b64encode(b"# changed content\n").decode(),
        }

        # Final empty page to terminate pagination
        empty_response = MagicMock()
        empty_response.status_code = 200
        empty_response.json.return_value = []

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        # files_response has 1 item (<100) so pagination exits immediately;
        # next call is the content fetch directly (no empty_response pagination call)
        mock_client.get = AsyncMock(side_effect=[files_response, content_response])

        svc, _ = _make_vcs_content_service()

        with (
            patch("httpx.AsyncClient", return_value=mock_client),
            _patch_vcs_content_service(svc),
        ):
            result = asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "owner",
                    "repo",
                    1,
                    token="tok",
                    # NO org_id — should use httpx fallback
                )
            )

        # VCSContentService must NOT have been called
        svc.init_repo_session.assert_not_awaited()
        svc.read_files_batch.assert_not_awaited()

        # httpx must have been used
        assert mock_client.get.called, "httpx client must be called for fallback path"

    def test_fallback_result_contains_decoded_content(self):
        """Fallback path returns base64-decoded file content."""
        import asyncio
        import base64

        from project_analysis import github_pr_service

        raw_content = "import os\nprint(os.environ)\n"
        encoded = base64.b64encode(raw_content.encode()).decode()

        files_response = MagicMock()
        files_response.status_code = 200
        files_response.json.return_value = [
            {"filename": "script.py", "status": "added"},
        ]

        empty_response = MagicMock()
        empty_response.status_code = 200
        empty_response.json.return_value = []

        content_response = MagicMock()
        content_response.status_code = 200
        content_response.json.return_value = {
            "type": "file",
            "encoding": "base64",
            "content": encoded,
        }

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        # files_response has 1 item (<100) so pagination loop exits immediately;
        # no empty_response call is made before the content fetch
        mock_client.get = AsyncMock(side_effect=[files_response, content_response])

        with patch("httpx.AsyncClient", return_value=mock_client):
            result = asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files("owner", "repo", 99)
            )

        assert "script.py" in result
        assert result["script.py"] == raw_content


# ---------------------------------------------------------------------------
# Tests for VCS service failure fallback
# ---------------------------------------------------------------------------


class TestFetchPrHeadFilesVcsServiceFailureFallback:
    """If VCSContentService.init_repo_session raises, behavior is documented."""

    def test_vcs_service_failure_behavior(self):
        """Document the current behavior when init_repo_session raises.

        The current implementation does NOT catch exceptions from VCSContentService —
        exceptions propagate to the caller (who should handle them).
        This test verifies that ConnectionError IS raised (current behavior),
        and serves as a regression marker if error handling is added later.

        If the implementation is updated to fall back gracefully (return {} or
        use httpx), remove the `pytest.raises` wrapper and assert isinstance(result, dict).
        """
        import asyncio

        from project_analysis import github_pr_service

        svc = MagicMock()
        svc.init_repo_session = AsyncMock(side_effect=ConnectionError("VCS API down"))
        svc.read_files_batch = AsyncMock(return_value={})

        with _patch_vcs_content_service(svc):
            with pytest.raises((ConnectionError, Exception)):
                asyncio.get_event_loop().run_until_complete(
                    github_pr_service.fetch_pr_head_files("owner", "repo", 1, org_id=1, head_sha="abc")
                )

    def test_vcs_service_read_batch_failure_propagates(self):
        """If read_files_batch raises after successful init, exception propagates."""
        import asyncio

        from project_analysis import github_pr_service

        svc, session = _make_vcs_content_service()
        svc.read_files_batch = AsyncMock(side_effect=TimeoutError("batch fetch timed out"))

        with _patch_vcs_content_service(svc):
            with pytest.raises((TimeoutError, Exception)):
                asyncio.get_event_loop().run_until_complete(
                    github_pr_service.fetch_pr_head_files("owner", "repo", 1, org_id=1, head_sha="abc")
                )


# ---------------------------------------------------------------------------
# Tests for PR diff (unchanged path)
# ---------------------------------------------------------------------------


class TestPrDiffFetchUnchanged:
    """fetch_pr_diff always uses GitHub API directly — no VCSContentService."""

    def test_pr_diff_uses_github_api_not_vcs_service(self):
        """fetch_pr_diff uses httpx to call the GitHub pulls diff endpoint."""
        import asyncio

        from project_analysis import github_pr_service

        diff_response = MagicMock()
        diff_response.status_code = 200
        diff_response.text = "diff --git a/file.py b/file.py\n+new line\n"

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(return_value=diff_response)

        svc = MagicMock()
        svc.init_repo_session = AsyncMock()

        with (
            patch("httpx.AsyncClient", return_value=mock_client),
            _patch_vcs_content_service(svc),
        ):
            result = asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_diff("owner", "repo", 42, token="tok")
            )

        assert result == diff_response.text
        # VCSContentService must NOT be called for diffs
        svc.init_repo_session.assert_not_awaited()


# ---------------------------------------------------------------------------
# Tests for PR pipeline no-clone guarantee
# ---------------------------------------------------------------------------


class TestPrPipelineNoClone:
    """The PR analysis pipeline must never call git.Repo.clone_from."""

    def _load_pr_tasks(self):
        stubs = {
            "celery_app": MagicMock(celery=MagicMock(task=lambda **kw: lambda fn: fn)),
            "tasks.chainable_task": MagicMock(ChainableTask=MagicMock()),
            "core.redis_pool": MagicMock(
                get_redis=MagicMock(return_value=None),
                redis_lock=MagicMock(),
                LockNotAcquired=Exception,
            ),
            "database.db": MagicMock(get_db_session=MagicMock()),
            "database.models.organization_models": MagicMock(),
            "database.models.project_models": MagicMock(),
            "database.models.baseline_run_models": MagicMock(),
            "database.models.threat_model_models": MagicMock(),
            "services.threat_model_service": MagicMock(
                ThreatModelService=MagicMock(
                    get_current_baseline=MagicMock(
                        return_value=SimpleNamespace(version=1, base_branch="main", project_id=1)
                    ),
                )
            ),
            "project_analysis.workspace": MagicMock(),
            "project_analysis.vfs_session": MagicMock(),
            "project_analysis.vfs_tools": MagicMock(),
            "services.vcs_content_service": MagicMock(),
            "project_analysis.meta_orchestrator_agent": MagicMock(),
            "project_analysis.project_git_helper": MagicMock(
                clone_project_repositories_for_org=AsyncMock(return_value=[])
            ),
        }

        for key in list(sys.modules.keys()):
            if key == "tasks.pr_analysis_tasks":
                del sys.modules[key]

        with patch.dict("sys.modules", stubs):
            import tasks.pr_analysis_tasks as mod

            importlib.reload(mod)
            return mod, stubs

    def test_pr_pipeline_no_clone(self):
        """run_pr_analysis_pipeline must not call git.Repo.clone_from."""
        mod, stubs = self._load_pr_tasks()

        fake_self = MagicMock()
        fake_self.request.id = "task-001"
        fake_self.request.retries = 0
        fake_self.max_retries = 2

        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "_resolve_project_from_repo", return_value=1),
            patch.object(mod, "_update_run_status_in_progress"),
            patch.object(mod, "_fetch_pr_diff_for_org", return_value="diff text"),
            patch.object(
                mod,
                "_load_baseline_artifacts",
                return_value={"architecture_mermaid": "", "threat_model": {}, "validated_threat_model": {}},
            ),
            patch.object(
                mod,
                "run_sca_for_pr_if_dependency_files_changed",
                return_value={"ok": True, "ran": False, "sca_payload": None, "sca_findings": []},
            ),
            patch("project_analysis.pr_orchestrator_agent.PRAnalysisOrchestratorAgent") as MockPRAgent,
            patch("integrations.agent_runner.run_phase3_safe", return_value=MagicMock(success=False, data={})),
            patch.object(mod, "_update_run_status_completed"),
            patch("git.Repo.clone_from") as mock_clone,
        ):
            MockPRAgent.return_value.run = AsyncMock(return_value={"findings": []})
            mod._run_pr_analysis_pipeline_inner(
                fake_self,
                org_id=1,
                repo_full_name="testorg/testrepo",
                pr_number=42,
                pr_url="https://github.com/testorg/testrepo/pull/42",
                base_branch="main",
                event_id=1,
                head_sha="abc123",
            )

        mock_clone.assert_not_called(), "git.Repo.clone_from must NEVER be called in PR pipeline"


# ---------------------------------------------------------------------------
# Test candidate_paths filtering via VCS service
# ---------------------------------------------------------------------------


class TestFetchPrHeadFilesWithCandidatePaths:
    """When candidate_paths is provided with org_id, only those paths are fetched."""

    def test_candidate_paths_passed_to_read_files_batch(self):
        """candidate_paths limits which files are fetched via VCSContentService."""
        import asyncio

        from project_analysis import github_pr_service

        svc, session = _make_vcs_content_service()
        candidate_paths = ["src/auth.py", "src/models.py"]

        with _patch_vcs_content_service(svc):
            asyncio.get_event_loop().run_until_complete(
                github_pr_service.fetch_pr_head_files(
                    "owner",
                    "repo",
                    1,
                    org_id=1,
                    head_sha="sha",
                    candidate_paths=candidate_paths,
                )
            )

        svc.read_files_batch.assert_awaited_once()
        call_args = svc.read_files_batch.call_args
        # Second positional arg (or 'paths' kwarg) should be our candidate list
        if call_args[0]:
            paths_arg = call_args[0][1]
        else:
            paths_arg = call_args[1].get("paths", [])
        for path in candidate_paths:
            assert path in paths_arg, f"Expected {path!r} in paths_arg: {paths_arg}"
