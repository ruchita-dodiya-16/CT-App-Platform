"""Tests for the baseline fan-out mechanism (Bug 2).

Covers:
- Baseline deduplication in dispatch_pr_analysis
- dispatch_pending_pr_analyses fan-out on success
- fail_pending_baseline_runs on failure
- Manual baseline chaining to fan-out
- Reconciliation of missed PRs
"""

import importlib
import sys
from unittest.mock import MagicMock, call, patch

import pytest

from database.models.pr_analysis_models import PRAnalysisRunStatus


def _make_run(pr_number, status=PRAnalysisRunStatus.PENDING_BASELINE.value, **kwargs):
    run = MagicMock()
    run.pr_number = pr_number
    run.status = status
    run.project_id = kwargs.get("project_id", 1)
    run.repo_full_name = kwargs.get("repo_full_name", "org/repo")
    run.pr_url = kwargs.get("pr_url", f"https://github.com/org/repo/pull/{pr_number}")
    run.base_branch = kwargs.get("base_branch", "main")
    run.latest_head_sha = kwargs.get("head_sha", "abc123")
    run.baseline_task_id = kwargs.get("baseline_task_id", "task-xyz")
    run.celery_task_id = kwargs.get("celery_task_id", None)
    return run


# ─── Service: is_baseline_in_progress ────────────────────────────────────────


def _make_baseline_run(job_id="job-abc"):
    """Create a mock BaselineAnalysisRun with the given job_id."""
    run = MagicMock()
    run.job_id = job_id
    return run


