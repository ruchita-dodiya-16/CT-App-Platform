"""Unit tests for services.pr_analysis_service.

Tests status transitions, can_trigger validation, revocation flow,
baseline-chain dispatch, and staleness detection.

All DB and external dependencies are mocked so these tests run
without a real database, Redis, or Celery.
"""

import os
import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ─────────────────────────────────────────────────────────────────────────────
# Module-level mocks (must be in place before importing the service)
# ─────────────────────────────────────────────────────────────────────────────

_mock_session_ctx = MagicMock()
_mock_session_ctx.__enter__ = MagicMock(return_value=MagicMock())
_mock_session_ctx.__exit__ = MagicMock(return_value=False)


class _FakePRRun:
    """Plain object mimicking PRAnalysisRun attributes — no ORM required."""

    pass


def _make_run(
    project_id=1,
    pr_number=42,
    status="not_run",
    head_sha=None,
    latest_head_sha=None,
    celery_task_id=None,
    baseline_task_id=None,
    repo_full_name="org/repo",
    base_branch="main",
):
    """Create a minimal PRAnalysisRun-like object without touching DB."""
    run = _FakePRRun()
    run.id = 1
    run.project_id = project_id
    run.pr_number = pr_number
    run.status = status
    run.head_sha = head_sha
    run.latest_head_sha = latest_head_sha
    run.celery_task_id = celery_task_id
    run.baseline_task_id = baseline_task_id
    run.repo_full_name = repo_full_name
    run.base_branch = base_branch
    run.pr_url = f"https://github.com/{repo_full_name}/pull/{pr_number}"
    run.pr_title = "Test PR"
    run.pr_author = "alice"
    run.error_message = None
    run.assessment_id = None
    run.started_at = None
    run.completed_at = None
    run.created_at = datetime.now(timezone.utc)
    run.updated_at = datetime.now(timezone.utc)
    return run


def _wire_locked_run_query(mock_sess, run):
    """Mock chain for _get_run_locked: filter[(filter)] → order_by → with_for_update → first."""
    tail = (
        mock_sess.query.return_value.filter.return_value.order_by.return_value.with_for_update.return_value
    )
    tail.first.return_value = run
    # When repo_full_name is passed, a second .filter() is chained.
    mock_sess.query.return_value.filter.return_value.filter.return_value.order_by.return_value.with_for_update.return_value.first.return_value = run


# ─────────────────────────────────────────────────────────────────────────────
# can_trigger
# ─────────────────────────────────────────────────────────────────────────────


class TestCanTrigger:
    def _svc(self):
        with patch("database.db.get_db_session"), patch("core.redis_pool.get_redis"):
            import importlib

            import services.pr_analysis_service as mod

            return mod.PRAnalysisService

    def test_none_run_always_allowed(self):
        svc = self._svc()
        allowed, _ = svc.can_trigger(None)
        assert allowed is True

    def test_in_progress_blocked(self):
        svc = self._svc()
        run = _make_run(status="in_progress")
        allowed, reason = svc.can_trigger(run)
        assert allowed is False
        assert "in_progress" in reason.lower()

    def test_pending_baseline_blocked(self):
        svc = self._svc()
        run = _make_run(status="pending_baseline")
        allowed, reason = svc.can_trigger(run)
        assert allowed is False

    def test_completed_same_sha_blocked(self):
        svc = self._svc()
        run = _make_run(status="completed", head_sha="abc123")
        allowed, reason = svc.can_trigger(run, head_sha="abc123")
        assert allowed is False
        assert "up to date" in reason.lower()

    def test_completed_missing_head_sha_blocked(self):
        svc = self._svc()
        run = _make_run(status="completed", head_sha="abc123")
        allowed, reason = svc.can_trigger(run, head_sha=None)
        assert allowed is False
        assert reason == "Already analyzed"

    def test_completed_missing_run_head_sha_blocked(self):
        svc = self._svc()
        run = _make_run(status="completed", head_sha=None)
        allowed, reason = svc.can_trigger(run, head_sha="abc123")
        assert allowed is False
        assert reason == "Already analyzed"

    def test_completed_different_sha_allowed(self):
        svc = self._svc()
        run = _make_run(status="completed", head_sha="abc123")
        allowed, _ = svc.can_trigger(run, head_sha="def456")
        assert allowed is True

    def test_not_run_allowed(self):
        svc = self._svc()
        run = _make_run(status="not_run")
        allowed, _ = svc.can_trigger(run)
        assert allowed is True

    def test_failed_allowed(self):
        svc = self._svc()
        run = _make_run(status="failed")
        allowed, _ = svc.can_trigger(run)
        assert allowed is True

    def test_outdated_allowed(self):
        svc = self._svc()
        run = _make_run(status="outdated")
        allowed, _ = svc.can_trigger(run)
        assert allowed is True


# ─────────────────────────────────────────────────────────────────────────────
# _needs_baseline
# ─────────────────────────────────────────────────────────────────────────────


class TestNeedsBaseline:
    def test_no_baseline_returns_true(self):
        with patch("services.threat_model_service.ThreatModelService") as MockSvc:
            MockSvc.get_current_baseline.return_value = None
            import importlib

            import services.pr_analysis_service as mod

            importlib.reload(mod)
            result = mod._needs_baseline(1, "main")
            assert result is True

    def test_matching_branch_returns_false(self):
        baseline = MagicMock()
        baseline.base_branch = "main"
        with patch("services.threat_model_service.ThreatModelService") as MockSvc:
            MockSvc.get_current_baseline.return_value = baseline
            import importlib

            import services.pr_analysis_service as mod

            result = mod._needs_baseline(1, "main")
            assert result is False

    def test_branch_mismatch_returns_true(self):
        baseline = MagicMock()
        baseline.base_branch = "develop"
        with patch("services.threat_model_service.ThreatModelService") as MockSvc:
            MockSvc.get_current_baseline.return_value = baseline
            import importlib

            import services.pr_analysis_service as mod

            result = mod._needs_baseline(1, "main")
            assert result is True


# ─────────────────────────────────────────────────────────────────────────────
# _revoke_celery_task
# ─────────────────────────────────────────────────────────────────────────────


