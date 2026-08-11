"""Targeted coverage tests for tasks/pr_analysis_tasks.py — missing paths."""

from __future__ import annotations

import asyncio
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Modules that pull in heavy optional dependencies (libcst, etc.) are mocked
# at the sys.modules level so tests can import pr_analysis_tasks without those
# packages installed in the dev/CI environment.
# ---------------------------------------------------------------------------
_HEAVY_STUBS: dict = {}
for _mod in (
    "project_analysis.meta_orchestrator_agent",
    "project_analysis.project_git_helper",
):
    if _mod not in sys.modules:
        _HEAVY_STUBS[_mod] = MagicMock()
        sys.modules[_mod] = _HEAVY_STUBS[_mod]

# ---------------------------------------------------------------------------
# _update_run_status_completed — early return when project_id is None (L1043)
# ---------------------------------------------------------------------------


def test_update_run_status_completed_no_project_id():
    from tasks.pr_analysis_tasks import _update_run_status_completed

    # Should return early without raising
    _update_run_status_completed(project_id=None, pr_number=1, assessment_id=None, head_sha=None)


def test_update_run_status_completed_exception_is_swallowed():
    from tasks.pr_analysis_tasks import _update_run_status_completed

    with patch(
        "services.pr_analysis_service.PRAnalysisService.set_completed",
        side_effect=RuntimeError("db error"),
    ):
        # Must not raise
        _update_run_status_completed(project_id=1, pr_number=1, assessment_id=None, head_sha="abc")


# ---------------------------------------------------------------------------
# _update_run_status_failed — early return and exception handler (L1069-1070)
# ---------------------------------------------------------------------------


def test_update_run_status_failed_no_project_id():
    from tasks.pr_analysis_tasks import _update_run_status_failed

    _update_run_status_failed(project_id=None, pr_number=1, error="boom")


def test_update_run_status_failed_exception_is_swallowed():
    from tasks.pr_analysis_tasks import _update_run_status_failed

    with patch(
        "services.pr_analysis_service.PRAnalysisService.set_failed",
        side_effect=RuntimeError("db error"),
    ):
        _update_run_status_failed(project_id=1, pr_number=1, error="boom")


# ---------------------------------------------------------------------------
# _load_baseline_artifacts — OSError paths (L448-449, L460-461)
# ---------------------------------------------------------------------------


def test_load_baseline_artifacts_handles_mmd_read_error(tmp_path):
    from tasks.pr_analysis_tasks import _load_baseline_artifacts

    # Point workspace to a non-existent directory
    with patch(
        "project_analysis.workspace.repos_root",
        return_value=tmp_path / "nonexistent",
    ):
        result = _load_baseline_artifacts(project_id=1, org_id=1)
    # No crash, defaults returned
    assert isinstance(result, dict)
    assert "threat_model" in result


def test_load_baseline_artifacts_handles_json_read_error(tmp_path):
    from tasks.pr_analysis_tasks import _load_baseline_artifacts

    # Create a workspace root that has a malformed threat_model.json
    project_root = tmp_path
    project_root.mkdir(parents=True, exist_ok=True)
    json_file = project_root / "threat_model.json"
    json_file.write_bytes(b"\xff\xfe invalid json")

    with patch("project_analysis.workspace.repos_root", return_value=tmp_path.parent):
        result = _load_baseline_artifacts(project_id=1, org_id=1)
    assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# _filter_comments_to_diff — diff parse exception (L588-594)
# ---------------------------------------------------------------------------


def test_filter_comments_diff_parse_exception():
    from tasks.pr_analysis_tasks import _filter_comments_to_diff

    comments = [{"path": "src/a.py", "line": 1, "body": "test"}]
    with patch(
        "tasks.pr_analysis_tasks._filter_comments_to_diff",
        wraps=lambda *a, **kw: _filter_comments_to_diff(*a, **kw),
    ):
        with patch("shared.diff_utils.commentable_line_map", side_effect=RuntimeError("parse error")):
            inline, orphaned = _filter_comments_to_diff(
                comments, pr_diff="@@ -1,1 +1,1 @@\n+x", repo_full_name="org/repo", pr_number=1
            )
    assert inline == comments
    assert orphaned == []


# ---------------------------------------------------------------------------
# _format_orphaned_comments — severity branch (L671)
# ---------------------------------------------------------------------------


def test_format_orphaned_comments_with_severity():
    from tasks.pr_analysis_tasks import _format_orphaned_comments

    orphaned = [
        {"path": "src/a.py", "line": 10, "severity": "high", "body": "Security issue"},
        {"path": "src/b.py", "line": 20, "severity": "", "body": "No severity"},
    ]
    result = _format_orphaned_comments(orphaned)
    assert "HIGH" in result
    assert "Security issue" in result


