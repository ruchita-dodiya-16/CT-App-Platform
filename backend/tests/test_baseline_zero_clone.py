"""
Phase 4a zero-clone baseline tests.

Verifies that _run_baseline_analysis_impl:
  1. Never calls git clone / clone_project_repositories_for_org
  2. Uses get_vfs_session_manager().create_analysis_context (not VFSSessionManager())
  3. Registers and unregisters the VFS context around the agent run
  4. Passes vfs_session_id-shaped repo list (no codebase_path) to MetaOrchestratorAgent
  5. Handles every error path: no repos, VFS init failure, agent failure, cleanup failure
  6. Correctly selects provider and ref for each repo
"""

from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

# ---------------------------------------------------------------------------
# Module stub builders
# ---------------------------------------------------------------------------


def _make_fake_celery():
    fake = MagicMock()
    fake.task = lambda **kw: lambda fn: fn
    return fake


def _make_fake_vfs_session_module():
    """Build a stub for project_analysis.vfs_session.

    Exposes:
        get_vfs_session_manager()  → the manager mock  (matches real implementation)
        VFSSessionManager          → class mock (kept for compat checks)
        _default_ctx               → the VFSAnalysisContext mock
        _default_mgr               → the VFSSessionManager instance mock
    """
    mod = MagicMock()

    ctx = MagicMock()
    ctx.analysis_id = "analysis-test-123"
    ctx.sessions = {"testorg/testrepo": MagicMock(session_id="sid-abc")}
    ctx.list_repos.return_value = ["testorg/testrepo"]
    ctx.to_repo_context_list.return_value = [
        {
            "full_name": "testorg/testrepo",
            "vfs_session_id": "test-session-123",
            "ref": "abc123def456",
            "owner": "testorg",
            "repo": "testrepo",
        }
    ]

    mgr = MagicMock()
    mgr.create_analysis_context = AsyncMock(return_value=ctx)
    mgr.cleanup_context = MagicMock()

    # Real code uses: from project_analysis.vfs_session import get_vfs_session_manager
    mod.get_vfs_session_manager = MagicMock(return_value=mgr)
    # Keep VFSSessionManager for any compat checks
    mod.VFSSessionManager = MagicMock(return_value=mgr)
    mod._default_ctx = ctx
    mod._default_mgr = mgr
    return mod


def _make_fake_vfs_tools_module():
    mod = MagicMock()
    mod.register_vfs_context = MagicMock()
    mod.unregister_vfs_context = MagicMock()
    return mod


def _base_stubs():
    return {
        "celery_app": MagicMock(celery=_make_fake_celery()),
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
                create_initial_baseline=MagicMock(return_value=1),
                get_current_baseline=MagicMock(return_value=None),
            )
        ),
        "project_analysis.workspace": MagicMock(
            ensure_workspace_dirs=MagicMock(return_value={}),
            write_repo_connections_file=MagicMock(),
            analysis_root=MagicMock(return_value=MagicMock()),
            repos_root=MagicMock(return_value=MagicMock()),
        ),
        "project_analysis.vfs_session": _make_fake_vfs_session_module(),
        "project_analysis.vfs_tools": _make_fake_vfs_tools_module(),
        "services.vcs_content_service": MagicMock(get_vcs_content_service=MagicMock()),
        "project_analysis.meta_orchestrator_agent": MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=MagicMock(run=AsyncMock(return_value={})))
        ),
        # Keep stub for clone helper to verify it is NEVER called
        "project_analysis.project_git_helper": MagicMock(clone_project_repositories_for_org=AsyncMock(return_value=[])),
    }


def _load_mod(extra_stubs: dict | None = None):
    stubs = _base_stubs()
    if extra_stubs:
        stubs.update(extra_stubs)
    for key in list(sys.modules.keys()):
        if key in ("tasks.pr_analysis_tasks",) or key.startswith("tasks.pr_analysis_tasks."):
            del sys.modules[key]
    with patch.dict("sys.modules", stubs):
        import tasks.pr_analysis_tasks as mod

        importlib.reload(mod)
        return mod, stubs


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_repos():
    r1 = MagicMock()
    r1.full_name = "testorg/backend"
    r1.owner = "testorg"
    r1.name = "backend"
    r1.provider = "github"
    r1.default_branch = "main"
    r1.id = 10

    r2 = MagicMock()
    r2.full_name = "testorg/frontend"
    r2.owner = "testorg"
    r2.name = "frontend"
    r2.provider = "github"
    r2.default_branch = "develop"
    r2.id = 11

    return [r1, r2]


