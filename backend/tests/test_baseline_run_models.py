"""Tests for BaselineAnalysisRun model and status enum.

These tests do not require a database — they test model instantiation
and enum membership only.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestBaselineRunStatus:
    def test_status_values(self):
        from database.models.baseline_run_models import BaselineRunStatus

        assert BaselineRunStatus.PENDING.value == "pending"
        assert BaselineRunStatus.IN_PROGRESS.value == "in_progress"
        assert BaselineRunStatus.COMPLETED.value == "completed"
        assert BaselineRunStatus.FAILED.value == "failed"
        assert BaselineRunStatus.OUTDATED.value == "outdated"

    def test_all_statuses_covered(self):
        from database.models.baseline_run_models import BaselineRunStatus

        statuses = {s.value for s in BaselineRunStatus}
        assert "pending" in statuses
        assert "in_progress" in statuses
        assert "completed" in statuses
        assert "failed" in statuses
        assert "outdated" in statuses


class TestBaselineAnalysisRunModel:
    def test_model_tablename(self):
        from database.models.baseline_run_models import BaselineAnalysisRun

        assert BaselineAnalysisRun.__tablename__ == "baseline_analysis_runs"

    def test_model_has_expected_columns(self):
        from database.models.baseline_run_models import BaselineAnalysisRun

        col_names = {c.name for c in BaselineAnalysisRun.__table__.columns}
        required = {
            "id",
            "project_id",
            "job_id",
            "status",
            "started_at",
            "completed_at",
            "baseline_id",
            "repo_full_name",
            "base_branch",
            "error_message",
            "summary_json",
            "created_at",
            "updated_at",
        }
        assert required.issubset(col_names)

    def test_repr(self):
        from database.models.baseline_run_models import BaselineAnalysisRun

        run = BaselineAnalysisRun()
        run.id = 99
        run.project_id = 5
        run.status = "completed"
        assert "99" in repr(run)
        assert "5" in repr(run)
        assert "completed" in repr(run)
