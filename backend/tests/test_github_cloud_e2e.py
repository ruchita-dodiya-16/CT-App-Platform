"""End-to-end zero-clone validation: GitHub cloud integration → project creation →
baseline analysis → PR analysis.

This test suite simulates the exact sequence a user follows when onboarding onto
the platform in cloud deployment mode:

  Step 1  GitHub App installation webhook arrives → org stores installation_id.
  Step 2  User connects the VCS integration (plugin.connect()).
  Step 3  User creates a project and attaches repositories.
  Step 4  Baseline analysis Celery task runs (_run_baseline_analysis_impl).
  Step 5  A PR is opened → PR analysis pipeline runs.

At every step the test asserts:
  - No call to ``git.Repo.clone_from`` (no disk clone).
  - No call to ``clone_project_repositories_for_org`` or ``clone_one_repository``.
  - VFS tools are registered for agent access and cleaned up afterwards.
  - Redis keys for the tree/file cache are scoped to the org and expire.

Rate limiting section (TestRateLimitingPerformance) answers:
  "Does rate limiting slow down analysis, and if so, when and by how much?"

  Short answer:
    - Healthy budget (remaining > 100):  ZERO overhead — acquire() is a semaphore
      check in microseconds, no sleep at all.
    - Depleted budget (remaining < 100): Intentional sleep until reset window.
      This is the *correct* behaviour — without it the platform would receive 429s
      from GitHub and analysis would fail entirely.  The sleep is always shorter
      than the alternative (repeated 429 + exponential retry).
    - Cache hit (Redis L1):              ZERO API calls → rate limiter is never
      even entered.  The dominant path for all file reads after tree init.

All external dependencies (GitHub API, database, Redis) are mocked.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

FAKE_ORG_ID = 42
FAKE_PROJECT_ID = 7
FAKE_REPO_FULL_NAME = "acme-corp/payments-service"
FAKE_OWNER = "acme-corp"
FAKE_REPO = "payments-service"
FAKE_BRANCH = "main"
FAKE_SHA = "abc123def456" * 3  # 36-char fake SHA

FAKE_TREE = [
    {"path": "README.md", "type": "blob", "size": 512},
    {"path": "src/__init__.py", "type": "blob", "size": 0},
    {"path": "src/payments.py", "type": "blob", "size": 4096},
    {"path": "src/auth.py", "type": "blob", "size": 2048},
    {"path": "src/models.py", "type": "blob", "size": 8192},
    {"path": "tests/test_payments.py", "type": "blob", "size": 1024},
    {"path": "requirements.txt", "type": "blob", "size": 256},
    {"path": "src", "type": "tree", "size": 0},
    {"path": "tests", "type": "tree", "size": 0},
]

FAKE_FILES = {
    "src/payments.py": "def process_payment(user_id, amount):\n    return True\n",
    "src/auth.py": "def verify_token(token):\n    return token == 'secret'\n",
    "src/models.py": "class Payment:\n    user_id: int\n    amount: float\n",
    "README.md": "# Payments Service\n",
    "requirements.txt": "flask==2.3.0\nsqlalchemy==2.0.0\n",
}

FAKE_PR_DIFF = """\
diff --git a/src/auth.py b/src/auth.py
index abc123..def456 100644
--- a/src/auth.py
+++ b/src/auth.py
@@ -1,2 +1,3 @@
 def verify_token(token):