@pytest.fixture
def single_repo():
    r = MagicMock()
    r.full_name = "solo/repo"
    r.owner = "solo"
    r.name = "repo"
    r.provider = "github"
    r.default_branch = "main"
    r.id = 99
    return [r]


def _make_db_session_ctx(repos):
    qm = MagicMock()
    qm.join.return_value = qm
    qm.filter.return_value = qm
    qm.all.return_value = repos
    qm.first.return_value = None

    sm = MagicMock()
    sm.query.return_value = qm
    sm.get.return_value = None

    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=sm)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx, sm


def _good_artifacts():
    return {
        "architecture_mermaid": "flowchart TD\n  A-->B",
        "threat_model": {"findings": [{"id": "T1"}]},
        "validated_threat_model": {"findings": [{"id": "T1", "verified": True}]},
    }


def _run_impl(
    mod,
    stubs,
    repos,
    *,
    project_id=1,
    org_id=1,
    job_id="job-test",
    repo_full_name="testorg/backend",
    base_branch="main",
    artifacts=None,
    sca=None,
):
    """Helper: wire DB + common patches then call _run_baseline_analysis_impl.

    Patches mod.get_db_session directly (not database.db.get_db_session) so
    the already-imported reference inside pr_analysis_tasks is overridden.
    """
    db_ctx, _ = _make_db_session_ctx(repos)
    with (
        patch.dict("sys.modules", stubs),
        patch.object(mod, "get_db_session", return_value=db_ctx),
        patch.object(mod, "_resolve_baseline_context", return_value=(repo_full_name, base_branch)),
        patch.object(mod, "_persist_baseline_run_start", return_value=1),
        patch.object(mod, "_persist_baseline_run_end"),
        patch.object(mod, "_fail_pending_pr_runs"),
        patch.object(mod, "_load_baseline_artifacts", return_value=artifacts or _good_artifacts()),
        patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=sca),
        patch.object(mod, "_write_dependencies_baseline_artifact"),
    ):
        return mod._run_baseline_analysis_impl(
            org_id=org_id,
            project_id=project_id,
            job_id=job_id,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
        )


# ===========================================================================
# 1. No git clone is ever called
# ===========================================================================


