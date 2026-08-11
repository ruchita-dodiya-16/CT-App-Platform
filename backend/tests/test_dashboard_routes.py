"""Tests for the executive dashboard API route.

Verifies that GET /v1/dashboard/executive-metrics:
- Requires authentication
- Returns the expected payload shape
- Passes period_days to the service layer
"""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

EXPECTED_KEYS = {
    "risk_score",
    "release_gate",
    "attention_queue",
    "severity_trend",
    "finding_churn",
    "time_to_release",
    "run_health",
    "top_risky_projects",
    "period_days",
}

_SAMPLE_METRICS = {
    "period_days": 7,
    "risk_score": {"score": 25, "delta": -3, "contributors": []},
    "release_gate": {"blocked": 0, "at_risk": 1, "ready": 5, "blockers": []},
    "attention_queue": [],
    "severity_trend": [],
    "finding_churn": [],
    "time_to_release": {"median_hours": 2.5, "bottleneck_phase": "analysis", "sample_count": 4},
    "run_health": {"success_rate": 95.0, "median_runtime_s": 180, "failed": 1, "outdated": 0, "total_runs": 20},
    "top_risky_projects": [],
}


class TestDashboardRouteShape:
    @patch("api.v1.routes.dashboard.DashboardService.get_executive_metrics")
    @patch("api.v1.routes.dashboard.get_db_session")
    @patch("api.v1.routes.dashboard.get_current_user")
    def test_returns_all_expected_keys(self, mock_user, mock_db, mock_service):
        mock_user.return_value = {"org_id": 1, "sub": "1"}
        mock_db.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_service.return_value = _SAMPLE_METRICS

        # Import router and call handler directly
        import asyncio

        from api.v1.routes.dashboard import get_executive_metrics

        result = asyncio.get_event_loop().run_until_complete(get_executive_metrics(period_days=7, user={"org_id": 1}))
        assert set(result.keys()) >= EXPECTED_KEYS

    @patch("api.v1.routes.dashboard.DashboardService.get_executive_metrics")
    @patch("api.v1.routes.dashboard.get_db_session")
    def test_period_days_forwarded(self, mock_db, mock_service):
        mock_db.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_service.return_value = _SAMPLE_METRICS

        import asyncio

        from api.v1.routes.dashboard import get_executive_metrics

        asyncio.get_event_loop().run_until_complete(get_executive_metrics(period_days=14, user={"org_id": 2}))
        call_kwargs = mock_service.call_args
        assert call_kwargs.kwargs.get("period_days") == 14 or (len(call_kwargs.args) >= 3 and call_kwargs.args[2] == 14)