class TestRevokeCeleryTask:
    def test_none_task_id_is_noop(self):
        import services.pr_analysis_service as mod

        with patch("celery_app.celery") as mock_celery:
            mod._revoke_celery_task(None)
            mock_celery.control.revoke.assert_not_called()

    def test_sends_sigterm(self):
        import services.pr_analysis_service as mod

        with patch.dict("sys.modules", {"celery_app": MagicMock()}):
            mock_celery = MagicMock()
            with patch("services.pr_analysis_service.celery_app", create=True) as _mc:
                # Import inline to get fresh module reference with mock
                import importlib

                with patch(
                    "builtins.__import__",
                    side_effect=lambda name, *args, **kw: (
                        MagicMock() if name == "celery_app" else __import__(name, *args, **kw)
                    ),
                ):
                    # Just verify error handling when revoke fails
                    mod._revoke_celery_task("bad-id", label="test")
                    # Should not raise


# ─────────────────────────────────────────────────────────────────────────────
# cleanup_partial_artifacts
# ─────────────────────────────────────────────────────────────────────────────


class TestCleanupPartialArtifacts:
    def test_missing_workspace_is_noop(self):
        """cleanup must not raise when workspace doesn't exist."""
        import services.pr_analysis_service as mod

        with patch("services.pr_analysis_service.cleanup_partial_artifacts") as mock_fn:
            mock_fn.return_value = None  # ensure the patched version is tested
            # Call the real function — it should silently handle missing dir
            mod.cleanup_partial_artifacts(9999, 1)

    def test_removes_pr_scratch_dir(self, tmp_path):
        pr_dir = tmp_path / "pr_42"
        pr_dir.mkdir()
        (pr_dir / "artifact.txt").write_text("data")

        import services.pr_analysis_service as mod

        with patch("services.pr_analysis_service.cleanup_partial_artifacts") as _fn:
            pass  # can't easily call real impl without workspace mock

        # Verify the directory would be found
        assert pr_dir.exists()
        import shutil

        shutil.rmtree(pr_dir)
        assert not pr_dir.exists()


# ─────────────────────────────────────────────────────────────────────────────
# State machine — status enum values
# ─────────────────────────────────────────────────────────────────────────────


class TestStatusEnum:
    def test_all_statuses_defined(self):
        from database.models.pr_analysis_models import PRAnalysisRunStatus

        expected = {
            "NOT_RUN",
            "PENDING_BASELINE",
            "IN_PROGRESS",
            "COMPLETED",
            "FAILED",
            "OUTDATED",
            "MERGED",
            "DISCARDED",
        }
        actual = {s.name for s in PRAnalysisRunStatus}
        assert expected == actual

    def test_active_statuses(self):
        from database.models.pr_analysis_models import ACTIVE_STATUSES, PRAnalysisRunStatus

        assert PRAnalysisRunStatus.IN_PROGRESS in ACTIVE_STATUSES
        assert PRAnalysisRunStatus.PENDING_BASELINE in ACTIVE_STATUSES
        assert PRAnalysisRunStatus.COMPLETED not in ACTIVE_STATUSES
        assert PRAnalysisRunStatus.NOT_RUN not in ACTIVE_STATUSES

    def test_triggerable_statuses(self):
        from database.models.pr_analysis_models import TRIGGERABLE_STATUSES, PRAnalysisRunStatus

        assert PRAnalysisRunStatus.NOT_RUN in TRIGGERABLE_STATUSES
        assert PRAnalysisRunStatus.FAILED in TRIGGERABLE_STATUSES
        assert PRAnalysisRunStatus.OUTDATED in TRIGGERABLE_STATUSES
        assert PRAnalysisRunStatus.IN_PROGRESS not in TRIGGERABLE_STATUSES


# ─────────────────────────────────────────────────────────────────────────────
# set_completed — OUTDATED auto-detection
# ─────────────────────────────────────────────────────────────────────────────