class TestNoGitClone:
    def test_clone_from_never_called(self, fake_repos):
        """git.Repo.clone_from must NEVER be invoked in the zero-clone path."""
        mod, stubs = _load_mod()
        with patch("git.Repo.clone_from") as mock_clone:
            _run_impl(mod, stubs, fake_repos)
        mock_clone.assert_not_called()

    def test_clone_project_repositories_never_called(self, fake_repos):
        """clone_project_repositories_for_org must not be called."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        git_helper = stubs["project_analysis.project_git_helper"]
        git_helper.clone_project_repositories_for_org.assert_not_called()

    def test_result_ok(self, fake_repos):
        """Happy path must return {"ok": True}."""
        mod, stubs = _load_mod()
        result = _run_impl(mod, stubs, fake_repos)
        assert result.get("ok") is True


# ===========================================================================
# 2. VFS session manager is used (not constructor, singleton getter)
# ===========================================================================


class TestVfsSessionManagerUsed:
    def test_get_vfs_session_manager_called(self, fake_repos):
        """Implementation uses get_vfs_session_manager() singleton, not VFSSessionManager()."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        vfs_mod = stubs["project_analysis.vfs_session"]
        vfs_mod.get_vfs_session_manager.assert_called()

    def test_create_analysis_context_called_once(self, fake_repos):
        """create_analysis_context is called exactly once per baseline run."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        mgr.create_analysis_context.assert_called_once()

    def test_create_analysis_context_receives_correct_job_id(self, fake_repos):
        """analysis_id passed to create_analysis_context must equal job_id."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos, job_id="my-unique-job-777")
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        analysis_id = call_kwargs.kwargs.get("analysis_id") or call_kwargs.args[0]
        assert analysis_id == "my-unique-job-777"

    def test_create_analysis_context_receives_org_id(self, fake_repos):
        """org_id is forwarded to create_analysis_context."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos, org_id=42)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        org_id_arg = call_kwargs.kwargs.get("org_id")
        assert org_id_arg == 42


# ===========================================================================
# 3. VCS repos list passed to create_analysis_context
# ===========================================================================


class TestVcsReposList:
    def test_all_repos_included_in_vcs_list(self, fake_repos):
        """Every repo in the project is registered in the VFS context."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        assert len(repos_arg) == len(fake_repos)

    def test_vcs_repo_has_owner_repo_ref_fields(self, fake_repos):
        """Each entry passed to create_analysis_context has owner, repo, ref."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        for entry in repos_arg:
            assert "owner" in entry, f"missing owner: {entry}"
            assert "repo" in entry, f"missing repo: {entry}"
            assert "ref" in entry, f"missing ref: {entry}"

    def test_vcs_repo_no_codebase_path(self, fake_repos):
        """codebase_path must NOT appear in the VCS repos list passed to VFS."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, fake_repos)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        for entry in repos_arg:
            assert "codebase_path" not in entry, f"codebase_path must not appear: {entry}"

    def test_ref_uses_selected_branch_when_available(self):
        """When repo's selected_branch != default_branch, selected_branch is used as ref."""
        r = MagicMock()
        r.full_name = "org/main-repo"
        r.owner = "org"
        r.name = "main-repo"
        r.provider = "github"
        r.default_branch = "main"
        r.id = 1

        # DB gives repo with custom selected_branch via payload (simulated through
        # default_branch=main but the task uses selected_branch from repo_payloads)
        # In _run_baseline_analysis_impl selected_branch comes from:
        #   "selected_branch": (base_branch if base_branch and r.full_name == repo_full_name
        #                       else (r.default_branch or "main"))
        # So if we pass base_branch="feature-x" and repo_full_name matches, ref = "feature-x"
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx([r])
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("org/main-repo", "feature-x")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="j",
                repo_full_name="org/main-repo",
                base_branch="feature-x",
            )

        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        primary = next(e for e in repos_arg if e["repo"] == "main-repo")
        assert primary["ref"] == "feature-x"

    def test_non_primary_repos_use_default_branch(self, fake_repos):
        """Repos that are NOT the primary repo use their default_branch as ref."""
        # fake_repos[1] is "testorg/frontend" (default_branch="develop"), not primary
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx(fake_repos)
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("testorg/backend", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="j",
                repo_full_name="testorg/backend",
                base_branch="main",
            )

        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        frontend = next(e for e in repos_arg if e["repo"] == "frontend")
        assert frontend["ref"] == "develop"


# ===========================================================================
# 4. Provider detection
# ===========================================================================


class TestProviderDetection:
    def test_provider_from_primary_repo(self):
        """Provider is taken from the primary repo (the one matching repo_full_name)."""
        r1 = MagicMock()
        r1.full_name = "org/service"
        r1.owner = "org"
        r1.name = "service"
        r1.provider = "azure_devops"
        r1.default_branch = "main"
        r1.id = 1

        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx([r1])
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("org/service", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="j",
                repo_full_name="org/service",
                base_branch="main",
            )

        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        provider_arg = call_kwargs.kwargs.get("provider")
        assert provider_arg == "azure_devops"

    def test_provider_falls_back_to_github_when_missing(self):
        """When repo.provider is None/empty, provider falls back to 'github'."""
        r = MagicMock()
        r.full_name = "x/y"
        r.owner = "x"
        r.name = "y"
        r.provider = None
        r.default_branch = "main"
        r.id = 1

        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx([r])
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("x/y", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="j",
                repo_full_name="x/y",
                base_branch="main",
            )

        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        provider_arg = call_kwargs.kwargs.get("provider")
        assert provider_arg == "github"

    def test_provider_from_first_repo_when_no_primary_match(self, fake_repos):
        """If repo_full_name doesn't match any repo, provider comes from first repo."""
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx(fake_repos)
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("nonexistent/repo", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="j",
                repo_full_name="nonexistent/repo",
                base_branch="main",
            )

        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        provider_arg = call_kwargs.kwargs.get("provider")
        # fake_repos[0].provider == "github"
        assert provider_arg == "github"


# ===========================================================================
# 5. VFS context registration / cleanup
# ===========================================================================


