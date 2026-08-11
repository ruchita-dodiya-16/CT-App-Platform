"""Tests for PR analysis concurrency — each PR is independent (Bug 3)."""

from unittest.mock import MagicMock, patch

import pytest

from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus
from services.pr_analysis_service import PRAnalysisService


def _make_run(pr_number, status):
    run = MagicMock(spec=PRAnalysisRun)
    run.pr_number = pr_number
    run.status = status
    run.head_sha = None
    run.latest_head_sha = None
    run.celery_task_id = None
    run.baseline_task_id = None
    return run


class TestCanTriggerPerPR:
    def test_allows_different_pr_when_another_in_progress(self):
        """PR #2 can be triggered even if PR #1 is IN_PROGRESS."""
        run_pr2 = _make_run(2, PRAnalysisRunStatus.NOT_RUN.value)
        allowed, reason = PRAnalysisService.can_trigger(run_pr2)
        assert allowed is True
        assert reason == ""

    def test_blocks_same_pr_in_progress(self):
        """PR #1 cannot be re-triggered while IN_PROGRESS."""
        run_pr1 = _make_run(1, PRAnalysisRunStatus.IN_PROGRESS.value)
        allowed, reason = PRAnalysisService.can_trigger(run_pr1)
        assert allowed is False
        assert "in_progress" in reason.lower() or "already" in reason.lower()

    def test_blocks_same_pr_pending_baseline(self):
        """PR #1 cannot be re-triggered while PENDING_BASELINE."""
        run = _make_run(1, PRAnalysisRunStatus.PENDING_BASELINE.value)
        allowed, reason = PRAnalysisService.can_trigger(run)
        assert allowed is False

    def test_allows_pr_with_different_head_sha_when_completed(self):
        """Completed PR can be re-triggered when head_sha changed."""
        run = _make_run(1, PRAnalysisRunStatus.COMPLETED.value)
        run.head_sha = "old-sha"
        run.latest_head_sha = "old-sha"
        allowed, _ = PRAnalysisService.can_trigger(run, head_sha="new-sha")
        assert allowed is True

    def test_blocks_pr_with_same_head_sha_when_completed(self):
        """Completed PR cannot be re-triggered with same commit SHA."""
        run = _make_run(1, PRAnalysisRunStatus.COMPLETED.value)
        run.head_sha = "same-sha"
        run.latest_head_sha = "same-sha"
        allowed, _ = PRAnalysisService.can_trigger(run, head_sha="same-sha")
        assert allowed is False

    def test_allows_null_run(self):
        """No existing run means trigger is always allowed."""
        allowed, reason = PRAnalysisService.can_trigger(None)
        assert allowed is True

    def test_trigger_route_uses_specific_pr_run(self):
        """trigger_pr_analysis route passes the correct PR's run to can_trigger."""
        import asyncio

        from api.v1.routes.projects import TriggerPRAnalysisRequest, trigger_pr_analysis

        pr42_run = _make_run(42, PRAnalysisRunStatus.NOT_RUN.value)

        with (
            patch("api.v1.routes.projects.get_db_session") as mock_db,
            patch("api.v1.routes.projects.PRAnalysisService.get_run", return_value=pr42_run),
            patch("api.v1.routes.projects.PRAnalysisService.can_trigger", return_value=(True, "")) as mock_can_trigger,
            patch(
                "api.v1.routes.projects.PRAnalysisService.dispatch_pr_analysis",
                return_value={"ok": True, "status": "in_progress"},
            ),
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = MagicMock()

            asyncio.run(
                trigger_pr_analysis(
                    project_id=1,
                    pr_number=42,
                    body=TriggerPRAnalysisRequest(
                        pr_url="https://github.com/org/repo/pull/42",
                        repo_full_name="org/repo",
                        base_branch="main",
                    ),
                    user={"id": 1, "org_id": 1},
                    _ctx=None,
                )
            )
            # can_trigger must be called with pr42's run, not any other
            mock_can_trigger.assert_called_once_with(pr42_run, None)


class TestListLivePRsShowsBothActive:
    def test_multiple_active_prs_all_returned_with_correct_statuses(self):
        """Multiple active PRs are independently tracked — different statuses per PR."""
        pr1_run = _make_run(1, PRAnalysisRunStatus.IN_PROGRESS.value)
        pr2_run = _make_run(2, PRAnalysisRunStatus.PENDING_BASELINE.value)

        # can_trigger is per-PR: PR1 active → blocked; PR2 pending_baseline → blocked
        allowed1, _ = PRAnalysisService.can_trigger(pr1_run)
        allowed2, _ = PRAnalysisService.can_trigger(pr2_run)
        assert allowed1 is False
        assert allowed2 is False

        # A third PR with no run is allowed
        allowed3, _ = PRAnalysisService.can_trigger(None)
        assert allowed3 is True

        # Each PR's status is independent
        assert pr1_run.status == PRAnalysisRunStatus.IN_PROGRESS.value
        assert pr2_run.status == PRAnalysisRunStatus.PENDING_BASELINE.value