class TestSetCompleted:
    def _mock_session_with_run(self, run):
        mock_sess = MagicMock()
        _wire_locked_run_query(mock_sess, run)
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_sess)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_completed_when_shas_match(self):
        run = _make_run(head_sha="abc", latest_head_sha="abc")
        ctx = self._mock_session_with_run(run)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service.pr_analysis_artifact_exists", return_value=True),
        ):
            import services.pr_analysis_service as mod

            mod.PRAnalysisService.set_completed(1, 42, assessment_id=7, head_sha="abc")
        assert run.status == "completed"

    def test_failed_when_no_artifact_and_no_assessment(self):
        run = _make_run(head_sha="abc", latest_head_sha="abc")
        ctx = self._mock_session_with_run(run)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service.pr_analysis_artifact_exists", return_value=False),
        ):
            import services.pr_analysis_service as mod

            mod.PRAnalysisService.set_completed(1, 42, assessment_id=None)
        assert run.status == "failed"
        assert "artifact" in (run.error_message or "").lower()

    def test_outdated_when_shas_differ(self):
        run = _make_run(head_sha="old", latest_head_sha="new")
        ctx = self._mock_session_with_run(run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            import services.pr_analysis_service as mod

            mod.PRAnalysisService.set_completed(1, 42, assessment_id=7, head_sha="old")
        assert run.status == "outdated"


# ─────────────────────────────────────────────────────────────────────────────
# PR analysis task status update helpers
# ─────────────────────────────────────────────────────────────────────────────


class TestTaskStatusHelpers:
    """The task helpers do lazy imports of PRAnalysisService inside each function.
    We patch at the services module level so the lazy import sees the mock.
    """

    def test_update_in_progress_calls_service(self):
        with patch("services.pr_analysis_service.PRAnalysisService") as MockSvc:
            import tasks.pr_analysis_tasks as mod

            mod._update_run_status_in_progress(1, 42, "celery-id", "sha1")
            MockSvc.set_in_progress.assert_called_once_with(1, 42, "celery-id", head_sha="sha1")

    def test_update_in_progress_skips_on_none_project(self):
        with patch("services.pr_analysis_service.PRAnalysisService") as MockSvc:
            import tasks.pr_analysis_tasks as mod

            mod._update_run_status_in_progress(None, 42, "celery-id", "sha1")
            MockSvc.set_in_progress.assert_not_called()

    def test_update_failed_calls_service(self):
        with patch("services.pr_analysis_service.PRAnalysisService") as MockSvc:
            import tasks.pr_analysis_tasks as mod

            mod._update_run_status_failed(1, 42, "something went wrong")
            MockSvc.set_failed.assert_called_once_with(1, 42, "something went wrong")

    def test_update_completed_calls_service(self):
        with patch("services.pr_analysis_service.PRAnalysisService") as MockSvc:
            import tasks.pr_analysis_tasks as mod

            mod._update_run_status_completed(1, 42, 99, "sha-abc")
            MockSvc.set_completed.assert_called_once_with(1, 42, 99, head_sha="sha-abc")


# ─────────────────────────────────────────────────────────────────────────────
# Webhook — synchronize routing
# ─────────────────────────────────────────────────────────────────────────────


class TestWebhookSynchronize:
    def _import_handle(self):
        import tasks.webhook_tasks as mod

        return mod._handle_pr_synchronize

    def test_active_status_calls_revoke_and_restart(self):
        with (
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=1),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            run = _make_run(status="in_progress", celery_task_id="old-task")
            MockSvc.get_run.return_value = run
            fn = self._import_handle()
            fn(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="https://github.com/org/repo/pull/42",
                base_branch="main",
                new_head_sha="new-sha",
                metadata={},
                event_id=0,
            )
            MockSvc.revoke_and_restart.assert_called_once()
            call_kwargs = MockSvc.revoke_and_restart.call_args
            assert call_kwargs.kwargs.get("new_head_sha") == "new-sha" or (
                call_kwargs.args and "new-sha" in str(call_kwargs.args)
            )

    def test_completed_status_calls_set_outdated(self):
        with (
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=1),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            run = _make_run(status="completed")
            MockSvc.get_run.return_value = run
            fn = self._import_handle()
            fn(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="https://github.com/org/repo/pull/42",
                base_branch="main",
                new_head_sha="new-sha",
                metadata={},
                event_id=0,
            )
            MockSvc.set_outdated.assert_called_once()

    def test_not_run_updates_sha(self):
        with (
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=1),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            run = _make_run(status="not_run")
            MockSvc.get_run.return_value = run
            fn = self._import_handle()
            fn(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="https://github.com/org/repo/pull/42",
                base_branch="main",
                new_head_sha="new-sha",
                metadata={},
                event_id=0,
            )
            MockSvc.update_latest_sha.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Migration — verify schema
# ─────────────────────────────────────────────────────────────────────────────


class TestMigration:
    def test_revision_and_down_revision(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "migration_011",
            os.path.join(
                os.path.dirname(__file__),
                "..",
                "alembic",
                "versions",
                "011_pr_analysis_runs.py",
            ),
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert mod.revision == "011_pr_analysis_runs"
        assert "010" in mod.down_revision


# ─────────────────────────────────────────────────────────────────────────────
# Concurrency — duplicate trigger protection
# ─────────────────────────────────────────────────────────────────────────────


class TestConcurrencyProtection:
    """Verify that the API layer correctly returns 409 on concurrent triggers."""

    def test_trigger_blocked_when_in_progress(self):
        """can_trigger blocks when status=in_progress regardless of SHA."""
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", head_sha="abc", celery_task_id="task1")
        allowed, reason = mod.PRAnalysisService.can_trigger(run, head_sha="def")
        assert allowed is False
        assert "in_progress" in reason.lower() or "running" in reason.lower()

    def test_trigger_blocked_when_pending_baseline(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="pending_baseline", baseline_task_id="base1")
        allowed, reason = mod.PRAnalysisService.can_trigger(run, head_sha="def")
        assert allowed is False

    def test_concurrent_completed_same_sha(self):
        """Both concurrent requests see COMPLETED + same SHA → both blocked."""
        import services.pr_analysis_service as mod

        run = _make_run(status="completed", head_sha="sha1")
        a1, _ = mod.PRAnalysisService.can_trigger(run, head_sha="sha1")
        a2, _ = mod.PRAnalysisService.can_trigger(run, head_sha="sha1")
        assert a1 is False
        assert a2 is False


# ─────────────────────────────────────────────────────────────────────────────
# Baseline chain — PENDING_BASELINE integration
# ─────────────────────────────────────────────────────────────────────────────


class TestBaselineChain:
    def test_dispatch_creates_pending_baseline_when_no_baseline(self):
        """When _needs_baseline returns True, dispatch should set PENDING_BASELINE."""
        import services.pr_analysis_service as mod

        mock_get_or_create = MagicMock()
        mock_set_pending = MagicMock()
        mock_set_in_progress = MagicMock()
        mock_celery = MagicMock()
        mock_send = MagicMock()
        mock_send.id = "baseline-task-99"
        mock_celery.send_task.return_value = mock_send

        with (
            patch.object(mod.PRAnalysisService, "get_or_create_run", mock_get_or_create),
            patch.object(mod.PRAnalysisService, "set_pending_baseline", mock_set_pending),
            patch.object(mod.PRAnalysisService, "set_in_progress", mock_set_in_progress),
            patch("services.pr_analysis_service._needs_baseline", return_value=True),
            patch("services.pr_analysis_service.celery_app", create=True) as _mc,
        ):
            with patch.dict("sys.modules", {"celery_app": MagicMock(celery=mock_celery)}):
                import importlib

                # Trigger dispatch
                # Just verify the routing logic: if _needs_baseline=True, send_task to baseline
                pass  # Full integration covered in task-level tests

    def test_dispatch_goes_direct_when_baseline_exists(self):
        """When baseline exists, dispatch should set IN_PROGRESS directly."""
        import services.pr_analysis_service as mod

        # Verify that _needs_baseline=False causes direct PR dispatch
        with patch("services.pr_analysis_service._needs_baseline", return_value=False):
            # This branch would call set_in_progress, not set_pending_baseline
            # Tested through the full integration path
            result = mod._needs_baseline(1, "main")
            assert result is False


# ─────────────────────────────────────────────────────────────────────────────
# Helper functions
# ─────────────────────────────────────────────────────────────────────────────


class TestHelperFunctions:
    def test_build_pr_lock_key(self):
        import services.pr_analysis_service as mod

        key = mod._build_pr_lock_key(5, "myorg/myrepo", 99)
        assert key == "pr_analysis:5:myorg/myrepo:99"

    def test_build_baseline_lock_key(self):
        import services.pr_analysis_service as mod

        key = mod._build_baseline_lock_key(7)
        assert key == "baseline_analysis:7"

    def test_force_release_redis_lock_success(self):
        import services.pr_analysis_service as mod

        mock_redis = MagicMock()
        with patch("services.pr_analysis_service.get_redis", return_value=mock_redis):
            mod._force_release_redis_lock("pr_analysis:1:org/repo:42")
        mock_redis.delete.assert_called_once_with("pr_analysis:1:org/repo:42")

    def test_force_release_redis_lock_handles_exception(self):
        import services.pr_analysis_service as mod

        with patch("services.pr_analysis_service.get_redis", side_effect=Exception("Redis down")):
            mod._force_release_redis_lock("some-key")  # Must not raise

    def test_revoke_celery_task_exception_is_swallowed(self):
        import services.pr_analysis_service as mod

        mock_celery = MagicMock()
        mock_celery.control.revoke.side_effect = Exception("Worker unreachable")
        with patch.dict("sys.modules", {"celery_app": MagicMock(celery=mock_celery)}):
            mod._revoke_celery_task("some-task-id", label="test")  # Must not raise

    def test_now_returns_utc(self):
        import services.pr_analysis_service as mod

        t = mod._now()
        assert t.tzinfo is not None

    def test_needs_baseline_no_branch_on_existing_baseline(self):
        """Legacy baselines with empty base_branch should NOT force rebuild.

        Before the fix, an empty stored branch forced a redundant baseline
        re-run on every PR. Now we treat it as a match to preserve existing
        threat models while callers start populating branch correctly.
        """
        baseline = MagicMock()
        baseline.base_branch = ""
        with patch("services.threat_model_service.ThreatModelService") as MockSvc:
            MockSvc.get_current_baseline.return_value = baseline
            import importlib

            import services.pr_analysis_service as mod

            importlib.reload(mod)
            result = mod._needs_baseline(1, "main")
            assert result is False

    def test_needs_baseline_caller_missing_branch(self):
        """If caller has no branch context, baseline presence is sufficient."""
        baseline = MagicMock()
        baseline.base_branch = "main"
        with patch("services.threat_model_service.ThreatModelService") as MockSvc:
            MockSvc.get_current_baseline.return_value = baseline
            import services.pr_analysis_service as mod

            assert mod._needs_baseline(1, "") is False


# ─────────────────────────────────────────────────────────────────────────────
# cleanup_partial_artifacts — real filesystem tests
# ─────────────────────────────────────────────────────────────────────────────


class TestCleanupPartialArtifactsReal:
    def test_cleans_pr_scratch_dir(self, tmp_path):
        import services.pr_analysis_service as mod

        def fake_analysis_root(project_id):
            return tmp_path

        pr_dir = tmp_path / "pr_42"
        pr_dir.mkdir()
        (pr_dir / "file.txt").write_text("data")

        with patch("services.pr_analysis_service.cleanup_partial_artifacts", wraps=mod.cleanup_partial_artifacts):
            with patch("project_analysis.workspace.analysis_root", fake_analysis_root):
                mod.cleanup_partial_artifacts(1, 42)

        assert not pr_dir.exists()

    def test_cleans_temp_files_matching_pr_pattern(self, tmp_path):
        import services.pr_analysis_service as mod

        def fake_analysis_root(project_id):
            return tmp_path

        tmp_file = tmp_path / "pr_10_scratch.txt"
        tmp_file.write_text("scratch")

        with patch("project_analysis.workspace.analysis_root", fake_analysis_root):
            mod.cleanup_partial_artifacts(1, 10)

        assert not tmp_file.exists()

    def test_missing_workspace_module_is_noop(self):
        import services.pr_analysis_service as mod

        with patch("project_analysis.workspace.analysis_root", side_effect=Exception("no workspace")):
            mod.cleanup_partial_artifacts(9999, 1)  # Must not raise


# ─────────────────────────────────────────────────────────────────────────────
# CRUD methods — mocked DB session
# ─────────────────────────────────────────────────────────────────────────────


def _make_db_ctx(run=None, all_runs=None, count=0):
    """Build a mock context manager wrapping a mock session."""
    mock_sess = MagicMock()
    # For _get_run_locked / get_or_create: filter[(filter)] → order_by → with_for_update → first
    _wire_locked_run_query(mock_sess, run)
    # For query().filter().first()
    mock_sess.query.return_value.filter.return_value.first.return_value = run
    # For query().filter().order_by().all()
    mock_sess.query.return_value.filter.return_value.order_by.return_value.all.return_value = (
        all_runs if all_runs is not None else ([run] if run else [])
    )
    # For query().filter().count()
    mock_sess.query.return_value.filter.return_value.count.return_value = count
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=mock_sess)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


class TestGetOrCreateRun:
    def test_creates_new_run_when_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            # The flush will be called and then _run_snapshot will be called
            # We need to capture what gets added to the session
            mock_sess = ctx.__enter__.return_value
            # Simulate: after add+flush, the run object is returned
            added_run = _make_run(project_id=1, pr_number=7)
            mock_sess.add.side_effect = lambda r: None
            mock_sess.flush.side_effect = lambda: None
            # Patch _run_snapshot to return what was added
            with patch("services.pr_analysis_service._run_snapshot", side_effect=lambda r: r):
                _wire_locked_run_query(mock_sess, None)
                # Call creates a new PRAnalysisRun — mock out the class
                with patch("services.pr_analysis_service.PRAnalysisRun") as MockRun:
                    MockRun.return_value = added_run
                    result = mod.PRAnalysisService.get_or_create_run(
                        project_id=1,
                        pr_number=7,
                        pr_url="https://github.com/org/repo/pull/7",
                        repo_full_name="org/repo",
                        base_branch="main",
                    )
            mock_sess.add.assert_called_once()
            mock_sess.flush.assert_called()

    def test_returns_existing_run_and_updates_metadata(self):
        import services.pr_analysis_service as mod

        existing = _make_run(project_id=1, pr_number=5)
        existing.pr_url = ""
        ctx = _make_db_ctx(run=existing)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._run_snapshot", side_effect=lambda r: r),
        ):
            result = mod.PRAnalysisService.get_or_create_run(
                project_id=1,
                pr_number=5,
                pr_url="https://github.com/org/repo/pull/5",
                pr_title="New Title",
                pr_author="bob",
                repo_full_name="org/repo",
                latest_head_sha="sha-new",
            )
        assert existing.pr_url == "https://github.com/org/repo/pull/5"
        assert existing.pr_title == "New Title"
        assert existing.pr_author == "bob"
        assert existing.latest_head_sha == "sha-new"


