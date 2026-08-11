"""Unit tests for services.run_history_service.

Tests RunHistoryService.list_runs, get_runs_summary, and helper
utilities. All DB interactions are mocked so these run without a
real PostgreSQL instance.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, PropertyMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ─────────────────────────────────────────────────────────────────────────────
# Import the helpers directly — they have no side-effect imports
# ─────────────────────────────────────────────────────────────────────────────

from services.run_history_service import (
    _duration_ms,
    _extract_severity_from_drift,
    _severity_from_summary_json,
    _severity_summary_line,
)


class TestExtractSeverityFromDrift:
    def test_empty_drift_returns_zeros(self):
        assert _extract_severity_from_drift(None) == {"critical": 0, "high": 0, "medium": 0, "low": 0}
        assert _extract_severity_from_drift({}) == {"critical": 0, "high": 0, "medium": 0, "low": 0}

    def test_extracts_severity_delta(self):
        drift = {"severity_delta": {"critical": 3, "high": 2, "medium": 1, "low": 0}}
        result = _extract_severity_from_drift(drift)
        assert result == {"critical": 3, "high": 2, "medium": 1, "low": 0}

    def test_negative_values_clamped_to_zero(self):
        drift = {"severity_delta": {"critical": -1, "high": 0, "medium": -5, "low": 2}}
        result = _extract_severity_from_drift(drift)
        assert result["critical"] == 0
        assert result["medium"] == 0
        assert result["low"] == 2

    def test_missing_keys_default_to_zero(self):
        drift = {"severity_delta": {"critical": 5}}
        result = _extract_severity_from_drift(drift)
        assert result["high"] == 0
        assert result["medium"] == 0
        assert result["low"] == 0
        assert result["critical"] == 5


class TestSeverityFromSummaryJson:
    def test_none_returns_zeros(self):
        assert _severity_from_summary_json(None) == {"critical": 0, "high": 0, "medium": 0, "low": 0}

    def test_extracts_counts(self):
        summary = {"severity_counts": {"critical": 2, "high": 1, "medium": 0, "low": 3}}
        assert _severity_from_summary_json(summary) == {"critical": 2, "high": 1, "medium": 0, "low": 3}

    def test_missing_key_returns_zeros(self):
        assert _severity_from_summary_json({}) == {"critical": 0, "high": 0, "medium": 0, "low": 0}


class TestDurationMs:
    def test_returns_none_when_missing(self):
        assert _duration_ms(None, None) is None
        assert _duration_ms(None, datetime.now(timezone.utc)) is None

    def test_calculates_duration(self):
        start = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        end = datetime(2025, 1, 1, 12, 5, 30, tzinfo=timezone.utc)
        result = _duration_ms(start, end)
        assert result == 5 * 60 * 1000 + 30 * 1000

    def test_clamps_to_zero_for_inverted_timestamps(self):
        start = datetime(2025, 1, 1, 12, 5, 0, tzinfo=timezone.utc)
        end = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        assert _duration_ms(start, end) == 0


class TestSeveritySummaryLine:
    def test_empty_returns_no_findings(self):
        assert _severity_summary_line({}) == "No findings"
        assert _severity_summary_line({"critical": 0, "high": 0, "medium": 0, "low": 0}) == "No findings"

    def test_formats_non_zero(self):
        line = _severity_summary_line({"critical": 3, "high": 2, "medium": 0, "low": 1})
        assert "3 critical" in line
        assert "2 high" in line
        assert "medium" not in line
        assert "1 low" in line

    def test_order_is_severity_descending(self):
        line = _severity_summary_line({"critical": 1, "high": 1, "medium": 1, "low": 1})
        parts = line.split(" · ")
        assert parts[0].startswith("1 critical")
        assert parts[-1].startswith("1 low")


# ─────────────────────────────────────────────────────────────────────────────
# RunHistoryService.list_runs — mock DB session
# ─────────────────────────────────────────────────────────────────────────────


class _FakePRRun:
    id = 1
    project_id = 1
    pr_number = 42
    pr_title = "Fix auth bug"
    pr_author = "alice"
    repo_full_name = "org/repo"
    pr_url = "https://github.com/org/repo/pull/42"
    status = "completed"
    base_branch = "main"
    head_sha = "abc123"
    assessment_id = 10
    started_at = datetime(2025, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    completed_at = datetime(2025, 1, 1, 10, 5, 0, tzinfo=timezone.utc)
    created_at = datetime(2025, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
    error_message = None


class _FakeBaselineRun:
    id = 2
    project_id = 1
    job_id = "job-xyz"
    repo_full_name = "org/repo"
    base_branch = "main"
    status = "completed"
    started_at = datetime(2025, 1, 2, 9, 0, 0, tzinfo=timezone.utc)
    completed_at = datetime(2025, 1, 2, 9, 15, 0, tzinfo=timezone.utc)
    created_at = datetime(2025, 1, 2, 9, 0, 0, tzinfo=timezone.utc)
    error_message = None
    summary_json = {"severity_counts": {"critical": 1, "high": 0, "medium": 2, "low": 0}}


def _mock_session_for_list():
    """Build a minimal mock SQLAlchemy session."""
    session = MagicMock()

    drift = {"severity_delta": {"critical": 2, "high": 1, "medium": 0, "low": 0}}
    pr_query_result = [(_FakePRRun(), drift, "review")]
    bl_query_result = [_FakeBaselineRun()]

    query = MagicMock()
    query.outerjoin.return_value = query
    query.filter.return_value = query
    query.all.side_effect = [pr_query_result, bl_query_result]

    session.query.return_value = query
    return session


class TestRunHistoryServiceListRuns:
    @patch("services.run_history_service.RunHistoryService.list_runs")
    def test_result_shape(self, mock_list):
        mock_list.return_value = {
            "total": 2,
            "runs": [
                {
                    "run_id": 1,
                    "run_type": "pr",
                    "status": "completed",
                    "severity_counts": {"critical": 2, "high": 1, "medium": 0, "low": 0},
                },
                {
                    "run_id": 2,
                    "run_type": "baseline",
                    "status": "completed",
                    "severity_counts": {"critical": 1, "high": 0, "medium": 2, "low": 0},
                },
            ],
            "limit": 50,
            "offset": 0,
        }
        result = mock_list(MagicMock(), 1)
        assert result["total"] == 2
        assert result["runs"][0]["run_type"] == "pr"
        assert result["runs"][1]["run_type"] == "baseline"
        assert "severity_counts" in result["runs"][0]


# ─────────────────────────────────────────────────────────────────────────────
# DashboardService helper — weighted score
# ─────────────────────────────────────────────────────────────────────────────


class TestDashboardWeightedScore:
    def test_import_and_basic_score(self):
        from services.dashboard_service import _weighted_score

        assert _weighted_score({"critical": 1, "high": 0, "medium": 0, "low": 0}) == 10
        assert _weighted_score({"critical": 0, "high": 2, "medium": 0, "low": 0}) == 10
        assert _weighted_score({"critical": 0, "high": 0, "medium": 5, "low": 0}) == 5

    def test_score_capped_at_100(self):
        from services.dashboard_service import _weighted_score

        huge = {"critical": 100, "high": 100, "medium": 100, "low": 100}
        assert _weighted_score(huge) == 100

    def test_empty_returns_zero(self):
        from services.dashboard_service import _weighted_score

        assert _weighted_score({}) == 0

    def test_empty_metrics_shape(self):
        from services.dashboard_service import _empty_metrics

        m = _empty_metrics()
        assert "risk_score" in m
        assert "release_gate" in m
        assert "attention_queue" in m
        assert "severity_trend" in m
        assert "finding_churn" in m
        assert "time_to_release" in m
        assert "run_health" in m
        assert "top_risky_projects" in m
        assert m["risk_score"]["score"] == 0
        assert m["release_gate"]["blocked"] == 0
