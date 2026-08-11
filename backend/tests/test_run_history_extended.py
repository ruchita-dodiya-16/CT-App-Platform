"""Extended tests for services.run_history_service.

Covers the real RunHistoryService.list_runs and get_runs_summary
methods by directly calling them with mock SQLAlchemy sessions.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from services.run_history_service import RunHistoryService

# ---------------------------------------------------------------------------
# Fake model rows
# ---------------------------------------------------------------------------


class _PRRun:
    id = 1
    project_id = 1
    pr_number = 42
    pr_title = "Fix auth"
    pr_author = "alice"
    repo_full_name = "org/repo"
    pr_url = "https://github.com/org/repo/pull/42"
    status = "completed"
    base_branch = "main"
    error_message = None
    started_at = datetime(2025, 1, 1, 10, 0, tzinfo=timezone.utc)
    completed_at = datetime(2025, 1, 1, 10, 5, tzinfo=timezone.utc)
    created_at = datetime(2025, 1, 1, 10, 0, tzinfo=timezone.utc)


class _BaselineRun:
    id = 2
    project_id = 1
    repo_full_name = "org/repo"
    base_branch = "main"
    status = "completed"
    error_message = None
    summary_json = {"severity_counts": {"critical": 0, "high": 1, "medium": 2, "low": 0}}
    started_at = datetime(2025, 1, 2, 9, 0, tzinfo=timezone.utc)
    completed_at = datetime(2025, 1, 2, 9, 15, tzinfo=timezone.utc)
    created_at = datetime(2025, 1, 2, 9, 0, tzinfo=timezone.utc)


def _mock_session(pr_rows=None, bl_rows=None):
    """Build a mock session that returns pr_rows for PR query, bl_rows for baseline."""
    pr_rows = (
        pr_rows
        if pr_rows is not None
        else [(_PRRun(), {"severity_delta": {"critical": 1, "high": 0, "medium": 0, "low": 0}}, "review")]
    )
    bl_rows = bl_rows if bl_rows is not None else [_BaselineRun()]

    session = MagicMock()
    call_n = [0]

    def _query(*args):
        q = MagicMock()
        q.outerjoin.return_value = q
        q.filter.return_value = q
        q.all.return_value = pr_rows if call_n[0] == 0 else bl_rows
        call_n[0] += 1
        return q

    session.query.side_effect = _query
    return session


# ---------------------------------------------------------------------------
# Tests for list_runs
# ---------------------------------------------------------------------------


class TestListRunsReal:
    def test_returns_both_categories_by_default(self):
        session = _mock_session()
        result = RunHistoryService.list_runs(session, project_id=1)
        assert result["total"] == 2
        types = {r["run_type"] for r in result["runs"]}
        assert types == {"pr", "baseline"}

    def test_pr_category_only(self):
        session = _mock_session(bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, category="pr")
        assert all(r["run_type"] == "pr" for r in result["runs"])

    def test_baseline_category_only(self):
        # When category=baseline, no PR query is made; only baseline
        session = _mock_session(pr_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, category="baseline")
        assert all(r["run_type"] == "baseline" for r in result["runs"])

    def test_pr_row_fields(self):
        session = _mock_session(bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, category="pr")
        row = result["runs"][0]
        assert row["run_type"] == "pr"
        assert row["pr_number"] == 42
        assert row["pr_title"] == "Fix auth"
        assert row["pr_author"] == "alice"
        assert row["repo_full_name"] == "org/repo"
        assert row["severity_counts"]["critical"] == 1
        assert row["summary_line"] == "1 critical"
        assert row["duration_ms"] == 300_000  # 5 min in ms
        assert row["recommendation_action"] == "review"

    def test_baseline_row_fields(self):
        # When category=baseline, only ONE query is issued (the baseline query).
        # Our mock returns pr_rows for call_n==0, so pass the baseline row there.
        bl = _BaselineRun()
        session = _mock_session(pr_rows=[bl], bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, category="baseline")
        row = result["runs"][0]
        assert row["run_type"] == "baseline"
        assert row["pr_number"] is None
        assert row["pr_title"] is None
        assert row["base_branch"] == "main"
        assert row["severity_counts"]["high"] == 1

    def test_pagination_limit_offset(self):
        # Create 5 PR rows
        drift = {"severity_delta": {"critical": 0, "high": 1, "medium": 0, "low": 0}}
        pr_rows = [(_PRRun(), drift, "review")] * 5
        session = _mock_session(pr_rows=pr_rows, bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, limit=2, offset=1)
        assert result["total"] == 5
        assert len(result["runs"]) == 2
        assert result["limit"] == 2
        assert result["offset"] == 1

    def test_sort_asc(self):
        now = datetime.now(timezone.utc)

        class Run1(_PRRun):
            created_at = now - timedelta(hours=2)

        class Run2(_PRRun):
            id = 2
            created_at = now - timedelta(hours=1)

        drift = {"severity_delta": {"critical": 0, "high": 0, "medium": 0, "low": 0}}
        pr_rows = [(Run1(), drift, None), (Run2(), drift, None)]
        session = _mock_session(pr_rows=pr_rows, bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, sort="created_at_asc")
        assert result["runs"][0]["created_at"] < result["runs"][1]["created_at"]

    def test_sort_desc(self):
        now = datetime.now(timezone.utc)

        class Run1(_PRRun):
            created_at = now - timedelta(hours=2)

        class Run2(_PRRun):
            id = 2
            created_at = now - timedelta(hours=1)

        drift = {"severity_delta": {"critical": 0, "high": 0, "medium": 0, "low": 0}}
        pr_rows = [(Run1(), drift, None), (Run2(), drift, None)]
        session = _mock_session(pr_rows=pr_rows, bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=1, sort="created_at_desc")
        assert result["runs"][0]["created_at"] >= result["runs"][1]["created_at"]

    def test_empty_project_returns_empty(self):
        session = _mock_session(pr_rows=[], bl_rows=[])
        result = RunHistoryService.list_runs(session, project_id=999)
        assert result["total"] == 0
        assert result["runs"] == []


# ---------------------------------------------------------------------------
# Tests for get_runs_summary
# ---------------------------------------------------------------------------


def _mock_summary_session(
    pr_status_rows=None,
    bl_status_rows=None,
    assessment_rows=None,
    bl_completed_rows=None,
    daily_pr_rows=None,
):
    """Mock session for get_runs_summary with 5 query calls."""
    pr_status_rows = pr_status_rows or [("completed", 3), ("failed", 1)]
    bl_status_rows = bl_status_rows or [("completed", 2)]
    assessment_rows = assessment_rows or []
    bl_completed_rows = bl_completed_rows or []
    daily_pr_rows = daily_pr_rows or []

    all_results = [
        pr_status_rows,
        bl_status_rows,
        assessment_rows,
        bl_completed_rows,
        daily_pr_rows,
    ]

    idx = [0]
    session = MagicMock()

    def _query(*args):
        q = MagicMock()
        q.filter.return_value = q
        q.join.return_value = q
        q.group_by.return_value = q
        q.label.return_value = q
        data = all_results[idx[0]] if idx[0] < len(all_results) else []
        q.all.return_value = data
        idx[0] += 1
        return q

    session.query.side_effect = _query
    return session


class TestGetRunsSummary:
    def test_by_status_aggregation(self):
        session = _mock_summary_session(
            pr_status_rows=[("completed", 5), ("failed", 2)],
            bl_status_rows=[("completed", 1)],
        )
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert result["by_status"]["completed"] == 1  # bl overrides pr in merge
        assert result["by_status"]["failed"] == 2

    def test_by_category_counts(self):
        session = _mock_summary_session(
            pr_status_rows=[("completed", 3)],
            bl_status_rows=[("completed", 2)],
        )
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert result["by_category"]["pr"] == 3
        assert result["by_category"]["baseline"] == 2

    def test_severity_totals_from_pr_assessments(self):
        drift = {"severity_delta": {"critical": 2, "high": 1, "medium": 0, "low": 0}}
        assessment_rows = [(drift,), (drift,)]  # 2 assessments
        session = _mock_summary_session(assessment_rows=assessment_rows)
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert result["severity_totals"]["critical"] == 4
        assert result["severity_totals"]["high"] == 2

    def test_severity_totals_fold_baseline(self):
        bl_run = MagicMock()
        bl_run.summary_json = {"severity_counts": {"critical": 0, "high": 3, "medium": 0, "low": 0}}
        session = _mock_summary_session(bl_completed_rows=[bl_run])
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert result["severity_totals"]["high"] == 3

    def test_trend_7d_empty_when_no_data(self):
        session = _mock_summary_session()
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert result["trend_7d"] == []

    def test_returns_required_keys(self):
        session = _mock_summary_session()
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        for key in ("by_status", "by_category", "severity_totals", "trend_7d"):
            assert key in result

    def test_custom_days_parameter(self):
        session = _mock_summary_session()
        # Just ensure no error with custom days
        result = RunHistoryService.get_runs_summary(session, project_id=1, days=60)
        assert "by_status" in result