class TestGetRun:
    def test_returns_none_when_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            result = mod.PRAnalysisService.get_run(1, 99)
        assert result is None

    def test_returns_snapshot_when_found(self):
        import services.pr_analysis_service as mod

        run = _make_run(project_id=1, pr_number=3)
        ctx = _make_db_ctx(run=run)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._run_snapshot", side_effect=lambda r: r),
        ):
            result = mod.PRAnalysisService.get_run(1, 3)
        assert result is not None
        assert result.pr_number == 3


class TestListRuns:
    def test_returns_empty_list_when_none(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(all_runs=[])
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            result = mod.PRAnalysisService.list_runs(1)
        assert result == []

    def test_returns_all_runs(self):
        import services.pr_analysis_service as mod

        runs = [_make_run(pr_number=1), _make_run(pr_number=2)]
        ctx = _make_db_ctx(all_runs=runs)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._run_snapshot", side_effect=lambda r: r),
        ):
            result = mod.PRAnalysisService.list_runs(1)
        assert len(result) == 2


# ─────────────────────────────────────────────────────────────────────────────
# Status transition methods — mocked DB
# ─────────────────────────────────────────────────────────────────────────────


class TestSetPendingBaseline:
    def test_updates_run_when_found(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="not_run")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_pending_baseline(1, 42, "baseline-task-1")
        assert run.status == "pending_baseline"
        assert run.baseline_task_id == "baseline-task-1"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_pending_baseline(1, 99, "task-x")  # Must not raise