# ---------------------------------------------------------------------------
# _resolve_baseline_context — exception path (L1127-1128)
# ---------------------------------------------------------------------------


def test_resolve_baseline_context_db_exception_falls_back():
    from tasks.pr_analysis_tasks import _resolve_baseline_context

    with patch("tasks.pr_analysis_tasks.get_db_session", side_effect=RuntimeError("db down")):
        repo, branch = _resolve_baseline_context(project_id=1, repo_full_name="", base_branch="")
    # Falls back gracefully
    assert isinstance(repo, str)
    assert isinstance(branch, str)


def test_resolve_baseline_context_with_known_values():
    from tasks.pr_analysis_tasks import _resolve_baseline_context

    repo, branch = _resolve_baseline_context(project_id=1, repo_full_name="org/repo", base_branch="main")
    assert repo == "org/repo"
    assert branch == "main"


# ---------------------------------------------------------------------------
# _persist_baseline_run_end — exception path (L1197-1198) + baseline_id (L1189)
# ---------------------------------------------------------------------------


def test_persist_baseline_run_end_exception_is_swallowed():
    from tasks.pr_analysis_tasks import _persist_baseline_run_end

    with patch("tasks.pr_analysis_tasks.get_db_session", side_effect=RuntimeError("db down")):
        _persist_baseline_run_end(run_id=1, success=True)


def test_persist_baseline_run_end_no_run_id_returns_early():
    from tasks.pr_analysis_tasks import _persist_baseline_run_end

    # run_id=0 should return early without touching the DB
    with patch("tasks.pr_analysis_tasks.get_db_session") as mock_session:
        _persist_baseline_run_end(run_id=0, success=True)
    mock_session.assert_not_called()


def test_persist_baseline_run_end_with_baseline_id():
    from database.models.baseline_run_models import BaselineAnalysisRun
    from tasks.pr_analysis_tasks import _persist_baseline_run_end

    fake_run = MagicMock(spec=BaselineAnalysisRun)

    @contextmanager
    def _fake_session():
        sess = MagicMock()
        sess.get = MagicMock(return_value=fake_run)
        sess.flush = MagicMock()
        yield sess

    with patch("tasks.pr_analysis_tasks.get_db_session", _fake_session):
        _persist_baseline_run_end(
            run_id=5,
            success=True,
            baseline_id=99,
            severity_counts={"high": 2},
            total_findings=2,
        )

    assert fake_run.baseline_id == 99


# ---------------------------------------------------------------------------
# _run_baseline_analysis_impl — full happy path (L1214-1348)
# ---------------------------------------------------------------------------


def _make_fake_repo(full_name="org/repo", owner="org", name="repo", default_branch="main"):
    r = MagicMock()
    r.full_name = full_name
    r.owner = owner
    r.name = name
    r.provider = "github"
    r.default_branch = default_branch
    r.id = 1
    return r


@contextmanager
def _mock_session_with_repos(repos):
    sess = MagicMock()
    query_chain = MagicMock()
    # Production code uses: session.query(...).join(...).filter(...).all()
    query_chain.join.return_value = query_chain
    query_chain.filter.return_value = query_chain
    query_chain.order_by.return_value = query_chain
    query_chain.all.return_value = repos
    query_chain.first.return_value = None
    sess.query.return_value = query_chain
    sess.get = MagicMock(return_value=None)
    yield sess


def test_run_baseline_analysis_impl_happy_path():
    from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

    fake_repo = _make_fake_repo()

    # MetaOrchestratorAgent does a local import of project_analysis.meta_orchestrator_agent
    # which chains into libcst (not installed in test env). Stub out the full
    # module + its transitive deps so the in-function import succeeds.
    _meta_mock = MagicMock()
    _stub_modules = {
        "project_analysis.meta_orchestrator_agent": _meta_mock,
        "project_analysis.project_git_helper": MagicMock(),
    }
    with (
        patch.dict(sys.modules, _stub_modules),
        patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=("org/repo", "main")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
        patch("tasks.pr_analysis_tasks.get_db_session", side_effect=lambda: _mock_session_with_repos([fake_repo])),
        patch("project_analysis.workspace.ensure_workspace_dirs"),
        patch("tasks.pr_analysis_tasks._get_or_create_event_loop") as mock_loop,
        patch("project_analysis.workspace.write_repo_connections_file"),
        patch("tasks.pr_analysis_tasks._write_dependencies_baseline_artifact"),
        patch("tasks.pr_analysis_tasks._run_sca_for_baseline_snapshot", return_value=None),
        patch(
            "tasks.pr_analysis_tasks._load_baseline_artifacts",
            return_value={
                "threat_model": {"findings": [{"severity": "high"}, {"severity": "low"}]},
                "architecture_mermaid": "graph LR\n  A --> B",
            },
        ),
        patch("tasks.pr_analysis_tasks._run_sca_for_baseline_snapshot", return_value=None),
        patch("tasks.pr_analysis_tasks.ThreatModelService.create_initial_baseline", return_value=1),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_end") as mock_end,
        patch("tasks.pr_analysis_tasks._fail_pending_pr_runs"),
    ):
        loop = MagicMock()
        loop.run_until_complete = MagicMock(return_value=["cloned_repo"])
        mock_loop.return_value = loop

        result = _run_baseline_analysis_impl(org_id=1, project_id=1, job_id="job-123")

    assert result["ok"] is True
    assert result["project_id"] == 1
    mock_end.assert_called()