class TestVfsContextLifecycle:
    def test_register_called_with_project_id_and_context(self, fake_repos):
        """register_vfs_context(project_id, vfs_context) is called before the agent."""
        mod, stubs = _load_mod()
        vfs_ctx = stubs["project_analysis.vfs_session"]._default_ctx
        tools_mod = stubs["project_analysis.vfs_tools"]

        _run_impl(mod, stubs, fake_repos, project_id=7)

        tools_mod.register_vfs_context.assert_called()
        call_args = tools_mod.register_vfs_context.call_args
        project_id_arg = call_args.args[0] if call_args.args else call_args.kwargs.get("project_id")
        assert project_id_arg == 7

    def test_unregister_called_after_agent(self, fake_repos):
        """unregister_vfs_context(project_id) is called after agent completes."""
        mod, stubs = _load_mod()
        tools_mod = stubs["project_analysis.vfs_tools"]

        _run_impl(mod, stubs, fake_repos, project_id=7)

        tools_mod.unregister_vfs_context.assert_called()
        call_args = tools_mod.unregister_vfs_context.call_args
        project_id_arg = call_args.args[0] if call_args.args else call_args.kwargs.get("project_id")
        assert project_id_arg == 7

    def test_cleanup_context_called_with_job_id(self, fake_repos):
        """vfs_manager.cleanup_context(job_id) is called in the finally block."""
        mod, stubs = _load_mod()
        mgr = stubs["project_analysis.vfs_session"]._default_mgr

        _run_impl(mod, stubs, fake_repos, job_id="cleanup-test-job")

        mgr.cleanup_context.assert_called()
        call_args = mgr.cleanup_context.call_args
        job_id_arg = call_args.args[0] if call_args.args else list(call_args.kwargs.values())[0]
        assert job_id_arg == "cleanup-test-job"

    def test_register_before_agent_run(self, fake_repos):
        """register_vfs_context is called BEFORE MetaOrchestratorAgent.run."""
        mod, stubs = _load_mod()
        tools_mod = stubs["project_analysis.vfs_tools"]
        call_order = []

        tools_mod.register_vfs_context.side_effect = lambda *a, **kw: call_order.append("register")
        agent_mock = MagicMock()

        async def _agent_run(*a, **kw):
            call_order.append("agent")
            return {}

        agent_mock.run = _agent_run
        stubs["project_analysis.meta_orchestrator_agent"] = MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=agent_mock)
        )

        _run_impl(mod, stubs, fake_repos)

        assert "register" in call_order
        assert "agent" in call_order
        assert call_order.index("register") < call_order.index("agent"), (
            "register_vfs_context must be called before the agent runs"
        )

    def test_unregister_after_agent_run(self, fake_repos):
        """unregister_vfs_context is called AFTER MetaOrchestratorAgent.run."""
        mod, stubs = _load_mod()
        tools_mod = stubs["project_analysis.vfs_tools"]
        call_order = []

        tools_mod.unregister_vfs_context.side_effect = lambda *a, **kw: call_order.append("unregister")
        agent_mock = MagicMock()

        async def _agent_run(*a, **kw):
            call_order.append("agent")
            return {}

        agent_mock.run = _agent_run
        stubs["project_analysis.meta_orchestrator_agent"] = MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=agent_mock)
        )

        _run_impl(mod, stubs, fake_repos)

        assert call_order.index("agent") < call_order.index("unregister"), (
            "unregister_vfs_context must be called after the agent runs"
        )


# ===========================================================================
# 6. MetaOrchestratorAgent receives VFS-shaped repo context
# ===========================================================================