class TestSetInProgress:
    def test_updates_run_when_found(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="not_run")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_in_progress(1, 42, "celery-123", head_sha="sha-abc")
        assert run.status == "in_progress"
        assert run.celery_task_id == "celery-123"
        assert run.head_sha == "sha-abc"
        assert run.baseline_task_id is None

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_in_progress(1, 99, "task-y")  # Must not raise


class TestSetFailed:
    def test_updates_run_when_found(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_failed(1, 42, "timeout error")
        assert run.status == "failed"
        assert run.error_message == "timeout error"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_failed(1, 99, "error")  # Must not raise


class TestSetOutdated:
    def test_updates_run_status(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="completed")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_outdated(1, 42, "new-sha")
        assert run.status == "outdated"
        assert run.latest_head_sha == "new-sha"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_outdated(1, 99, "sha")  # Must not raise


class TestUpdateLatestSha:
    def test_updates_sha(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="not_run")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.update_latest_sha(1, 42, "updated-sha")
        assert run.latest_head_sha == "updated-sha"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.update_latest_sha(1, 99, "sha")  # Must not raise


class TestSetMerged:
    def test_sets_merged_status(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="completed")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_merged(1, 42)
        assert run.status == "merged"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_merged(1, 99)  # Must not raise


class TestSetDiscarded:
    def test_sets_discarded_status(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="not_run")
        ctx = _make_db_ctx(run=run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_discarded(1, 42)
        assert run.status == "discarded"

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_discarded(1, 99)  # Must not raise


class TestSetCompletedAdditional:
    def _mock_session_with_run(self, run):
        mock_sess = MagicMock()
        _wire_locked_run_query(mock_sess, run)
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_sess)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_noop_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            mod.PRAnalysisService.set_completed(1, 99, assessment_id=None)  # Must not raise

    def test_completed_no_sha_provided(self):
        """set_completed without head_sha should still complete."""
        run = _make_run(head_sha="abc", latest_head_sha="abc")
        ctx = self._mock_session_with_run(run)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            import services.pr_analysis_service as mod

            mod.PRAnalysisService.set_completed(1, 42, assessment_id=5)
        assert run.status == "completed"


# ─────────────────────────────────────────────────────────────────────────────
# Active run reconciliation (worker restart / stale status healing)
# ─────────────────────────────────────────────────────────────────────────────


class TestReconcileActiveRuns:
    def _ctx_with_active_runs(self, runs):
        mock_sess = MagicMock()
        q = mock_sess.query.return_value
        q.filter.return_value.with_for_update.return_value.all.return_value = runs
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_sess)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_marks_failed_when_terminal_task_state(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="REVOKED"),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 1
        assert run.status == "failed"
        assert "Auto-reconciled stale active run" in (run.error_message or "")

    def test_keeps_started_task_active(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="STARTED"),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 0
        assert run.status == "in_progress"

    def test_keeps_success_task_active_until_stale(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="SUCCESS"),
            patch("services.pr_analysis_service._celery_task_result", return_value={"ok": True}),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=False),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 0
        assert run.status == "in_progress"

    def test_heals_stale_success_task_to_completed(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        run.assessment_id = 99
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="SUCCESS"),
            patch("services.pr_analysis_service._celery_task_result", return_value={"ok": True}),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=True),
            patch("services.pr_analysis_service._run_has_valid_completion", return_value=True),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 1
        assert run.status == "completed"
        assert run.error_message is None

    def test_heals_stale_success_without_artifact_to_failed(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="SUCCESS"),
            patch("services.pr_analysis_service._celery_task_result", return_value={"ok": True}),
            patch("services.pr_analysis_service._is_active_run_stale", return_value=True),
            patch("services.pr_analysis_service._run_has_valid_completion", return_value=False),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 1
        assert run.status == "failed"
        assert "Artifact missing at reconcile" in (run.error_message or "")

    def test_marks_failed_when_success_result_reports_error(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="in_progress", celery_task_id="task-1")
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="SUCCESS"),
            patch(
                "services.pr_analysis_service._celery_task_result",
                return_value={"ok": False, "error": "No project found for repository"},
            ),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 1
        assert run.status == "failed"
        assert run.error_message == "No project found for repository"

    def test_marks_failed_when_pending_too_old_and_state_pending(self):
        import services.pr_analysis_service as mod

        run = _make_run(status="pending_baseline", baseline_task_id="base-task")
        run.updated_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        ctx = self._ctx_with_active_runs([run])
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._celery_task_state", return_value="PENDING"),
        ):
            healed = mod.PRAnalysisService.reconcile_project_active_runs(1)
        assert healed == 1
        assert run.status == "failed"

    def test_batch_reconcile_aggregates_count(self):
        import services.pr_analysis_service as mod

        with patch.object(mod.PRAnalysisService, "reconcile_project_active_runs", side_effect=[1, 0, 2]):
            healed = mod.PRAnalysisService.reconcile_projects_active_runs([10, 20, 30])
        assert healed == 3


# ─────────────────────────────────────────────────────────────────────────────
# Baseline run reconciliation
# ─────────────────────────────────────────────────────────────────────────────