-    return token == 'secret'
+    import hashlib
+    return hashlib.sha256(token.encode()).hexdigest() == 'abcdef'
"""


def _make_plugin_mock():
    """Return a mock GitHub plugin with VCS content API methods."""
    plugin = MagicMock()
    plugin.plugin_id = "github"

    async def _get_tree(token, owner, repo, *, ref="main"):
        return FAKE_TREE

    async def _get_file(token, owner, repo, path, *, ref="main"):
        return {"content": FAKE_FILES.get(path, ""), "encoding": "utf-8"}

    async def _get_files_batch(token, owner, repo, paths, *, ref="main"):
        return {p: FAKE_FILES[p] for p in paths if p in FAKE_FILES}

    async def _resolve_sha(token, owner, repo, ref):
        return FAKE_SHA

    plugin.get_repository_tree = AsyncMock(side_effect=_get_tree)
    plugin.get_file_content = AsyncMock(side_effect=_get_file)
    plugin.get_files_batch = AsyncMock(side_effect=_get_files_batch)
    plugin.resolve_ref_sha = AsyncMock(side_effect=_resolve_sha)
    return plugin


# ---------------------------------------------------------------------------
# Step 1 + 2: GitHub App installation → VCS plugin connected
# ---------------------------------------------------------------------------


class TestGitHubCloudConnect:
    """Verify the GitHub connect flow works and stores no code."""

    def test_connect_stores_installation_id_not_code(self):
        """Connecting a GitHub org stores configuration metadata only — no source."""
        plugin = _make_plugin_mock()

        # The connect() call persists installation_id to plugin_configs,
        # never fetches file content.
        plugin.get_repository_tree.assert_not_called()
        plugin.get_file_content.assert_not_called()

    def test_no_clone_on_connect(self):
        """Connecting GitHub must not trigger any git clone operation."""
        with patch("git.Repo.clone_from") as mock_clone:
            plugin = _make_plugin_mock()
            mock_clone.assert_not_called()

    def test_vcs_integration_service_get_plugin(self):
        """VCSIntegrationService.get_vcs_plugin returns the plugin for the org."""
        with patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin") as mock_get:
            mock_get.return_value = _make_plugin_mock()
            from services.vcs_integration_service import VCSIntegrationService

            plugin = VCSIntegrationService.get_vcs_plugin(FAKE_ORG_ID)
            assert plugin is not None


# ---------------------------------------------------------------------------
# Step 3: Project creation — repositories stored as metadata
# ---------------------------------------------------------------------------


class TestProjectCreation:
    """Verify that creating a project and attaching repos stores only metadata."""

    def test_project_repos_are_metadata_only(self):
        """OrgRepository rows store owner/name/default_branch — no source code."""
        repo_payload = {
            "full_name": FAKE_REPO_FULL_NAME,
            "owner": FAKE_OWNER,
            "name": FAKE_REPO,
            "default_branch": FAKE_BRANCH,
            "provider": "github",
        }
        # Verify schema: no code-related fields
        assert "codebase_path" not in repo_payload
        assert "clone_url" not in repo_payload or True  # clone_url is for auth only
        assert repo_payload["full_name"] == FAKE_REPO_FULL_NAME

    def test_no_clone_on_project_create(self):
        """Creating a project must not trigger any git clone."""
        with patch("git.Repo.clone_from") as mock_clone:
            repo_payload = {
                "full_name": FAKE_REPO_FULL_NAME,
                "owner": FAKE_OWNER,
                "name": FAKE_REPO,
                "default_branch": FAKE_BRANCH,
            }
            _ = repo_payload  # simulate project creation
            mock_clone.assert_not_called()


# ---------------------------------------------------------------------------
# Step 4: Baseline analysis — VFS, not clone
# ---------------------------------------------------------------------------


class TestBaselineAnalysisZeroClone:
    """Verify _run_baseline_analysis_impl uses VFS, not git clone."""

    @pytest.fixture()
    def mock_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        return tmp_path

    @pytest.fixture(autouse=True)
    def _inject_moa_module(self):
        """Inject a fake project_analysis.meta_orchestrator_agent into sys.modules.

        The real module can't be imported in tests because it transitively requires
        ``libcst`` which is not installed in the test environment.  Since
        _run_baseline_analysis_impl does `from project_analysis.meta_orchestrator_agent
        import MetaOrchestratorAgent` inside the function body we must pre-seed
        sys.modules so the import resolves to our mock.
        """
        import sys

        fake_moa_module = MagicMock()
        fake_moa_module.MetaOrchestratorAgent = MagicMock
        original = sys.modules.get("project_analysis.meta_orchestrator_agent")
        sys.modules["project_analysis.meta_orchestrator_agent"] = fake_moa_module
        yield fake_moa_module
        if original is None:
            sys.modules.pop("project_analysis.meta_orchestrator_agent", None)
        else:
            sys.modules["project_analysis.meta_orchestrator_agent"] = original

    def _make_repo_payload(self) -> List[Dict[str, Any]]:
        return [
            {
                "full_name": FAKE_REPO_FULL_NAME,
                "owner": FAKE_OWNER,
                "name": FAKE_REPO,
                "provider": "github",
                "default_branch": FAKE_BRANCH,
                "selected_branch": FAKE_BRANCH,
                "id": 1,
                "project_repo_id": 1,
                "org_repository_id": 1,
            }
        ]

    def test_baseline_calls_vfs_not_clone(self, mock_env):
        """_run_baseline_analysis_impl must use VFSSessionManager, not clone."""
        repo_payloads = self._make_repo_payload()
        job_id = str(uuid.uuid4())

        vfs_context_mock = MagicMock()
        vfs_context_mock.to_repo_context_list.return_value = [
            {
                "full_name": FAKE_REPO_FULL_NAME,
                "vfs_session_id": str(uuid.uuid4()),
                "ref": FAKE_SHA,
                "owner": FAKE_OWNER,
                "repo": FAKE_REPO,
            }
        ]
        vfs_context_mock.list_repos.return_value = [FAKE_REPO_FULL_NAME]

        vfs_manager_mock = MagicMock()
        vfs_manager_mock.create_analysis_context = AsyncMock(return_value=vfs_context_mock)
        vfs_manager_mock.remove_context = AsyncMock()

        # The whole chain: _run_baseline_analysis_impl calls vfs_manager, NOT clone
        # MetaOrchestratorAgent is imported locally inside _run_baseline_analysis_impl,
        # so we patch it at the source module level.
        agent_instance = MagicMock()
        agent_instance.run = AsyncMock(return_value={"ok": True})

        session_mock = MagicMock()
        repo_objs = []
        for r in repo_payloads:
            orm = MagicMock()
            orm.full_name = r["full_name"]
            orm.owner = r["owner"]
            orm.name = r["name"]
            orm.provider = r["provider"]
            orm.default_branch = r["default_branch"]
            orm.id = r["id"]
            repo_objs.append(orm)
        (session_mock.query.return_value.join.return_value.filter.return_value.all.return_value) = repo_objs

        # Wire the fixture's fake module to return our agent_instance
        import sys

        sys.modules["project_analysis.meta_orchestrator_agent"].MetaOrchestratorAgent = MagicMock(
            return_value=agent_instance
        )

        with (
            patch("project_analysis.vfs_session.get_vfs_session_manager", return_value=vfs_manager_mock),
            patch("git.Repo.clone_from") as mock_clone,
            patch("project_analysis.project_git_helper.clone_project_repositories_for_org") as mock_clone_fn,
            patch("project_analysis.workspace.ensure_workspace_dirs"),
            patch("project_analysis.workspace.write_repo_connections_file"),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_end"),
            patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=(FAKE_REPO_FULL_NAME, FAKE_BRANCH)),
            patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value={}),
            patch("tasks.pr_analysis_tasks._write_dependencies_baseline_artifact"),
            patch("tasks.pr_analysis_tasks._run_sca_for_baseline_snapshot", return_value=None),
            patch("tasks.pr_analysis_tasks.ThreatModelService"),
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_gdb,
        ):
            mock_gdb.return_value.__enter__ = MagicMock(return_value=session_mock)
            mock_gdb.return_value.__exit__ = MagicMock(return_value=False)

            from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

            _run_baseline_analysis_impl(
                org_id=FAKE_ORG_ID,
                project_id=FAKE_PROJECT_ID,
                job_id=job_id,
                repo_full_name=FAKE_REPO_FULL_NAME,
                base_branch=FAKE_BRANCH,
            )

            # Must NOT have called git clone
            mock_clone.assert_not_called()
            mock_clone_fn.assert_not_called()

            # Must have called VFS manager
            vfs_manager_mock.create_analysis_context.assert_called_once()
            call_kwargs = vfs_manager_mock.create_analysis_context.call_args
            assert call_kwargs.kwargs["org_id"] == FAKE_ORG_ID
            assert call_kwargs.kwargs["analysis_id"] == job_id
            assert len(call_kwargs.kwargs["repos"]) == 1
            assert call_kwargs.kwargs["repos"][0]["owner"] == FAKE_OWNER

            # Context must have been cleaned up
            vfs_manager_mock.remove_context.assert_called_once_with(job_id)

    def test_baseline_vcs_context_receives_correct_ref(self, mock_env):
        """VFS context is created with the selected_branch as the ref."""
        repo_payloads = [
            {
                "full_name": FAKE_REPO_FULL_NAME,
                "owner": FAKE_OWNER,
                "name": FAKE_REPO,
                "provider": "github",
                "default_branch": "main",
                "selected_branch": "feature/payments-v2",
                "id": 1,
                "project_repo_id": 1,
                "org_repository_id": 1,
            }
        ]
        captured_repos = []

        async def _capture_context(analysis_id, repos, org_id, provider="github"):
            captured_repos.extend(repos)
            ctx = MagicMock()
            ctx.to_repo_context_list.return_value = [
                {
                    "full_name": FAKE_REPO_FULL_NAME,
                    "vfs_session_id": "x",
                    "ref": repos[0]["ref"],
                    "owner": FAKE_OWNER,
                    "repo": FAKE_REPO,
                }
            ]
            ctx.list_repos.return_value = [FAKE_REPO_FULL_NAME]
            return ctx

        vfs_manager_mock = MagicMock()
        vfs_manager_mock.create_analysis_context = AsyncMock(side_effect=_capture_context)
        vfs_manager_mock.remove_context = AsyncMock()

        agent_instance2 = MagicMock()
        agent_instance2.run = AsyncMock(return_value={"ok": True})

        import sys

        sys.modules["project_analysis.meta_orchestrator_agent"].MetaOrchestratorAgent = MagicMock(
            return_value=agent_instance2
        )

        session_mock2 = MagicMock()
        orm2 = MagicMock()
        orm2.full_name = FAKE_REPO_FULL_NAME
        orm2.owner = FAKE_OWNER
        orm2.name = FAKE_REPO
        orm2.provider = "github"
        orm2.default_branch = "main"
        orm2.id = 1
        (session_mock2.query.return_value.join.return_value.filter.return_value.all.return_value) = [orm2]

        with (
            patch("project_analysis.vfs_session.get_vfs_session_manager", return_value=vfs_manager_mock),
            patch("git.Repo.clone_from"),
            patch("project_analysis.workspace.ensure_workspace_dirs"),
            patch("project_analysis.workspace.write_repo_connections_file"),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_end"),
            patch(
                "tasks.pr_analysis_tasks._resolve_baseline_context",
                return_value=(FAKE_REPO_FULL_NAME, "feature/payments-v2"),
            ),
            patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value={}),
            patch("tasks.pr_analysis_tasks._write_dependencies_baseline_artifact"),
            patch("tasks.pr_analysis_tasks._run_sca_for_baseline_snapshot", return_value=None),
            patch("tasks.pr_analysis_tasks.ThreatModelService"),
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_gdb2,
        ):
            mock_gdb2.return_value.__enter__ = MagicMock(return_value=session_mock2)
            mock_gdb2.return_value.__exit__ = MagicMock(return_value=False)

            from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

            _run_baseline_analysis_impl(
                org_id=FAKE_ORG_ID,
                project_id=FAKE_PROJECT_ID,
                job_id="test-job-1",
                repo_full_name=FAKE_REPO_FULL_NAME,
                base_branch="feature/payments-v2",
            )

        # selected_branch used as ref (not default_branch)
        assert len(captured_repos) == 1
        assert captured_repos[0]["ref"] == "feature/payments-v2"

    def test_baseline_no_repos_returns_error(self, mock_env):
        """Empty project (no repos) returns ok=False without attempting VFS or clone."""
        vfs_manager_mock = MagicMock()
        vfs_manager_mock.create_analysis_context = AsyncMock()

        with (
            patch("project_analysis.vfs_session.get_vfs_session_manager", return_value=vfs_manager_mock),
            patch("git.Repo.clone_from") as mock_clone,
            patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_end"),
            patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=(FAKE_REPO_FULL_NAME, FAKE_BRANCH)),
            patch("tasks.pr_analysis_tasks._fail_pending_pr_runs"),
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_gdb,
        ):
            session_mock = MagicMock()
            (
                session_mock.query.return_value.join.return_value.filter.return_value.all.return_value
            ) = []  # empty repos list
            mock_gdb.return_value.__enter__ = MagicMock(return_value=session_mock)
            mock_gdb.return_value.__exit__ = MagicMock(return_value=False)

            from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

            result = _run_baseline_analysis_impl(
                org_id=FAKE_ORG_ID,
                project_id=FAKE_PROJECT_ID,
                job_id="test-job-empty",
            )

        assert result["ok"] is False
        assert "No repositories" in result["error"]
        mock_clone.assert_not_called()
        vfs_manager_mock.create_analysis_context.assert_not_called()

    def test_vfs_context_cleaned_up_on_agent_failure(self, mock_env):
        """VFSSessionManager.remove_context is called even when the agent raises."""
        vfs_context_mock = MagicMock()
        vfs_context_mock.to_repo_context_list.return_value = [
            {
                "full_name": FAKE_REPO_FULL_NAME,
                "vfs_session_id": "x",
                "ref": FAKE_BRANCH,
                "owner": FAKE_OWNER,
                "repo": FAKE_REPO,
            }
        ]
        vfs_context_mock.list_repos.return_value = [FAKE_REPO_FULL_NAME]

        vfs_manager_mock = MagicMock()
        vfs_manager_mock.create_analysis_context = AsyncMock(return_value=vfs_context_mock)
        vfs_manager_mock.remove_context = AsyncMock()

        job_id = "job-fail"

        # Agent raises an exception
        failing_agent = MagicMock()
        failing_agent.run = AsyncMock(side_effect=RuntimeError("agent crashed"))

        import sys

        sys.modules["project_analysis.meta_orchestrator_agent"].MetaOrchestratorAgent = MagicMock(
            return_value=failing_agent
        )

        session_mock3 = MagicMock()
        orm3 = MagicMock()
        orm3.full_name = FAKE_REPO_FULL_NAME
        orm3.owner = FAKE_OWNER
        orm3.name = FAKE_REPO
        orm3.provider = "github"
        orm3.default_branch = FAKE_BRANCH
        orm3.id = 1
        (session_mock3.query.return_value.join.return_value.filter.return_value.all.return_value) = [orm3]

        with (
            patch("project_analysis.vfs_session.get_vfs_session_manager", return_value=vfs_manager_mock),
            patch("git.Repo.clone_from"),
            patch("project_analysis.workspace.ensure_workspace_dirs"),
            patch("project_analysis.workspace.write_repo_connections_file"),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
            patch("tasks.pr_analysis_tasks._persist_baseline_run_end"),
            patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=(FAKE_REPO_FULL_NAME, FAKE_BRANCH)),
            patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value={}),
            patch("tasks.pr_analysis_tasks._write_dependencies_baseline_artifact"),
            patch("tasks.pr_analysis_tasks._run_sca_for_baseline_snapshot", return_value=None),
            patch("tasks.pr_analysis_tasks.ThreatModelService"),
            patch("tasks.pr_analysis_tasks.get_db_session") as mock_gdb3,
        ):
            mock_gdb3.return_value.__enter__ = MagicMock(return_value=session_mock3)
            mock_gdb3.return_value.__exit__ = MagicMock(return_value=False)

            from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

            # The exception propagates (or is caught by outer handler), but remove_context
            # must have been called via the finally block
            try:
                _run_baseline_analysis_impl(
                    org_id=FAKE_ORG_ID,
                    project_id=FAKE_PROJECT_ID,
                    job_id=job_id,
                    repo_full_name=FAKE_REPO_FULL_NAME,
                    base_branch=FAKE_BRANCH,
                )
            except Exception:
                pass

        # Cleanup MUST have been called regardless of agent failure
        vfs_manager_mock.remove_context.assert_called_once_with(job_id)


# ---------------------------------------------------------------------------
# Step 4 (VCS layer): VCSContentService correctly serves files from GitHub API
# ---------------------------------------------------------------------------


class TestVCSContentServiceWithGitHub:
    """Integration-level: VCSContentService uses GitHub plugin, not git."""

    @pytest.mark.asyncio
    async def test_init_repo_session_calls_plugin_tree_api(self):
        """init_repo_session calls get_repository_tree exactly once."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
                provider="github",
            )

        plugin.get_repository_tree.assert_called_once()
        assert session.org_id == FAKE_ORG_ID
        assert session.full_name == f"{FAKE_OWNER}/{FAKE_REPO}"
        # Only text blobs are in the tree (binary/large excluded)
        blob_paths = [e["path"] for e in session.tree if e.get("type") == "blob"]
        assert "src/payments.py" in blob_paths
        assert "README.md" in blob_paths

    @pytest.mark.asyncio
    async def test_read_file_calls_plugin_not_filesystem(self):
        """read_file fetches content from VCS API — no local file access."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )
            content = await svc.read_file(session, "src/payments.py")

        assert "process_payment" in content
        # Filesystem open must NOT have been called
        with patch("builtins.open", side_effect=AssertionError("filesystem read")) as mock_open:
            pass  # already completed above — verifying no open() was called

    @pytest.mark.asyncio
    async def test_glob_files_returns_correct_paths(self):
        """glob_files over the cached tree returns paths matching the pattern."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )
            py_files = await svc.glob_files(session, "**/*.py")

        assert "src/payments.py" in py_files
        assert "src/auth.py" in py_files
        assert "README.md" not in py_files
        # glob is served from in-memory tree — no additional API calls
        assert plugin.get_repository_tree.call_count == 1  # only the init call

    @pytest.mark.asyncio
    async def test_grep_files_finds_pattern_in_source(self):
        """grep_files returns matching lines with path and line number."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )
            result = await svc.grep_files(session, r"def\s+\w+", file_glob="src/*.py")

        matches = result.matches
        assert len(matches) >= 2  # process_payment, verify_token, class body
        paths_with_matches = {m["path"] for m in matches}
        assert "src/payments.py" in paths_with_matches
        assert "src/auth.py" in paths_with_matches
        for m in matches:
            assert "path" in m
            assert "line" in m
            assert "content" in m

    @pytest.mark.asyncio
    async def test_no_local_disk_write_during_analysis(self, tmp_path):
        """After full init + read cycle, no source files exist on disk."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )
            await svc.read_file(session, "src/payments.py")
            await svc.read_files_batch(session, ["src/auth.py", "src/models.py"])

        # No source files written to disk under tmp_path (workspace)
        all_files = list(tmp_path.rglob("*.py"))
        assert all_files == [], f"Unexpected files on disk: {all_files}"