class TestOrchestratorReceivesVfsContext:
    def test_cloned_repos_has_vfs_session_id(self, fake_repos):
        """MetaOrchestratorAgent.run receives list with vfs_session_id entries."""
        mod, stubs = _load_mod()
        captured = []

        async def _capture_run(*a, **kw):
            captured.extend(kw.get("cloned_repos") or (a[1] if len(a) > 1 else []))
            return {}

        agent = MagicMock()
        agent.run = _capture_run
        stubs["project_analysis.meta_orchestrator_agent"] = MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=agent)
        )

        _run_impl(mod, stubs, fake_repos)

        assert len(captured) >= 1
        for entry in captured:
            assert "vfs_session_id" in entry, f"vfs_session_id missing: {entry}"

    def test_cloned_repos_has_no_codebase_path(self, fake_repos):
        """MetaOrchestratorAgent.run must NOT receive codebase_path entries."""
        mod, stubs = _load_mod()
        captured = []

        async def _capture_run(*a, **kw):
            captured.extend(kw.get("cloned_repos") or (a[1] if len(a) > 1 else []))
            return {}

        agent = MagicMock()
        agent.run = _capture_run
        stubs["project_analysis.meta_orchestrator_agent"] = MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=agent)
        )

        _run_impl(mod, stubs, fake_repos)

        for entry in captured:
            assert "codebase_path" not in entry, f"codebase_path must not appear: {entry}"

    def test_write_repo_connections_uses_vfs_list(self, fake_repos):
        """write_repo_connections_file is called with the VFS context list."""
        mod, stubs = _load_mod()
        workspace_mod = stubs["project_analysis.workspace"]

        _run_impl(mod, stubs, fake_repos)

        workspace_mod.write_repo_connections_file.assert_called()
        call_args = workspace_mod.write_repo_connections_file.call_args
        repos_passed = call_args.args[1] if len(call_args.args) > 1 else None
        if repos_passed:
            for entry in repos_passed:
                assert "vfs_session_id" in entry or "full_name" in entry


# ===========================================================================
# 7. Error path: no repositories
# ===========================================================================