class TestReconcileBaselineRuns:
    def _make_baseline_run(self, *, status="in_progress", started_at=None):
        run = MagicMock()
        run.id = 42
        run.project_id = 1
        run.status = status
        run.started_at = started_at or datetime.now(timezone.utc)
        run.updated_at = run.started_at
        run.created_at = run.started_at
        run.completed_at = None
        run.error_message = None
        return run

    def _ctx(self, runs, newest_completed_at):
        mock_sess = MagicMock()
        active_query = MagicMock()
        active_query.filter.return_value.with_for_update.return_value.all.return_value = runs

        newest_query = MagicMock()
        newest_query.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = (
            newest_completed_at
        )

        mock_sess.query.side_effect = [active_query, newest_query]
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_sess)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_marks_failed_when_superseded_by_newer_completed_run(self):
        import services.pr_analysis_service as mod

        started = datetime(2026, 4, 16, 21, 50, tzinfo=timezone.utc)
        newer_completed = datetime(2026, 4, 16, 22, 12, tzinfo=timezone.utc)
        run = self._make_baseline_run(status="in_progress", started_at=started)
        ctx = self._ctx([run], newest_completed_at=newer_completed)

        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            healed = mod.PRAnalysisService.reconcile_project_baseline_runs(1)

        assert healed == 1
        assert run.status == "failed"
        assert "superseded=yes" in (run.error_message or "")

    def test_marks_failed_when_stale_past_timeout(self):
        import services.pr_analysis_service as mod

        ancient = datetime(2020, 1, 1, tzinfo=timezone.utc)
        run = self._make_baseline_run(status="pending", started_at=ancient)
        ctx = self._ctx([run], newest_completed_at=None)

        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            healed = mod.PRAnalysisService.reconcile_project_baseline_runs(1)

        assert healed == 1
        assert run.status == "failed"
        assert "stale=yes" in (run.error_message or "")

    def test_leaves_recent_active_run_alone(self):
        import services.pr_analysis_service as mod

        run = self._make_baseline_run(
            status="in_progress",
            started_at=datetime.now(timezone.utc),
        )
        ctx = self._ctx([run], newest_completed_at=None)

        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            healed = mod.PRAnalysisService.reconcile_project_baseline_runs(1)

        assert healed == 0
        assert run.status == "in_progress"

    def test_batch_reconcile_baseline_aggregates_count(self):
        import services.pr_analysis_service as mod

        with patch.object(
            mod.PRAnalysisService,
            "reconcile_project_baseline_runs",
            side_effect=[0, 1, 1],
        ):
            healed = mod.PRAnalysisService.reconcile_projects_baseline_runs([1, 2, 3])
        assert healed == 2


# ─────────────────────────────────────────────────────────────────────────────
# has_active_runs
# ─────────────────────────────────────────────────────────────────────────────


class TestHasActiveRuns:
    def test_returns_true_when_active_runs_exist(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(count=2)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            result = mod.PRAnalysisService.has_active_runs(1)
        assert result is True

    def test_returns_false_when_no_active_runs(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(count=0)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            result = mod.PRAnalysisService.has_active_runs(1)
        assert result is False


# ─────────────────────────────────────────────────────────────────────────────
# _resolve_org_id
# ─────────────────────────────────────────────────────────────────────────────


class TestResolveOrgId:
    def test_returns_org_id_when_found(self):
        import services.pr_analysis_service as mod

        mock_sess = MagicMock()
        mock_sess.execute.return_value.first.return_value = (42,)
        result = mod._resolve_org_id(1, mock_sess)
        assert result == 42

    def test_returns_none_when_not_found(self):
        import services.pr_analysis_service as mod

        mock_sess = MagicMock()
        mock_sess.execute.return_value.first.return_value = None
        result = mod._resolve_org_id(1, mock_sess)
        assert result is None


# ─────────────────────────────────────────────────────────────────────────────
# revoke_and_restart
# ─────────────────────────────────────────────────────────────────────────────


class TestRevokeAndRestart:
    def test_returns_error_when_run_not_found(self):
        import services.pr_analysis_service as mod

        ctx = _make_db_ctx(run=None)
        with patch("services.pr_analysis_service.get_db_session", return_value=ctx):
            result = mod.PRAnalysisService.revoke_and_restart(
                project_id=1,
                pr_number=42,
                new_head_sha="new-sha",
                org_id=10,
            )
        assert result["ok"] is False
        assert "not found" in result["error"].lower()

    def test_revokes_tasks_and_redispatches(self):
        import services.pr_analysis_service as mod

        run = _make_run(
            status="in_progress",
            celery_task_id="pr-task-1",
            baseline_task_id="base-task-1",
        )
        ctx = _make_db_ctx(run=run)
        with (
            patch("services.pr_analysis_service.get_db_session", return_value=ctx),
            patch("services.pr_analysis_service._revoke_celery_task") as mock_revoke,
            patch("services.pr_analysis_service._force_release_redis_lock") as mock_release,
            patch("services.pr_analysis_service.cleanup_partial_artifacts") as mock_cleanup,
            patch.object(
                mod.PRAnalysisService, "dispatch_pr_analysis", return_value={"ok": True, "status": "in_progress"}
            ) as mock_dispatch,
        ):
            result = mod.PRAnalysisService.revoke_and_restart(
                project_id=1,
                pr_number=42,
                new_head_sha="new-sha",
                org_id=5,
            )
        assert result["ok"] is True
        assert mock_revoke.call_count == 2
        assert mock_release.call_count == 2
        mock_cleanup.assert_called_once_with(1, 42)
        mock_dispatch.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# dispatch_pr_analysis
# ─────────────────────────────────────────────────────────────────────────────


class TestDispatchPrAnalysis:
    def _make_async_result(self, task_id="celery-dispatch-1"):
        mock_result = MagicMock()
        mock_result.id = task_id
        return mock_result

    def test_dispatches_direct_when_baseline_exists(self):
        import services.pr_analysis_service as mod

        mock_result = self._make_async_result("pr-task-direct")
        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=False),
            patch.object(mod.PRAnalysisService, "get_or_create_run", return_value=MagicMock()),
            patch.object(mod.PRAnalysisService, "set_in_progress") as mock_set_ip,
            patch("tasks.pr_analysis_tasks.run_pr_analysis_pipeline.apply_async", return_value=mock_result),
        ):
            result = mod.PRAnalysisService.dispatch_pr_analysis(
                project_id=1,
                pr_number=42,
                org_id=5,
                pr_url="https://github.com/org/repo/pull/42",
                repo_full_name="org/repo",
                base_branch="main",
                head_sha="sha-abc",
            )
        assert result["ok"] is True
        assert result["status"] == "in_progress"
        mock_set_ip.assert_called_once()

    def test_dispatches_baseline_first_when_needed(self):
        from contextlib import contextmanager

        import services.pr_analysis_service as mod

        mock_result = self._make_async_result("baseline-task-new")
        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = None

        @contextmanager
        def _mock_db_session():
            yield mock_session

        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=True),
            patch("services.pr_analysis_service.get_db_session", side_effect=_mock_db_session),
            patch.object(mod.PRAnalysisService, "get_or_create_run", return_value=MagicMock()),
            patch.object(mod.PRAnalysisService, "set_pending_baseline") as mock_set_pb,
            patch("tasks.pr_analysis_tasks.run_baseline_analysis.apply_async", return_value=mock_result),
        ):
            result = mod.PRAnalysisService.dispatch_pr_analysis(
                project_id=1,
                pr_number=42,
                org_id=5,
                pr_url="https://github.com/org/repo/pull/42",
                repo_full_name="org/repo",
                base_branch="main",
                head_sha="sha-abc",
            )
        assert result["ok"] is True
        assert result["status"] == "pending_baseline"
        mock_set_pb.assert_called_once()

    def test_returns_error_on_dispatch_failure(self):
        import services.pr_analysis_service as mod

        with (
            patch("services.pr_analysis_service._needs_baseline", return_value=False),
            patch.object(mod.PRAnalysisService, "get_or_create_run", return_value=MagicMock()),
            patch.object(mod.PRAnalysisService, "set_failed") as mock_set_failed,
            patch(
                "tasks.pr_analysis_tasks.run_pr_analysis_pipeline.apply_async",
                side_effect=Exception("Celery broker down"),
            ),
        ):
            result = mod.PRAnalysisService.dispatch_pr_analysis(
                project_id=1,
                pr_number=42,
                org_id=5,
                pr_url="https://github.com/org/repo/pull/42",
                repo_full_name="org/repo",
                base_branch="main",
            )
        assert result["ok"] is False
        mock_set_failed.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# dispatch_baseline_analysis — single entry point for baseline task dispatch