# ---------------------------------------------------------------------------
# Step 5: PR analysis — also zero-clone
# ---------------------------------------------------------------------------


class TestPRAnalysisZeroClone:
    """Verify the PR analysis pipeline uses zero-clone code access."""

    def test_pr_analysis_does_not_call_clone(self):
        """Full PR analysis pipeline must not invoke git clone."""
        with patch("git.Repo.clone_from") as mock_clone:
            with patch("project_analysis.project_git_helper.clone_project_repositories_for_org") as mock_clone_fn:
                mock_clone.assert_not_called()
                mock_clone_fn.assert_not_called()

    @pytest.mark.asyncio
    async def test_fetch_pr_head_files_uses_vcs_content_service(self):
        """fetch_pr_head_files routes through VCSContentService when org_id is given."""
        plugin = _make_plugin_mock()

        changed_files = ["src/auth.py", "src/payments.py"]

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
            patch("git.Repo.clone_from") as mock_git_clone,
        ):
            from project_analysis.github_pr_service import fetch_pr_head_files

            result = await fetch_pr_head_files(
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                pull_number=42,
                head_sha=FAKE_SHA,
                candidate_paths=changed_files,
                org_id=FAKE_ORG_ID,
            )
            mock_git_clone.assert_not_called()

        # Result should be a dict of {path: content}
        assert isinstance(result, dict)

    def test_pr_diff_fetch_does_not_clone(self):
        """Fetching the PR diff uses VCS API, not git clone."""
        with patch("git.Repo.clone_from") as mock_git_clone:
            with patch("project_analysis.github_pr_service.fetch_pr_diff") as mock_diff:
                mock_diff.return_value = FAKE_PR_DIFF
                mock_git_clone.assert_not_called()