class TestIsBaselineInProgress:
    def test_returns_true_when_active_baseline_run_exists(self):
        from services.pr_analysis_service import PRAnalysisService

        mock_baseline = _make_baseline_run(job_id="job-abc")
        with patch("services.pr_analysis_service.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = mock_baseline

            in_progress, job_id = PRAnalysisService.is_baseline_in_progress(1)
            assert in_progress is True
            assert job_id == "job-abc"

    def test_returns_false_when_no_active_baseline_run(self):
        from services.pr_analysis_service import PRAnalysisService

        with patch("services.pr_analysis_service.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = None

            in_progress, job_id = PRAnalysisService.is_baseline_in_progress(1)
            assert in_progress is False
            assert job_id is None


# ─── Service: fail_pending_baseline_runs ─────────────────────────────────────


class TestFailPendingBaselineRuns:
    def test_fails_all_waiting_prs(self):
        from services.pr_analysis_service import PRAnalysisService

        runs = [_make_run(i) for i in [1, 2, 3]]
        with patch("services.pr_analysis_service.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = runs

            count = PRAnalysisService.fail_pending_baseline_runs(1, "baseline error")
            assert count == 3
            for r in runs:
                assert r.status == PRAnalysisRunStatus.FAILED.value
                assert r.error_message == "baseline error"

    def test_ignores_non_pending_baseline_runs(self):
        from services.pr_analysis_service import PRAnalysisService

        # Only PENDING_BASELINE runs should be returned by the query (filter does that)
        # This test verifies the filter is present by checking only those are updated
        runs = [_make_run(1), _make_run(2)]
        with patch("services.pr_analysis_service.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = runs

            count = PRAnalysisService.fail_pending_baseline_runs(1, "reason")
            assert count == 2

    def test_empty_list_returns_zero(self):
        from services.pr_analysis_service import PRAnalysisService

        with patch("services.pr_analysis_service.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = []

            count = PRAnalysisService.fail_pending_baseline_runs(1, "reason")
            assert count == 0


# ─── Service: dispatch_pending_pr_analyses ───────────────────────────────────


class TestDispatchPendingPrAnalyses:
    def _patch_db_with_runs(self, mock_db, runs):
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = lambda s: mock_session
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_session.query.return_value.filter.return_value.all.return_value = runs
        return mock_session

    def test_dispatches_all_waiting_prs(self):
        from services.pr_analysis_service import PRAnalysisService

        runs = [_make_run(i) for i in [1, 2, 3]]
        mock_task_result = MagicMock()
        mock_task_result.id = "new-task-id"

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("tasks.pr_analysis_tasks.run_pr_analysis_pipeline") as mock_pipeline,
            patch.object(PRAnalysisService, "set_in_progress") as mock_set_in_progress,
        ):
            self._patch_db_with_runs(mock_db, runs)
            mock_pipeline.apply_async.return_value = mock_task_result

            result = PRAnalysisService.dispatch_pending_pr_analyses(org_id=10, project_id=1)
            assert result["dispatched"] == 3
            assert result["failed"] == 0
            assert mock_pipeline.apply_async.call_count == 3

    def test_skips_already_non_pending_prs(self):
        from services.pr_analysis_service import PRAnalysisService

        # Only PENDING_BASELINE runs are returned by the DB query — no additional runs
        runs = [_make_run(1), _make_run(2)]
        mock_task_result = MagicMock()
        mock_task_result.id = "task-id"

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("tasks.pr_analysis_tasks.run_pr_analysis_pipeline") as mock_pipeline,
            patch.object(PRAnalysisService, "set_in_progress"),
        ):
            self._patch_db_with_runs(mock_db, runs)
            mock_pipeline.apply_async.return_value = mock_task_result

            result = PRAnalysisService.dispatch_pending_pr_analyses(10, 1)
            assert result["dispatched"] == 2

    def test_handles_empty_list(self):
        from services.pr_analysis_service import PRAnalysisService

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("tasks.pr_analysis_tasks.run_pr_analysis_pipeline") as mock_pipeline,
        ):
            self._patch_db_with_runs(mock_db, [])

            result = PRAnalysisService.dispatch_pending_pr_analyses(10, 1)
            assert result["dispatched"] == 0
            assert result["failed"] == 0
            mock_pipeline.apply_async.assert_not_called()

    def test_handles_partial_dispatch_failure(self):
        from services.pr_analysis_service import PRAnalysisService

        runs = [_make_run(1), _make_run(2)]
        good_result = MagicMock()
        good_result.id = "task-1"

        def side_effect(**kwargs):
            if kwargs.get("kwargs", {}).get("pr_number") == 1:
                return good_result
            raise RuntimeError("queue unavailable")

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("tasks.pr_analysis_tasks.run_pr_analysis_pipeline") as mock_pipeline,
            patch.object(PRAnalysisService, "set_in_progress"),
            patch.object(PRAnalysisService, "set_failed") as mock_set_failed,
        ):
            self._patch_db_with_runs(mock_db, runs)
            mock_pipeline.apply_async.side_effect = side_effect

            result = PRAnalysisService.dispatch_pending_pr_analyses(10, 1)
            assert result["dispatched"] == 1
            assert result["failed"] == 1
            mock_set_failed.assert_called_once()


# ─── Service: dispatch_pr_analysis — baseline dedup ──────────────────────────


class TestDispatchPrAnalysisBaselineDedup:
    """dispatch_pr_analysis always delegates to dispatch_baseline_analysis which
    is now self-guarding.  Tests verify the caller reacts correctly to the
    ``existing`` flag returned by the self-guarding method.
    """

    def test_joins_existing_baseline_when_one_already_active(self):
        """When dispatch_baseline_analysis reports existing=True, the PR is
        registered as PENDING_BASELINE against the running baseline's job_id
        and no new baseline is started."""
        from services.pr_analysis_service import PRAnalysisService

        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=True),
            patch.object(PRAnalysisService, "get_or_create_run"),
            patch.object(PRAnalysisService, "set_pending_baseline") as mock_set_pending,
            patch.object(
                PRAnalysisService,
                "dispatch_baseline_analysis",
                return_value={"ok": True, "existing": True, "job_id": "existing-job-id", "celery_task_id": None},
            ) as mock_dispatch,
        ):
            result = PRAnalysisService.dispatch_pr_analysis(
                project_id=1, pr_number=2, org_id=10, pr_url="url", repo_full_name="org/repo", base_branch="main"
            )
            # dispatch_baseline_analysis IS always called — dedup is its responsibility
            mock_dispatch.assert_called_once()
            mock_set_pending.assert_called_once_with(1, 2, "existing-job-id")
            assert result["status"] == PRAnalysisRunStatus.PENDING_BASELINE.value
            assert result["baseline_task_id"] == "existing-job-id"

    def test_dispatches_new_baseline_when_none_active(self):
        from services.pr_analysis_service import PRAnalysisService

        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=True),
            patch.object(PRAnalysisService, "get_or_create_run"),
            patch.object(PRAnalysisService, "set_pending_baseline"),
            patch.object(
                PRAnalysisService,
                "dispatch_baseline_analysis",
                return_value={"ok": True, "existing": False, "job_id": "new-job", "celery_task_id": "new-task"},
            ) as mock_dispatch,
        ):
            result = PRAnalysisService.dispatch_pr_analysis(
                project_id=1, pr_number=1, org_id=10, pr_url="url", repo_full_name="org/repo", base_branch="main"
            )
            mock_dispatch.assert_called_once()
            call_kwargs = mock_dispatch.call_args[1]
            # Fan-out task should be chained
            assert "dispatch_pending_pr_analyses" in str(call_kwargs.get("chain_next", ""))
            assert result["status"] == PRAnalysisRunStatus.PENDING_BASELINE.value

    def test_sets_failed_on_baseline_dispatch_failure(self):
        from services.pr_analysis_service import PRAnalysisService

        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=True),
            patch.object(PRAnalysisService, "get_or_create_run"),
            patch.object(
                PRAnalysisService, "dispatch_baseline_analysis", return_value={"ok": False, "error": "queue full"}
            ),
            patch.object(PRAnalysisService, "set_failed") as mock_set_failed,
        ):
            result = PRAnalysisService.dispatch_pr_analysis(
                project_id=1, pr_number=1, org_id=10, pr_url="url", repo_full_name="org/repo", base_branch="main"
            )
            assert result["ok"] is False
            mock_set_failed.assert_called_once()


