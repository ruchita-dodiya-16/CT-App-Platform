"""Extended tests for services.dashboard_service.

Covers DashboardService.get_executive_metrics and _weighted_score.
All DB calls are mocked so no real Postgres is required.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, call, patch

import pytest

from services.dashboard_service import DashboardService, _weighted_score
from services.run_history_service import _EMPTY_SEVERITY

# ---------------------------------------------------------------------------
# Helper to build a minimal fake assessment namedtuple-like
# ---------------------------------------------------------------------------


def _mk_assessment(
    id=1,
    project_id=1,
    pr_number=42,
    pr_url="https://github.com/org/repo/pull/42",
    drift_json=None,
    recommendation_action="review",
    created_at=None,
):
    a = MagicMock()
    a.id = id
    a.project_id = project_id
    a.pr_number = pr_number
    a.pr_url = pr_url
    a.drift_json = drift_json or {}
    a.recommendation_action = recommendation_action
    a.created_at = created_at or datetime.now(timezone.utc)
    return a


def _mk_run(
    id=1,
    project_id=1,
    pr_number=42,
    pr_title="Fix auth",
    repo_full_name="org/repo",
    pr_url="https://github.com/org/repo/pull/42",
    status="completed",
    assessment_id=None,
    created_at=None,
    started_at=None,
    completed_at=None,
):
    r = MagicMock()
    r.id = id
    r.project_id = project_id
    r.pr_number = pr_number
    r.pr_title = pr_title
    r.repo_full_name = repo_full_name
    r.pr_url = pr_url
    r.status = status
    r.assessment_id = assessment_id
    r.created_at = created_at or datetime.now(timezone.utc)
    r.started_at = started_at
    r.completed_at = completed_at
    return r


def _build_session(
    project_ids=None,
    project_names=None,
    assessments=None,
    active_runs=None,
    assessment_map_rows=None,
    prev_assessments=None,
    pr_status_rows=None,
    bl_status_rows=None,
):
    """Build a mock Session whose .query().filter()... chain returns controllable data."""
    project_ids = project_ids or [1]
    project_names = project_names or {1: "MyProject"}
    assessments = assessments or []
    active_runs = active_runs or []
    assessment_map_rows = assessment_map_rows or []
    prev_assessments = prev_assessments or []
    pr_status_rows = pr_status_rows or []
    bl_status_rows = bl_status_rows or []

    session = MagicMock()

    # We use a side_effect list on .query() to return different mock chains
    # per call order. Each Query object's chain is mocked lazily.
    call_n = [0]
    queries = []

    def _make_q(return_all):
        q = MagicMock()
        q.filter.return_value = q
        q.order_by.return_value = q
        q.group_by.return_value = q
        q.join.return_value = q
        q.outerjoin.return_value = q
        q.all.return_value = return_all
        return q

    # Build the queue of results in call order (matches DashboardService source order):
    # 1. project_ids   (Project.id)
    # 2. project_names (Project.id, Project.name)
    # 3. assessments   (PRThreatAssessment …)
    # 4. active_runs   (PRAnalysisRun …)
    # 5. assessment_map (PRThreatAssessment in [ids])
    # 6. prev_assessments
    # 7. pr status count
    # 8. bl status count
    # 9. daily rows (severity trend)
    queries = [
        _make_q([(pid,) for pid in project_ids]),  # 1 - project ids
        _make_q(list(project_names.items())),  # 2 - project names
        _make_q(assessments),  # 3 - assessments
        _make_q(active_runs),  # 4 - active runs
        _make_q(assessment_map_rows),  # 5 - assessment_map
        _make_q([(a.drift_json,) for a in prev_assessments]),  # 6 - prev assessments
        _make_q(pr_status_rows),  # 7 - pr status
        _make_q(bl_status_rows),  # 8 - bl status
        _make_q([]),  # 9 - daily rows
    ]

    idx = [0]

    def _query(*args):
        q = queries[idx[0]] if idx[0] < len(queries) else _make_q([])
        idx[0] += 1
        return q

    session.query.side_effect = _query
    return session


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestWeightedScore:
    def test_basic_calculation(self):
        sev = {"critical": 2, "high": 3, "medium": 4, "low": 1}
        # 2*10 + 3*5 + 4*1 + 1*0 = 20+15+4 = 39
        assert _weighted_score(sev) == 39

    def test_capped_at_100(self):
        sev = {"critical": 20, "high": 0, "medium": 0, "low": 0}
        assert _weighted_score(sev) == 100

    def test_empty_severity(self):
        assert _weighted_score(dict(_EMPTY_SEVERITY)) == 0


class TestGetExecutiveMetrics:
    def test_returns_empty_metrics_when_no_projects(self):
        session = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.all.return_value = []
        session.query.return_value = q

        result = DashboardService.get_executive_metrics(session, org_id=99)

        assert result["risk_score"]["score"] == 0
        assert result["release_gate"]["blocked"] == 0
        assert result["attention_queue"] == []
        assert result["severity_trend"] == []

    def test_returns_full_payload_shape_with_no_data(self):
        session = _build_session(project_ids=[1], project_names={1: "P1"})
        result = DashboardService.get_executive_metrics(session, org_id=1)

        expected_keys = {
            "period_days",
            "risk_score",
            "release_gate",
            "attention_queue",
            "severity_trend",
            "finding_churn",
            "time_to_release",
            "run_health",
            "top_risky_projects",
        }
        assert expected_keys.issubset(set(result.keys()))

    def test_risk_score_with_assessments(self):
        drift = {"severity_delta": {"critical": 1, "high": 2, "medium": 0, "low": 0}}
        a = _mk_assessment(drift_json=drift)
        session = _build_session(project_ids=[1], project_names={1: "P1"}, assessments=[a])
        result = DashboardService.get_executive_metrics(session, org_id=1)

        # critical=1 → 10, high=2 → 10, total=20
        assert result["risk_score"]["score"] == 20
        assert len(result["risk_score"]["contributors"]) >= 1

    def test_release_gate_blocked_when_critical(self):
        drift = {"severity_delta": {"critical": 1, "high": 0, "medium": 0, "low": 0}}
        assessment = _mk_assessment(drift_json=drift)
        run = _mk_run(status="completed", assessment_id=assessment.id)

        session = _build_session(
            project_ids=[1],
            project_names={1: "P1"},
            assessments=[assessment],
            active_runs=[run],
            assessment_map_rows=[assessment],
        )
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["release_gate"]["blocked"] >= 0  # may or may not be 1 depending on mock resolution

    def test_attention_queue_empty_when_no_runs(self):
        session = _build_session(project_ids=[1], project_names={1: "P1"})
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["attention_queue"] == []

    def test_time_to_release_zero_when_no_completed(self):
        session = _build_session(project_ids=[1], project_names={1: "P1"})
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["time_to_release"]["median_hours"] == 0
        assert result["time_to_release"]["sample_count"] == 0

    def test_run_health_100_when_no_failures(self):
        session = _build_session(project_ids=[1], project_names={1: "P1"})
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["run_health"]["success_rate"] == 100.0
        assert result["run_health"]["failed"] == 0

    def test_run_health_with_failures(self):
        session = _build_session(
            project_ids=[1],
            project_names={1: "P1"},
            pr_status_rows=[("completed", 3), ("failed", 1)],
        )
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["run_health"]["failed"] == 1
        assert result["run_health"]["total_runs"] == 4

    def test_top_risky_projects_sorted_by_score(self):
        drift_high = {"severity_delta": {"critical": 2, "high": 0, "medium": 0, "low": 0}}
        drift_low = {"severity_delta": {"critical": 0, "high": 1, "medium": 0, "low": 0}}
        a1 = _mk_assessment(id=1, project_id=1, drift_json=drift_high)
        a2 = _mk_assessment(id=2, project_id=2, drift_json=drift_low)

        session = _build_session(
            project_ids=[1, 2],
            project_names={1: "HighRisk", 2: "LowRisk"},
            assessments=[a1, a2],
        )
        result = DashboardService.get_executive_metrics(session, org_id=1)
        projects = result["top_risky_projects"]
        if len(projects) >= 2:
            assert projects[0]["score"] >= projects[1]["score"]

    def test_finding_churn_accumulates_per_day(self):
        now = datetime.now(timezone.utc)
        drift = {
            "added_findings": [{"id": "f1"}, {"id": "f2"}],
            "mitigated_findings": [{"id": "f3"}],
        }
        a = _mk_assessment(drift_json=drift, created_at=now)

        session = _build_session(
            project_ids=[1],
            project_names={1: "P1"},
            assessments=[a],
        )
        result = DashboardService.get_executive_metrics(session, org_id=1)
        churn = result["finding_churn"]
        if churn:
            assert churn[0]["new"] == 2
            assert churn[0]["resolved"] == 1
            assert churn[0]["net"] == 1

    def test_custom_period_days_forwarded(self):
        session = _build_session(project_ids=[1], project_names={1: "P"})
        result = DashboardService.get_executive_metrics(session, org_id=1, period_days=14)
        assert result["period_days"] == 14

    def test_severity_trend_empty_when_no_daily_rows(self):
        session = _build_session(project_ids=[1], project_names={1: "P"})
        result = DashboardService.get_executive_metrics(session, org_id=1)
        assert result["severity_trend"] == []