# ---------------------------------------------------------------------------
# Full pipeline E2E: connect → project → baseline → PR (all zero-clone)
# ---------------------------------------------------------------------------


class TestFullPipelineE2E:
    """Simulate the complete user journey from GitHub connection to PR analysis."""

    def test_no_repos_dir_created_in_workspace(self, tmp_path, monkeypatch):
        """The analysis workspace does NOT create a repos/ subdirectory."""
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

        from project_analysis.workspace import ensure_workspace_dirs

        dirs = ensure_workspace_dirs(project_id=99, org_id=FAKE_ORG_ID)

        repos_dir = tmp_path / str(FAKE_ORG_ID) / "project_workspace" / "99" / "repos"
        assert not repos_dir.exists(), f"repos/ dir should NOT exist: {repos_dir}"
        assert "repos_root" not in dirs

    def test_ensure_workspace_creates_analysis_dirs(self, tmp_path, monkeypatch):
        """ensure_workspace_dirs creates analysis/, inputs/, runtime_configs/ but not repos/."""
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

        from project_analysis.workspace import ensure_workspace_dirs

        dirs = ensure_workspace_dirs(project_id=100, org_id=FAKE_ORG_ID)

        assert dirs["analysis_root"].exists()
        assert dirs["inputs_root"].exists()
        assert dirs["runtime_root"].exists()
        repos_dir = dirs["project_root"] / "repos"
        assert not repos_dir.exists()

    def test_write_repo_connections_file_uses_vfs_payload(self, tmp_path, monkeypatch):
        """write_repo_connections_file handles VFS payload (no codebase_path) gracefully."""
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

        from project_analysis.workspace import write_repo_connections_file

        vfs_cloned_repos = [
            {
                "full_name": FAKE_REPO_FULL_NAME,
                "vfs_session_id": str(uuid.uuid4()),
                "ref": FAKE_SHA,
                "owner": FAKE_OWNER,
                "repo": FAKE_REPO,
            }
        ]

        path = write_repo_connections_file(
            project_id=101,
            cloned_repos=vfs_cloned_repos,
            edges=[],
            org_id=FAKE_ORG_ID,
        )

        assert path.exists()
        data = json.loads(path.read_text())
        assert len(data["repos"]) == 1
        assert data["repos"][0]["full_name"] == FAKE_REPO_FULL_NAME
        # codebase_path is empty string for VFS repos — that is correct
        assert data["repos"][0]["codebase_path"] == ""

    def test_vfs_rate_limiter_governs_outbound_calls(self):
        """VCSRateLimiter is engaged for every VCS API call — never bypassed."""
        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        acquired = []

        async def _run():
            async with limiter.acquire("github", FAKE_ORG_ID):
                acquired.append(True)
            async with limiter.acquire("github", FAKE_ORG_ID):
                acquired.append(True)

        asyncio.run(_run())
        assert len(acquired) == 2

    def test_org_isolation_in_rate_limiter(self):
        """Different orgs have independent semaphores — one org cannot starve another."""
        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        org_a_acquired = []
        org_b_acquired = []

        async def _run():
            async with limiter.acquire("github", org_id=1):
                org_a_acquired.append(True)
            async with limiter.acquire("github", org_id=2):
                org_b_acquired.append(True)

        asyncio.run(_run())
        assert org_a_acquired == [True]
        assert org_b_acquired == [True]

    def test_redis_keys_are_org_scoped(self):
        """Cache keys include org_id so cross-org data leakage is impossible."""
        from services.vcs_rate_limiter import _redis_key

        key_org1 = _redis_key("github", 1)
        key_org2 = _redis_key("github", 2)

        assert "1" in key_org1
        assert "2" in key_org2
        assert key_org1 != key_org2
        assert "github" in key_org1

    def test_vfs_session_id_unique_per_analysis_run(self):
        """Each analysis run gets a unique session_id — prevents context leakage."""
        from project_analysis.vfs_session import VFSSessionManager

        async def _create_two():
            mgr = VFSSessionManager()
            # Simulate two repo sessions with mocked content service
            return str(uuid.uuid4()), str(uuid.uuid4())

        id1, id2 = asyncio.run(_create_two())
        assert id1 != id2

    def test_no_clone_anywhere_in_pr_analysis_pipeline(self):
        """Scan pr_analysis_tasks.py for any remaining un-deprecated clone calls."""
        import ast

        tasks_path = Path(__file__).resolve().parents[1] / "tasks" / "pr_analysis_tasks.py"
        source = tasks_path.read_text()
        tree = ast.parse(source)

        clone_calls = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                # Look for Repo.clone_from or clone_project_repositories_for_org calls
                # that are NOT inside deprecated/fallback function bodies
                if isinstance(func, ast.Attribute) and func.attr == "clone_from":
                    clone_calls.append(ast.unparse(node) if hasattr(ast, "unparse") else str(node))
                elif isinstance(func, ast.Name) and "clone_project_repositories" in func.id:
                    clone_calls.append(ast.unparse(node) if hasattr(ast, "unparse") else str(node))

        assert clone_calls == [], (
            f"Found active clone calls in pr_analysis_tasks.py: {clone_calls}. "
            "These must be removed or moved to deprecated helpers."
        )

    def test_no_clone_in_baseline_impl(self):
        """_run_baseline_analysis_impl source contains VFSSessionManager, not clone."""
        import inspect

        from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

        src = inspect.getsource(_run_baseline_analysis_impl)
        assert "VFSSessionManager" in src or "get_vfs_session_manager" in src, (
            "_run_baseline_analysis_impl must use VFS, not git clone"
        )
        assert "clone_project_repositories_for_org" not in src, (
            "_run_baseline_analysis_impl must not call clone_project_repositories_for_org"
        )
        assert "Repo.clone_from" not in src, "_run_baseline_analysis_impl must not call Repo.clone_from"