# ─── Manual run_analysis chains to fan-out ───────────────────────────────────


class TestManualRunAnalysisChainsFanOut:
    def test_run_analysis_route_includes_fan_out_chain(self):
        """run_analysis route should pass chain_next=TASK_DISPATCH_PENDING_PR_ANALYSES."""
        import asyncio

        from api.v1.routes.projects import run_analysis

        with (
            patch("api.v1.routes.projects.get_db_session") as mock_db,
            patch("api.v1.routes.projects.redis_lock") as mock_lock,
            patch("api.v1.routes.projects.PRAnalysisService.dispatch_baseline_analysis") as mock_dispatch,
        ):
            mock_dispatch.return_value = {"ok": True, "job_id": "job1"}
            mock_lock.return_value.__enter__ = MagicMock(return_value=None)
            mock_lock.return_value.__exit__ = MagicMock(return_value=False)

            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_project = MagicMock()
            # First .first() → project exists; second .first() (inside lock) →
            # no active BaselineAnalysisRun, so dispatch proceeds.
            mock_session.query.return_value.filter.return_value.first.side_effect = [
                mock_project,
                None,
            ]
            mock_session.query.return_value.filter.return_value.all.return_value = [MagicMock()]

            asyncio.run(run_analysis(project_id=1, user={"id": 1, "org_id": 1}, _ctx=None))

            mock_dispatch.assert_called_once()
            call_kwargs = mock_dispatch.call_args[1]
            assert "dispatch_pending_pr_analyses" in str(call_kwargs.get("chain_next", ""))


# ─── Reconciliation ──────────────────────────────────────────────────────────


class TestReconcileWithFanOut:
    def test_reconcile_redispatches_when_baseline_celery_task_succeeded(self):
        from services.pr_analysis_service import PRAnalysisService

        run = _make_run(1, status=PRAnalysisRunStatus.PENDING_BASELINE.value, baseline_task_id="done-task")
        run.updated_at = MagicMock()
        run.updated_at.__sub__ = MagicMock(return_value=MagicMock(__gt__=MagicMock(return_value=False)))

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("services.pr_analysis_service._celery_task_state", return_value="SUCCESS"),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=False),
            patch.object(PRAnalysisService, "_reconcile_redispatch_pr") as mock_redispatch,
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = [run]

            healed = PRAnalysisService.reconcile_project_active_runs(1)
            assert healed == 1
            mock_redispatch.assert_called_once_with(1, 1)

    def test_reconcile_fails_when_baseline_celery_task_failed(self):
        from services.pr_analysis_service import PRAnalysisService

        run = _make_run(1, status=PRAnalysisRunStatus.PENDING_BASELINE.value, baseline_task_id="failed-task")
        run.updated_at = MagicMock()

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("services.pr_analysis_service._celery_task_state", return_value="FAILURE"),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=False),
            patch.object(PRAnalysisService, "_reconcile_redispatch_pr") as mock_redispatch,
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = [run]

            PRAnalysisService.reconcile_project_active_runs(1)
            assert run.status == PRAnalysisRunStatus.FAILED.value
            mock_redispatch.assert_not_called()

    def test_reconcile_leaves_pending_baseline_with_active_celery_task(self):
        from services.pr_analysis_service import PRAnalysisService

        run = _make_run(1, status=PRAnalysisRunStatus.PENDING_BASELINE.value, baseline_task_id="active-task")

        with (
            patch("services.pr_analysis_service.get_db_session") as mock_db,
            patch("services.pr_analysis_service._celery_task_state", return_value="STARTED"),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=False),
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.with_for_update.return_value.all.return_value = [run]

            healed = PRAnalysisService.reconcile_project_active_runs(1)
            assert healed == 0
            assert run.status == PRAnalysisRunStatus.PENDING_BASELINE.value