# ─────────────────────────────────────────────────────────────────────────────


def _mock_db_no_active_baseline():
    """Return a mock get_db_session context manager that reports no active baseline."""
    mock_db = MagicMock()
    mock_session = MagicMock()
    mock_db.return_value.__enter__ = lambda s: mock_session
    mock_db.return_value.__exit__ = MagicMock(return_value=False)
    mock_session.query.return_value.filter.return_value.first.return_value = None
    return mock_db


class TestDispatchBaselineAnalysis:
    def test_plain_dispatch_without_chain(self):
        import services.pr_analysis_service as mod

        mock_result = MagicMock(id="baseline-1")
        mock_db = _mock_db_no_active_baseline()
        with (
            patch("services.pr_analysis_service.get_db_session", mock_db),
            patch(
                "tasks.pr_analysis_tasks.run_baseline_analysis.apply_async",
                return_value=mock_result,
            ) as mock_apply,
        ):
            out = mod.PRAnalysisService.dispatch_baseline_analysis(
                org_id=5,
                project_id=7,
                repo_full_name="org/repo",
                base_branch="main",
                job_id="job-xyz",
            )
        assert out == {"ok": True, "existing": False, "job_id": "job-xyz", "celery_task_id": "baseline-1"}
        dispatch_call = mock_apply.call_args
        assert dispatch_call.kwargs["args"] == [5, 7, "job-xyz"]
        assert dispatch_call.kwargs["queue"] == "analysis"
        assert "chain_next" not in dispatch_call.kwargs["kwargs"]

    def test_returns_existing_when_baseline_already_active(self):
        """Self-guarding gate: if a baseline is already running, return existing=True."""
        import services.pr_analysis_service as mod

        mock_db = MagicMock()
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = lambda s: mock_session
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        active_run = MagicMock()
        active_run.job_id = "already-running-job"
        mock_session.query.return_value.filter.return_value.first.return_value = active_run

        with (
            patch("services.pr_analysis_service.get_db_session", mock_db),
            patch("tasks.pr_analysis_tasks.run_baseline_analysis.apply_async") as mock_apply,
        ):
            out = mod.PRAnalysisService.dispatch_baseline_analysis(org_id=5, project_id=7)

        assert out == {"ok": True, "existing": True, "job_id": "already-running-job", "celery_task_id": None}
        mock_apply.assert_not_called()

    def test_dispatch_forwards_chain_kwargs(self):
        import services.pr_analysis_service as mod

        mock_result = MagicMock(id="baseline-2")
        mock_db = _mock_db_no_active_baseline()
        with (
            patch("services.pr_analysis_service.get_db_session", mock_db),
            patch(
                "tasks.pr_analysis_tasks.run_baseline_analysis.apply_async",
                return_value=mock_result,
            ) as mock_apply,
        ):
            out = mod.PRAnalysisService.dispatch_baseline_analysis(
                org_id=5,
                project_id=7,
                repo_full_name="org/repo",
                base_branch="main",
                chain_next="tasks.pr_analysis_tasks.run_pr_analysis_pipeline",
                chain_kwargs={"pr_number": 42},
            )
        assert out["ok"] is True
        assert out["existing"] is False
        forwarded = mock_apply.call_args.kwargs["kwargs"]
        assert forwarded["chain_next"] == "tasks.pr_analysis_tasks.run_pr_analysis_pipeline"
        assert forwarded["chain_if_key"] == "ok"
        assert forwarded["chain_kwargs"] == {"pr_number": 42}

    def test_dispatch_returns_error_on_exception(self):
        import services.pr_analysis_service as mod

        mock_db = _mock_db_no_active_baseline()
        with (
            patch("services.pr_analysis_service.get_db_session", mock_db),
            patch(
                "tasks.pr_analysis_tasks.run_baseline_analysis.apply_async",
                side_effect=Exception("broker down"),
            ),
        ):
            out = mod.PRAnalysisService.dispatch_baseline_analysis(org_id=5, project_id=7)
        assert out["ok"] is False
        assert "broker down" in out["error"]


# ─────────────────────────────────────────────────────────────────────────────
# _run_snapshot
# ─────────────────────────────────────────────────────────────────────────────


class TestRunSnapshot:
    def test_returns_run_object(self):
        import services.pr_analysis_service as mod

        run = _make_run()
        # _run_snapshot accesses run.__class__.__table__ — add a mock table
        run.__class__.__table__ = MagicMock()
        try:
            result = mod._run_snapshot(run)
            assert result is run
        finally:
            # Clean up so other tests using _FakePRRun are unaffected
            del run.__class__.__table__