class TestNoRepos:
    def test_no_repos_returns_error(self):
        """When project has no repos, return early with ok=False."""
        mod, stubs = _load_mod()
        result = _run_impl(mod, stubs, repos=[])
        assert result == {"ok": False, "error": "No repositories"}

    def test_no_repos_vfs_not_called(self):
        """VFS session must not be created when there are no repos."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, repos=[])
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        mgr.create_analysis_context.assert_not_called()

    def test_no_repos_persist_end_called(self):
        """_persist_baseline_run_end is called with success=False when no repos."""
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx([])
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("x/y", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=5),
            patch.object(mod, "_persist_baseline_run_end") as mock_end,
            patch.object(mod, "_fail_pending_pr_runs"),
        ):
            mod._run_baseline_analysis_impl(org_id=1, project_id=1, job_id="j")
        mock_end.assert_called()
        end_kwargs = mock_end.call_args
        assert end_kwargs.kwargs.get("success") is False or (len(end_kwargs.args) > 1 and end_kwargs.args[1] is False)

    def test_no_repos_fail_pending_pr_runs_called(self):
        """_fail_pending_pr_runs is called when no repos."""
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx([])
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("x/y", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs") as mock_fail,
        ):
            mod._run_baseline_analysis_impl(org_id=1, project_id=1, job_id="j")
        mock_fail.assert_called()


# ===========================================================================
# 8. Error path: VFS init failure
# ===========================================================================


class TestVfsInitFailure:
    def _stubs_with_failing_vfs(self, exc):
        stubs = _base_stubs()
        failing_mod = _make_fake_vfs_session_module()
        failing_mod._default_mgr.create_analysis_context = AsyncMock(side_effect=exc)
        failing_mod.get_vfs_session_manager = MagicMock(return_value=failing_mod._default_mgr)
        stubs["project_analysis.vfs_session"] = failing_mod
        return stubs

    def test_connection_error_returns_ok_false(self, fake_repos):
        stubs = self._stubs_with_failing_vfs(ConnectionError("VCS API unreachable"))
        mod, stubs = _load_mod(stubs)
        result = _run_impl(mod, stubs, fake_repos)
        assert result.get("ok") is False

    def test_error_message_mentions_vfs(self, fake_repos):
        stubs = self._stubs_with_failing_vfs(ConnectionError("VCS API unreachable"))
        mod, stubs = _load_mod(stubs)
        result = _run_impl(mod, stubs, fake_repos)
        assert "VFS" in result.get("error", "") or "vfs" in result.get("error", "").lower()

    def test_vfs_failure_calls_persist_end(self, fake_repos):
        stubs = self._stubs_with_failing_vfs(RuntimeError("timeout"))
        mod, stubs = _load_mod(stubs)
        db_ctx, _ = _make_db_session_ctx(fake_repos)
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("testorg/backend", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end") as mock_end,
            patch.object(mod, "_fail_pending_pr_runs"),
        ):
            mod._run_baseline_analysis_impl(org_id=1, project_id=1, job_id="j")
        mock_end.assert_called()

    def test_vfs_failure_calls_fail_pending_pr_runs(self, fake_repos):
        stubs = self._stubs_with_failing_vfs(OSError("network partition"))
        mod, stubs = _load_mod(stubs)
        db_ctx, _ = _make_db_session_ctx(fake_repos)
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("testorg/backend", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=1),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs") as mock_fail,
        ):
            mod._run_baseline_analysis_impl(org_id=1, project_id=1, job_id="j")
        mock_fail.assert_called()

    def test_vfs_failure_agent_not_called(self, fake_repos):
        """When VFS init fails, MetaOrchestratorAgent.run must not be called."""
        stubs = self._stubs_with_failing_vfs(ValueError("bad token"))
        mod, stubs = _load_mod(stubs)
        _run_impl(mod, stubs, fake_repos)
        agent_cls = stubs["project_analysis.meta_orchestrator_agent"].MetaOrchestratorAgent
        agent_instance = agent_cls.return_value
        agent_instance.run.assert_not_called()

    def test_vfs_failure_unregister_not_called(self, fake_repos):
        """If VFS init fails, unregister must not be called (context was never registered)."""
        stubs = self._stubs_with_failing_vfs(ConnectionError("no VCS"))
        mod, stubs = _load_mod(stubs)
        _run_impl(mod, stubs, fake_repos)
        tools_mod = stubs["project_analysis.vfs_tools"]
        tools_mod.unregister_vfs_context.assert_not_called()


# ===========================================================================
# 9. Error path: agent failure (finally block cleanup)
# ===========================================================================


class TestAgentFailureCleanup:
    def _stubs_with_failing_agent(self, exc):
        stubs = _base_stubs()
        agent = MagicMock()
        agent.run = AsyncMock(side_effect=exc)
        stubs["project_analysis.meta_orchestrator_agent"] = MagicMock(
            MetaOrchestratorAgent=MagicMock(return_value=agent)
        )
        return stubs

    def test_unregister_called_on_agent_exception(self, fake_repos):
        """unregister_vfs_context fires in finally even when agent raises."""
        stubs = self._stubs_with_failing_agent(RuntimeError("agent exploded"))
        mod, stubs = _load_mod(stubs)
        _run_impl(mod, stubs, fake_repos)
        tools_mod = stubs["project_analysis.vfs_tools"]
        tools_mod.unregister_vfs_context.assert_called()

    def test_cleanup_context_called_on_agent_exception(self, fake_repos):
        """cleanup_context fires in finally even when agent raises."""
        stubs = self._stubs_with_failing_agent(ValueError("boom"))
        mod, stubs = _load_mod(stubs)
        _run_impl(mod, stubs, fake_repos)
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        mgr.cleanup_context.assert_called()

    def test_agent_exception_returns_ok_false(self, fake_repos):
        """Agent exception propagates to an ok=False result."""
        stubs = self._stubs_with_failing_agent(RuntimeError("agent crashed"))
        mod, stubs = _load_mod(stubs)
        result = _run_impl(mod, stubs, fake_repos)
        assert result.get("ok") is False

    def test_agent_softlimit_exception_cleanup(self, fake_repos):
        """SoftTimeLimitExceeded (Celery timeout) also triggers cleanup."""
        SoftTimeLimitExceeded = type("SoftTimeLimitExceeded", (Exception,), {})
        stubs = self._stubs_with_failing_agent(SoftTimeLimitExceeded("timeout"))
        mod, stubs = _load_mod(stubs)
        _run_impl(mod, stubs, fake_repos)
        tools_mod = stubs["project_analysis.vfs_tools"]
        tools_mod.unregister_vfs_context.assert_called()


# ===========================================================================
# 10. Cleanup is non-fatal
# ===========================================================================


class TestCleanupNonFatal:
    def test_cleanup_context_exception_does_not_propagate(self, fake_repos):
        """If vfs_manager.cleanup_context raises, the run still completes."""
        mod, stubs = _load_mod()
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        mgr.cleanup_context.side_effect = Exception("cleanup failed")

        result = _run_impl(mod, stubs, fake_repos)
        # Run should still succeed (cleanup error is non-fatal)
        assert result.get("ok") is True

    def test_unregister_exception_handled_gracefully(self, fake_repos):
        """If unregister_vfs_context raises, the outer exception handler catches it."""
        mod, stubs = _load_mod()
        tools_mod = stubs["project_analysis.vfs_tools"]
        tools_mod.unregister_vfs_context.side_effect = RuntimeError("unregister failed")

        # Should not raise; outer try/except handles it
        result = _run_impl(mod, stubs, fake_repos)
        # Result is still produced (may be ok=False if exception propagates)
        assert "ok" in result


# ===========================================================================
# 11. Single-repo edge case
# ===========================================================================


class TestSingleRepo:
    def test_single_repo_works(self, single_repo):
        """A project with only one repo completes successfully."""
        mod, stubs = _load_mod()
        ctx = stubs["project_analysis.vfs_session"]._default_ctx
        ctx.to_repo_context_list.return_value = [
            {"full_name": "solo/repo", "vfs_session_id": "s1", "ref": "main", "owner": "solo", "repo": "repo"}
        ]
        result = _run_impl(mod, stubs, single_repo, repo_full_name="solo/repo", base_branch="main")
        assert result.get("ok") is True

    def test_single_repo_vcs_list_has_one_entry(self, single_repo):
        """With one repo, create_analysis_context receives a list of length 1."""
        mod, stubs = _load_mod()
        _run_impl(mod, stubs, single_repo, repo_full_name="solo/repo")
        mgr = stubs["project_analysis.vfs_session"]._default_mgr
        call_kwargs = mgr.create_analysis_context.call_args
        repos_arg = call_kwargs.kwargs.get("repos") or call_kwargs.args[1]
        assert len(repos_arg) == 1


# ===========================================================================
# 12. Idempotency: run_id=0 edge case
# ===========================================================================


class TestRunIdZero:
    def test_run_id_zero_does_not_crash(self, fake_repos):
        """_persist_baseline_run_start returning 0 does not crash the impl."""
        mod, stubs = _load_mod()
        db_ctx, _ = _make_db_session_ctx(fake_repos)
        with (
            patch.dict("sys.modules", stubs),
            patch.object(mod, "get_db_session", return_value=db_ctx),
            patch.object(mod, "_resolve_baseline_context", return_value=("testorg/backend", "main")),
            patch.object(mod, "_persist_baseline_run_start", return_value=0),
            patch.object(mod, "_persist_baseline_run_end"),
            patch.object(mod, "_fail_pending_pr_runs"),
            patch.object(mod, "_load_baseline_artifacts", return_value=_good_artifacts()),
            patch.object(mod, "_run_sca_for_baseline_snapshot", return_value=None),
            patch.object(mod, "_write_dependencies_baseline_artifact"),
        ):
            result = mod._run_baseline_analysis_impl(
                org_id=1,
                project_id=1,
                job_id="zero-run",
                repo_full_name="testorg/backend",
                base_branch="main",
            )
        assert "ok" in result


# ===========================================================================
# 13. Source-code guard: no clone helper import remains
# ===========================================================================


class TestSourceCodeGuard:
    def test_baseline_impl_source_does_not_use_clone(self):
        """Static source check: _run_baseline_analysis_impl must not call
        clone_project_repositories_for_org anywhere inside its body."""
        import inspect

        import tasks.pr_analysis_tasks as base_mod

        source = inspect.getsource(base_mod._run_baseline_analysis_impl)
        assert "clone_project_repositories_for_org" not in source, (
            "_run_baseline_analysis_impl must not reference clone_project_repositories_for_org"
        )

    def test_baseline_impl_uses_vfs_session_manager(self):
        """Static source check: _run_baseline_analysis_impl must reference
        get_vfs_session_manager (the zero-clone path)."""
        import inspect

        import tasks.pr_analysis_tasks as base_mod

        source = inspect.getsource(base_mod._run_baseline_analysis_impl)
        assert "get_vfs_session_manager" in source, "_run_baseline_analysis_impl must call get_vfs_session_manager"

    def test_baseline_impl_uses_register_vfs_context(self):
        """Static source check: register_vfs_context must appear in baseline impl."""
        import inspect

        import tasks.pr_analysis_tasks as base_mod

        source = inspect.getsource(base_mod._run_baseline_analysis_impl)
        assert "register_vfs_context" in source, "_run_baseline_analysis_impl must call register_vfs_context"
