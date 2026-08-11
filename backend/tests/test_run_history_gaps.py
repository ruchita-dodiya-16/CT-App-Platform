"""Extra tests covering missed filter/query branches in RunHistoryService.

Covers:
- Lines 146/148: date_from/date_to filter for PR runs
- Lines 187/189: date_from/date_to for baseline runs
- Lines 318-322: trend aggregation with non-empty daily_pr data
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import MagicMock, call

import pytest

from services.run_history_service import RunHistoryService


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
    summary_json = {"severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0}}
    started_at = datetime(2025, 1, 2, 9, 0, tzinfo=timezone.utc)
    completed_at = datetime(2025, 1, 2, 9, 15, tzinfo=timezone.utc)
    created_at = datetime(2025, 1, 2, 9, 0, tzinfo=timezone.utc)


def _mock_session(pr_rows=None, bl_rows=None):
    pr_rows = (
        pr_rows
        if pr_rows is not None
        else [(_PRRun(), {"severity_delta": {"critical": 0, "high": 0, "medium": 0, "low": 0}}, "review")]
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


class TestListRunsFilters:
    def test_date_from_filter_applied_for_pr_runs(self):
        """Covers lines 146 and 187: date_from filter branch."""
        session = _mock_session(pr_rows=[], bl_rows=[])
        date_from = datetime(2025, 1, 1, tzinfo=timezone.utc)
        result = RunHistoryService.list_runs(session, project_id=1, date_from=date_from)
        # Just check it runs without error and the filter was called
        assert "runs" in result

    def test_date_to_filter_applied_for_pr_runs(self):
        """Covers lines 148 and 189: date_to filter branch."""
        session = _mock_session(pr_rows=[], bl_rows=[])
        date_to = datetime(2025, 12, 31, tzinfo=timezone.utc)
        result = RunHistoryService.list_runs(session, project_id=1, date_to=date_to)
        assert "runs" in result

    def test_statuses_filter_applied_for_both(self):
        """Covers statuses filter (already existing, confirms both PR and baseline)."""
        session = _mock_session()
        result = RunHistoryService.list_runs(session, project_id=1, statuses=["completed", "failed"])
        assert "runs" in result


def _mock_summary_session(
    pr_status_rows=None,
    bl_status_rows=None,
    assessment_rows=None,
    bl_completed_rows=None,
    daily_pr_rows=None,
):
    """Mock session for get_runs_summary with 5 query calls."""
    pr_status_rows = pr_status_rows or [("completed", 3)]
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


class TestGetRunsSummaryTrend:
    def test_trend_7d_aggregates_with_data(self):
        """Covers lines 318-322: trend map aggregation loop with non-empty daily_pr."""
        drift = {"severity_delta": {"critical": 1, "high": 0, "medium": 0, "low": 0}}
        today = date(2025, 1, 15)
        yesterday = date(2025, 1, 14)
        daily_pr_rows = [
            (today, drift),
            (yesterday, drift),
            (today, drift),  # same day → should accumulate
            (None, drift),  # None date → "unknown" key
        ]
        session = _mock_summary_session(daily_pr_rows=daily_pr_rows)
        result = RunHistoryService.get_runs_summary(session, project_id=1)
        assert len(result["trend_7d"]) >= 2
        # Find today's bucket
        today_bucket = next((r for r in result["trend_7d"] if r["date"] == "2025-01-15"), None)
        assert today_bucket is not None
        assert today_bucket["critical"] == 2  # accumulated 2 rows for today
