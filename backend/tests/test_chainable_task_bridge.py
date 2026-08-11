"""Tests for ChainableTask gate-key failure path and PR fan-out safety net."""

from unittest.mock import MagicMock, patch

import pytest

from tasks.chainable_task import _maybe_chain, _maybe_fail_pending_prs_on_gate_failure


class TestMaybeChainGateKeyFailure:
    def test_fails_all_pending_runs_when_gate_key_false(self):
        # PRAnalysisService is lazily imported inside _maybe_fail_pending_prs_on_gate_failure;
        # patch it at the source module, not the importer.
        with patch("services.pr_analysis_service.PRAnalysisService") as mock_svc:
            mock_svc.fail_pending_baseline_runs.return_value = 2
            _maybe_chain(
                "tasks.pr_analysis_tasks.run_baseline_analysis",
                {"ok": False, "error": "baseline failed"},
                {
                    "chain_next": "tasks.pr_analysis_tasks.dispatch_pending_pr_analyses",
                    "chain_if_key": "ok",
                    "chain_kwargs": {"project_id": 1, "org_id": 10},
                },
            )
            mock_svc.fail_pending_baseline_runs.assert_called_once_with(
                1, "Baseline chain gate failed: baseline failed"
            )

    def test_proceeds_and_dispatches_when_gate_key_true(self):
        with patch("tasks.chainable_task.celery") as mock_celery:
            _maybe_chain(
                "tasks.pr_analysis_tasks.run_baseline_analysis",
                {"ok": True, "project_id": 1},
                {
                    "chain_next": "tasks.pr_analysis_tasks.dispatch_pending_pr_analyses",
                    "chain_if_key": "ok",
                    "chain_kwargs": {"project_id": 1, "org_id": 10},
                },
            )
            mock_celery.send_task.assert_called_once()
            call_kwargs = mock_celery.send_task.call_args
            assert call_kwargs[0][0] == "tasks.pr_analysis_tasks.dispatch_pending_pr_analyses"

    def test_no_project_in_kwargs_skips_gracefully(self):
        """Gate failure with no project_id should not raise."""
        with patch("services.pr_analysis_service.PRAnalysisService") as mock_svc:
            _maybe_chain(
                "tasks.pr_analysis_tasks.run_baseline_analysis",
                {"ok": False},
                {
                    "chain_next": "tasks.pr_analysis_tasks.dispatch_pending_pr_analyses",
                    "chain_if_key": "ok",
                    "chain_kwargs": {},
                },
            )
            mock_svc.fail_pending_baseline_runs.assert_not_called()

    def test_no_chain_next_is_noop(self):
        """No chain_next means nothing should happen."""
        with patch("tasks.chainable_task.celery") as mock_celery:
            _maybe_chain("some_task", {"ok": False}, {})
            mock_celery.send_task.assert_not_called()

    def test_service_exception_is_swallowed(self):
        """Exception in fail_pending_baseline_runs should not propagate."""
        with patch("services.pr_analysis_service.PRAnalysisService") as mock_svc:
            mock_svc.fail_pending_baseline_runs.side_effect = RuntimeError("db down")
            # Should not raise
            _maybe_fail_pending_prs_on_gate_failure(
                "some_task",
                {"chain_kwargs": {"project_id": 1}},
                {"ok": False},
            )