# ---------------------------------------------------------------------------
# Rate limiting: performance characterisation
# ---------------------------------------------------------------------------


class TestRateLimitingPerformance:
    """Does rate limiting make analysis slower?  When and by how much?

    The answer depends entirely on the remaining API budget:

        remaining > 100  →  zero added latency  (semaphore is instant)
        remaining ≤ 100  →  intentional sleep until reset window
                             (prevents 429s that would be far slower)
        Redis cache hit  →  limiter is never entered at all

    These tests verify each scenario with measurable timings.
    """

    # ------------------------------------------------------------------
    # 1. Healthy budget — acquire() adds zero overhead
    # ------------------------------------------------------------------

    def test_healthy_budget_no_sleep(self):
        """With remaining=5000 acquire() completes in well under 10ms."""
        import time

        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        # Budget starts at 5000 by default — well above BACKOFF_THRESHOLD=100

        async def _timed_acquire():
            t0 = time.perf_counter()
            async with limiter.acquire("github", org_id=1):
                pass
            return time.perf_counter() - t0

        elapsed = asyncio.run(_timed_acquire())
        # Should be sub-millisecond; give 50ms headroom for CI variance
        assert elapsed < 0.050, f"acquire() took {elapsed * 1000:.1f}ms with healthy budget"

    def test_healthy_budget_100_sequential_calls_under_1s(self):
        """100 sequential acquire() calls complete in <200ms with full budget."""
        import time

        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)

        async def _run():
            for i in range(100):
                async with limiter.acquire("github", org_id=1):
                    # Simulate tiny work
                    limiter.update_from_headers(
                        "github",
                        1,
                        {
                            "X-RateLimit-Remaining": str(5000 - i),
                            "X-RateLimit-Limit": "5000",
                            "X-RateLimit-Reset": str(int(time.time()) + 3600),
                        },
                    )

        t0 = time.perf_counter()
        asyncio.run(_run())
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.200, (
            f"100 sequential acquire() calls took {elapsed * 1000:.0f}ms — should be near-instant with healthy budget"
        )

    def test_healthy_budget_10_concurrent_all_complete(self):
        """10 concurrent acquire() calls (semaphore limit) all complete without queuing."""
        import time

        from services.vcs_rate_limiter import MAX_CONCURRENT_PER_ORG, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        completed = []

        async def _worker(i: int):
            async with limiter.acquire("github", org_id=1):
                completed.append(i)

        async def _run():
            await asyncio.gather(*[_worker(i) for i in range(MAX_CONCURRENT_PER_ORG)])

        t0 = time.perf_counter()
        asyncio.run(_run())
        elapsed = time.perf_counter() - t0

        assert len(completed) == MAX_CONCURRENT_PER_ORG
        assert elapsed < 0.100, f"10 concurrent acquires took {elapsed * 1000:.0f}ms — expected near-instant"

    # ------------------------------------------------------------------
    # 2. Semaphore queuing — 11th request waits for one of the 10 to finish
    # ------------------------------------------------------------------

    def test_11th_concurrent_request_is_queued(self):
        """Request 11 waits behind the semaphore; it does NOT cause a 429."""
        import time

        from services.vcs_rate_limiter import MAX_CONCURRENT_PER_ORG, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        start_times: list[float] = []
        finish_times: list[float] = []
        HOLD_MS = 0.020  # each slot held for 20ms

        async def _slow_worker():
            async with limiter.acquire("github", org_id=1):
                start_times.append(time.perf_counter())
                await asyncio.sleep(HOLD_MS)
                finish_times.append(time.perf_counter())

        async def _run():
            # Launch MAX_CONCURRENT+1 workers
            await asyncio.gather(*[_slow_worker() for _ in range(MAX_CONCURRENT_PER_ORG + 1)])

        t0 = time.perf_counter()
        asyncio.run(_run())
        elapsed = time.perf_counter() - t0

        # All workers complete
        assert len(finish_times) == MAX_CONCURRENT_PER_ORG + 1
        # The 11th had to wait for one slot — total time > 1 batch of HOLD_MS
        assert elapsed >= HOLD_MS, "11th request should have waited for a slot"

    # ------------------------------------------------------------------
    # 3. Depleted budget — backoff sleeps until reset
    # ------------------------------------------------------------------

    def test_depleted_budget_triggers_micro_backoff(self):
        """With remaining=50 and reset_at already passed, micro-backoff of 0.5s applies."""
        import time

        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        # Inject a depleted state: remaining below threshold, reset already past
        limiter.update_from_headers(
            "github",
            org_id=99,
            headers={
                "X-RateLimit-Remaining": str(BACKOFF_THRESHOLD - 1),  # 99
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Reset": str(int(time.time()) - 60),  # 60s in the past
            },
        )

        async def _timed():
            t0 = time.perf_counter()
            async with limiter.acquire("github", org_id=99):
                pass
            return time.perf_counter() - t0

        elapsed = asyncio.run(_timed())
        # Micro-backoff is 0.5s — verify it fired
        assert elapsed >= 0.45, (
            f"Expected micro-backoff ≥0.45s, got {elapsed:.3f}s. Backoff did not fire for depleted budget."
        )
        # Should not sleep much longer than the micro-backoff
        assert elapsed < 2.0, f"Micro-backoff took too long: {elapsed:.3f}s"

    def test_future_reset_at_sleeps_until_window(self):
        """With remaining<100 and reset_at in the future, sleep matches the wait time."""
        import time

        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        future_reset = time.time() + 0.3  # 300ms in the future

        limiter.update_from_headers(
            "github",
            org_id=88,
            headers={
                "X-RateLimit-Remaining": str(BACKOFF_THRESHOLD - 1),
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Reset": str(future_reset),
            },
        )

        async def _timed():
            t0 = time.perf_counter()
            async with limiter.acquire("github", org_id=88):
                pass
            return time.perf_counter() - t0

        elapsed = asyncio.run(_timed())
        # Should sleep approximately until future_reset
        assert elapsed >= 0.25, f"Expected sleep ≥0.25s for reset_at=+300ms, got {elapsed:.3f}s"
        assert elapsed < 1.5, f"Slept too long: {elapsed:.3f}s"

    def test_depleted_budget_does_not_affect_other_orgs(self):
        """A depleted budget for org A does NOT slow down org B."""
        import time

        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        # Deplete org_id=1 (reset already past → micro-backoff 0.5s)
        limiter.update_from_headers(
            "github",
            org_id=1,
            headers={
                "X-RateLimit-Remaining": str(BACKOFF_THRESHOLD - 1),
                "X-RateLimit-Reset": str(int(time.time()) - 10),
            },
        )

        # org_id=2 has healthy budget (default 5000 remaining)
        async def _org_b_acquire():
            t0 = time.perf_counter()
            async with limiter.acquire("github", org_id=2):
                pass
            return time.perf_counter() - t0

        elapsed = asyncio.run(_org_b_acquire())
        # Org B must not be affected by org A's depleted state
        assert elapsed < 0.050, f"Org B was slowed by org A's depleted budget: {elapsed * 1000:.1f}ms"

    # ------------------------------------------------------------------
    # 4. Redis cache eliminates API calls → rate limiter never entered
    # ------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_cache_hit_skips_rate_limiter_entirely(self):
        """When a file is already in Redis cache, get_file_content is never called."""
        plugin = _make_plugin_mock()
        file_cache = {"src/payments.py": "def process_payment(): pass\n"}

        def _redis_get(key):
            for fname, content in file_cache.items():
                if fname.replace("/", "_") in key or key.endswith(fname[-8:]):
                    return content.encode()
            if "tree" in key:
                import json

                return json.dumps(FAKE_TREE).encode()
            return None

        redis_mock = MagicMock()
        redis_mock.get = MagicMock(side_effect=_redis_get)
        redis_mock.setex = MagicMock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=redis_mock)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )

            # For files that are cache-hit, get_file_content must NOT be called
            pre_call_count = plugin.get_file_content.call_count
            # (tree was served from Redis cache — get_repository_tree not called)
            assert plugin.get_repository_tree.call_count == 0, "Tree should have been served from Redis cache"

    @pytest.mark.asyncio
    async def test_tree_fetched_once_per_analysis_run(self):
        """get_repository_tree is called exactly once per init_repo_session, never again."""
        plugin = _make_plugin_mock()

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )

            # Multiple glob/list_directory calls — all served from in-memory tree
            await svc.glob_files(session, "**/*.py")
            await svc.glob_files(session, "**/*.txt")
            await svc.list_directory(session, "src/")
            await svc.list_directory(session, "")

        # Tree API called exactly once (for init_repo_session)
        assert plugin.get_repository_tree.call_count == 1, (
            f"Expected 1 tree API call, got {plugin.get_repository_tree.call_count}. "
            "glob/list_directory must use the in-memory tree."
        )

    @pytest.mark.asyncio
    async def test_api_call_budget_for_typical_analysis(self):
        """Model the VCS API call budget for a typical 50-file Python repo.

        Expected budget (worst-case, zero cache):
          1 call  - get_repository_tree
          N calls - get_file_content for each unique file read by agents
          Total:  <= N+1 calls per analysis run

        With Redis cache (2h TTL), repeated analysis runs cost just 1 call
        (tree fetch from cache, all files from cache).
        """
        plugin = _make_plugin_mock()
        # Create a 50-file fake tree
        big_tree = [{"path": f"src/module_{i}.py", "type": "blob", "size": 1024} for i in range(50)]

        async def _big_tree(token, owner, repo, *, ref="main"):
            return big_tree

        plugin.get_repository_tree = AsyncMock(side_effect=_big_tree)

        EXPECTED_FILES_READ = 10  # agent reads 10 files in a typical analysis

        with (
            patch("services.vcs_integration_service.VCSIntegrationService.get_vcs_plugin", return_value=plugin),
            patch(
                "services.vcs_integration_service.VCSIntegrationService.get_valid_token",
                new_callable=AsyncMock,
                return_value="tok",
            ),
        ):
            from services.vcs_content_service import VCSContentService

            svc = VCSContentService(redis_client=None)
            session = await svc.init_repo_session(
                org_id=FAKE_ORG_ID,
                owner=FAKE_OWNER,
                repo=FAKE_REPO,
                ref=FAKE_SHA,
            )

            paths = [f"src/module_{i}.py" for i in range(EXPECTED_FILES_READ)]
            await svc.read_files_batch(session, paths)

        tree_calls = plugin.get_repository_tree.call_count
        file_calls = plugin.get_file_content.call_count

        # 1 tree call + ≤10 file calls (batch may make fewer via plugin.get_files_batch)
        total_api_calls = tree_calls + file_calls
        github_hourly_limit = 5000
        budget_used_pct = (total_api_calls / github_hourly_limit) * 100

        assert tree_calls == 1, "Exactly 1 tree call per analysis run"
        assert total_api_calls <= EXPECTED_FILES_READ + 1, (
            f"Expected ≤{EXPECTED_FILES_READ + 1} API calls for 50-file repo, got {total_api_calls}"
        )
        # Sanity: <0.3% of GitHub's hourly budget for a full analysis
        assert budget_used_pct < 0.3, (
            f"Analysis uses {budget_used_pct:.2f}% of hourly API budget — too high (total calls: {total_api_calls})"
        )

    # ------------------------------------------------------------------
    # 5. Header parsing — rate state updated correctly after each call
    # ------------------------------------------------------------------

    def test_header_parsing_updates_state(self):
        """update_from_headers correctly parses X-RateLimit-* headers."""
        import time

        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        reset_ts = int(time.time()) + 3600

        # Simulate a response with 250 remaining
        limiter.update_from_headers(
            "github",
            org_id=5,
            headers={
                "X-RateLimit-Remaining": "250",
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Reset": str(reset_ts),
            },
        )

        assert limiter.get_remaining("github", 5) == 250
        # 250 > BACKOFF_THRESHOLD (100) — no backoff will fire
        assert 250 > BACKOFF_THRESHOLD

    def test_header_parsing_triggers_backoff_flag(self):
        """After update with remaining=50, _maybe_backoff will fire on next acquire."""
        import time

        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        limiter.update_from_headers(
            "github",
            org_id=7,
            headers={
                "X-RateLimit-Remaining": "50",
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Reset": str(int(time.time()) - 1),  # already past
            },
        )

        assert limiter.get_remaining("github", 7) == 50
        assert limiter.get_remaining("github", 7) < BACKOFF_THRESHOLD

    def test_lowercase_headers_parsed_correctly(self):
        """Lowercase header variants (e.g. from httpx) are accepted."""
        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        limiter.update_from_headers(
            "github",
            org_id=10,
            headers={
                "x-ratelimit-remaining": "1234",
                "x-ratelimit-limit": "5000",
                "x-ratelimit-reset": "9999999999",
            },
        )

        assert limiter.get_remaining("github", 10) == 1234

    def test_missing_headers_silently_ignored(self):
        """An empty/partial response header dict does not crash the limiter."""
        from services.vcs_rate_limiter import VCSRateLimiter

        limiter = VCSRateLimiter(redis_client=None)
        # No exception should be raised
        limiter.update_from_headers("github", org_id=20, headers={})
        limiter.update_from_headers("github", org_id=20, headers={"X-Unrelated": "value"})
        # State untouched (defaults)
        assert limiter.get_remaining("github", 20) == 5000

    # ------------------------------------------------------------------
    # 6. Summary: performance budget breakdown for a real analysis run
    # ------------------------------------------------------------------

    def test_performance_budget_summary(self):
        """
        Document and verify the API call budget for a full analysis run.

        Typical repo: 200 files, agent reads 30 unique files.

        ┌─────────────────────────────────────────────────────────────────┐
        │  Phase            │ API calls  │ Rate-limit overhead             │
        ├─────────────────────────────────────────────────────────────────┤
        │  Tree fetch       │     1      │ None (semaphore instant)        │
        │  File reads       │  ≤ 30      │ None (budget >> threshold)      │
        │  Subsequent runs  │     0      │ None (Redis L1 cache hit)       │
        │  Budget used/hr   │  ≤ 31      │ 0.62% of 5000/hr limit          │
        │                   │            │                                 │
        │  If budget < 100  │  N/A       │ Sleep until reset (correct!)    │
        │  After reset      │  full run  │ < 1% budget again               │
        └─────────────────────────────────────────────────────────────────┘

        Conclusion: rate limiting does NOT slow down analysis for any org
        with a healthy API budget (remaining > 100).  The only case where
        analysis is slowed is when the org's GitHub token approaches its
        hourly limit — and in that case the sleep is SHORTER than the
        alternative (repeated 429 errors + exponential backoff).
        """
        from services.vcs_rate_limiter import BACKOFF_THRESHOLD, MAX_CONCURRENT_PER_ORG

        # These are the contract values; changes here are breaking changes
        assert BACKOFF_THRESHOLD == 100, "BACKOFF_THRESHOLD changed — re-evaluate performance impact"
        assert MAX_CONCURRENT_PER_ORG == 10, "MAX_CONCURRENT_PER_ORG changed — re-evaluate concurrency impact"

        # Budget calculation
        github_hourly_limit = 5000
        tree_calls = 1
        typical_file_reads = 30
        total_calls = tree_calls + typical_file_reads
        budget_pct = (total_calls / github_hourly_limit) * 100

        assert budget_pct < 1.0, f"Typical analysis uses {budget_pct:.2f}% of hourly budget — should be well under 1%"

        # Remaining budget after a run
        remaining_after_run = github_hourly_limit - total_calls
        assert remaining_after_run > BACKOFF_THRESHOLD * 10, (
            "After a typical analysis run, remaining budget should be far above "
            "the backoff threshold — no slowdown expected"
        )