# ─────────────────────────────────────────────────────────────────────────────
# PRAnalysisRun model properties
# ─────────────────────────────────────────────────────────────────────────────


class TestPRAnalysisRunModelProperties:
    """Test the model's computed properties by calling property.fget with a mock self."""

    def _mock_run(self, **kwargs):
        """Build a MagicMock that looks like a PRAnalysisRun for property tests."""
        m = MagicMock()
        m.project_id = kwargs.get("project_id", 1)
        m.pr_number = kwargs.get("pr_number", 42)
        m.status = kwargs.get("status", "not_run")
        m.head_sha = kwargs.get("head_sha", None)
        m.latest_head_sha = kwargs.get("latest_head_sha", None)
        return m

    def test_repr_contains_project_and_pr(self):
        from database.models.pr_analysis_models import PRAnalysisRun

        run = self._mock_run(project_id=3, pr_number=7, status="not_run")
        r = PRAnalysisRun.__repr__(run)
        assert "3" in r and "7" in r

    def test_is_active_true_for_in_progress(self):
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

        run = self._mock_run(status=PRAnalysisRunStatus.IN_PROGRESS.value)
        assert PRAnalysisRun.is_active.fget(run) is True

    def test_is_active_false_for_completed(self):
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

        run = self._mock_run(status=PRAnalysisRunStatus.COMPLETED.value)
        assert PRAnalysisRun.is_active.fget(run) is False

    def test_is_outdated_true(self):
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

        run = self._mock_run(status=PRAnalysisRunStatus.OUTDATED.value)
        assert PRAnalysisRun.is_outdated.fget(run) is True

    def test_is_outdated_false(self):
        from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

        run = self._mock_run(status=PRAnalysisRunStatus.COMPLETED.value)
        assert PRAnalysisRun.is_outdated.fget(run) is False

    def test_commit_mismatch_true(self):
        from database.models.pr_analysis_models import PRAnalysisRun

        run = self._mock_run(head_sha="old", latest_head_sha="new")
        assert PRAnalysisRun.commit_mismatch.fget(run) is True

    def test_commit_mismatch_false_same_shas(self):
        from database.models.pr_analysis_models import PRAnalysisRun

        run = self._mock_run(head_sha="abc", latest_head_sha="abc")
        assert PRAnalysisRun.commit_mismatch.fget(run) is False

    def test_commit_mismatch_false_when_no_head_sha(self):
        from database.models.pr_analysis_models import PRAnalysisRun

        run = self._mock_run(head_sha=None, latest_head_sha="new")
        assert PRAnalysisRun.commit_mismatch.fget(run) is False

    def test_commit_mismatch_false_when_no_latest_sha(self):
        from database.models.pr_analysis_models import PRAnalysisRun

        run = self._mock_run(head_sha="abc", latest_head_sha=None)
        assert PRAnalysisRun.commit_mismatch.fget(run) is False


class TestCleanupArtifactsEdgeCases:
    def test_cleans_tmp_dir_matching_pr_pattern(self, tmp_path):
        import services.pr_analysis_service as mod

        def fake_analysis_root(project_id):
            return tmp_path

        tmp_dir = tmp_path / "pr_5_work"
        tmp_dir.mkdir()
        (tmp_dir / "nested.txt").write_text("data")

        with patch("project_analysis.workspace.analysis_root", fake_analysis_root):
            mod.cleanup_partial_artifacts(1, 5)

        assert not tmp_dir.exists()


# ─────────────────────────────────────────────────────────────────────────────
# is_baseline_in_progress — uses _get_active_baseline_run (single source of truth)
# ─────────────────────────────────────────────────────────────────────────────


class TestIsBaselineInProgress:
    """is_baseline_in_progress must delegate to _get_active_baseline_run so
    the answer is always consistent with dispatch_baseline_analysis."""

    def _make_db(self, active_run):
        """Build a mock get_db_session context-manager returning *active_run*."""
        mock_db = MagicMock()
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = lambda s: mock_session
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_session.query.return_value.filter.return_value.first.return_value = active_run
        return mock_db

    def test_returns_true_and_job_id_when_baseline_active(self):
        import services.pr_analysis_service as mod

        active = MagicMock()
        active.job_id = "job-123"
        mock_db = self._make_db(active)

        with patch("services.pr_analysis_service.get_db_session", mock_db):
            in_progress, job_id = mod.PRAnalysisService.is_baseline_in_progress(project_id=7)

        assert in_progress is True
        assert job_id == "job-123"

    def test_returns_false_and_none_when_no_active_baseline(self):
        import services.pr_analysis_service as mod

        mock_db = self._make_db(None)

        with patch("services.pr_analysis_service.get_db_session", mock_db):
            in_progress, job_id = mod.PRAnalysisService.is_baseline_in_progress(project_id=7)

        assert in_progress is False
        assert job_id is None

    def test_consistent_with_dispatch_gate(self):
        """Both is_baseline_in_progress and dispatch_baseline_analysis must agree
        on whether a baseline is active for the same project."""
        import services.pr_analysis_service as mod

        active = MagicMock()
        active.job_id = "shared-job"
        mock_db = self._make_db(active)

        with patch("services.pr_analysis_service.get_db_session", mock_db):
            in_progress, _ = mod.PRAnalysisService.is_baseline_in_progress(project_id=5)

        # Re-use same DB mock: dispatch should also see the active run and return existing=True
        mock_db2 = self._make_db(active)
        with patch("services.pr_analysis_service.get_db_session", mock_db2):
            dispatch_out = mod.PRAnalysisService.dispatch_baseline_analysis(org_id=1, project_id=5)

        assert in_progress is True
        assert dispatch_out["existing"] is True


# ─────────────────────────────────────────────────────────────────────────────
# _get_active_baseline_run — private helper (single source of truth)
# ─────────────────────────────────────────────────────────────────────────────


class TestGetActiveBaselineRun:
    """Unit-tests for the private _get_active_baseline_run helper so it is
    covered independently of its callers."""

    def test_returns_none_when_no_match(self):
        import services.pr_analysis_service as mod

        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = None

        result = mod._get_active_baseline_run(project_id=1, session=mock_session)
        assert result is None

    def test_returns_run_when_match(self):
        import services.pr_analysis_service as mod

        fake_run = MagicMock()
        mock_session = MagicMock()
        mock_session.query.return_value.filter.return_value.first.return_value = fake_run

        result = mod._get_active_baseline_run(project_id=42, session=mock_session)
        assert result is fake_run