def test_run_baseline_analysis_impl_no_repos():
    from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

    with (
        patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=("", "main")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
        patch("tasks.pr_analysis_tasks.get_db_session", side_effect=lambda: _mock_session_with_repos([])),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_end") as mock_end,
    ):
        result = _run_baseline_analysis_impl(org_id=1, project_id=99, job_id="job-empty")

    assert result["ok"] is False
    assert "repositories" in result["error"].lower() or "No" in result["error"]
    mock_end.assert_called_with(1, success=False, error_message="No repositories")


def test_run_baseline_analysis_impl_clone_failure():
    from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

    fake_repo = _make_fake_repo()

    # Same libcst stub required here — MetaOrchestratorAgent is imported before
    # the clone failure is raised, so without this stub the test catches the wrong
    # exception (ModuleNotFoundError instead of RuntimeError("clone failed")).
    _meta_mock = MagicMock()
    _stub_modules = {
        "project_analysis.meta_orchestrator_agent": _meta_mock,
        "project_analysis.project_git_helper": MagicMock(),
    }
    with (
        patch.dict(sys.modules, _stub_modules),
        patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=("org/repo", "main")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
        patch("tasks.pr_analysis_tasks.get_db_session", side_effect=lambda: _mock_session_with_repos([fake_repo])),
        patch("project_analysis.workspace.ensure_workspace_dirs"),
        patch("tasks.pr_analysis_tasks._get_or_create_event_loop") as mock_loop,
        patch("tasks.pr_analysis_tasks._persist_baseline_run_end") as mock_end,
        patch("tasks.pr_analysis_tasks._fail_pending_pr_runs"),
    ):
        loop = MagicMock()
        loop.run_until_complete = MagicMock(side_effect=RuntimeError("clone failed"))
        mock_loop.return_value = loop

        result = _run_baseline_analysis_impl(org_id=1, project_id=1, job_id="job-clone-fail")

    assert result["ok"] is False
    assert "clone" in result["error"].lower()


def test_run_baseline_analysis_impl_no_threat_model():
    from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

    fake_repo = _make_fake_repo()

    _meta_mock = MagicMock()
    _stub_modules = {
        "project_analysis.meta_orchestrator_agent": _meta_mock,
        "project_analysis.project_git_helper": MagicMock(),
    }
    with (
        patch.dict(sys.modules, _stub_modules),
        patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=("org/repo", "main")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
        patch("tasks.pr_analysis_tasks.get_db_session", side_effect=lambda: _mock_session_with_repos([fake_repo])),
        patch("project_analysis.workspace.ensure_workspace_dirs"),
        patch("tasks.pr_analysis_tasks._get_or_create_event_loop") as mock_loop,
        patch("project_analysis.workspace.write_repo_connections_file"),
        patch("tasks.pr_analysis_tasks._write_dependencies_baseline_artifact"),
        patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value={}),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_end") as mock_end,
        patch("tasks.pr_analysis_tasks._fail_pending_pr_runs"),
    ):
        loop = MagicMock()
        loop.run_until_complete = MagicMock(return_value=["cloned"])
        mock_loop.return_value = loop

        result = _run_baseline_analysis_impl(org_id=1, project_id=1, job_id="job-no-tm")

    assert result["ok"] is False
    assert result.get("error") == "No threat model produced"
    mock_end.assert_called_with(1, success=False, error_message="No threat model produced")


def test_run_baseline_analysis_impl_unexpected_exception():
    from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

    with (
        patch("tasks.pr_analysis_tasks._resolve_baseline_context", return_value=("org/repo", "main")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_start", return_value=1),
        patch("tasks.pr_analysis_tasks.get_db_session", side_effect=RuntimeError("unexpected db failure")),
        patch("tasks.pr_analysis_tasks._persist_baseline_run_end") as mock_end,
    ):
        result = _run_baseline_analysis_impl(org_id=1, project_id=1, job_id="job-ex")

    assert result["ok"] is False
    mock_end.assert_called()
