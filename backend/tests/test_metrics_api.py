"""Tests for Phase 2 metrics API endpoints.

Pattern: use app.dependency_overrides to inject a fake user with org_id,
then patch at the service layer so no real DB queries run.
"""

from unittest.mock import MagicMock, patch

import pytest

from api.app import app
from services.rbac import get_current_user

# ---------------------------------------------------------------------------
# Auth fixtures
# ---------------------------------------------------------------------------

ORG_ID = 42


@pytest.fixture
def authed_client(client):
    """TestClient with org_id so all metrics endpoints pass auth."""

    def _fake_user():
        return {
            "id": 1,
            "email": "dev@test.com",
            "user_name": "Dev Test",
            "is_active": True,
            "org_id": ORG_ID,
        }

    app.dependency_overrides[get_current_user] = _fake_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def no_org_client(client):
    """TestClient without org_id — should get 403 on org-scoped endpoints."""

    def _no_org_user():
        return {"id": 1, "email": "homeless@test.com"}

    app.dependency_overrides[get_current_user] = _no_org_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Engineering overview
# ---------------------------------------------------------------------------

_EM = "services.metrics.engineering_metrics"


class TestEngineeringMetricsEndpoint:
    def test_returns_200(self, authed_client):
        """Engineering endpoint returns 200 with required top-level keys."""
        resp = authed_client.get("/v1/metrics/engineering")
        assert resp.status_code == 200
        data = resp.json()
        assert "impact" in data
        assert "workflow" in data
        assert "spend" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/engineering")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Waste report
# ---------------------------------------------------------------------------


class TestWasteReportEndpoint:
    @patch("services.metrics.waste_detection.run_waste_scan", return_value=[])
    def test_returns_200(self, mock_scan, authed_client):
        resp = authed_client.get("/v1/metrics/waste-report")
        assert resp.status_code == 200
        data = resp.json()
        assert "patterns" in data
        assert "total_estimated_waste_usd" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/waste-report")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Pre-PR
# ---------------------------------------------------------------------------


class TestPrePREndpoint:
    @patch(f"{_EM}.compute_pre_pr_metrics", return_value={"trace_count": 5})
    def test_returns_200(self, mock_compute, authed_client):
        resp = authed_client.get("/v1/metrics/pre-pr")
        assert resp.status_code == 200
        data = resp.json()
        assert "trace_count" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/pre-pr")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Post-PR
# ---------------------------------------------------------------------------


class TestPostPREndpoint:
    @patch(f"{_EM}.compute_post_pr_metrics", return_value={"trace_count": 3})
    def test_returns_200(self, mock_compute, authed_client):
        resp = authed_client.get("/v1/metrics/post-pr")
        assert resp.status_code == 200
        data = resp.json()
        assert "trace_count" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/post-pr")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Lead time
# ---------------------------------------------------------------------------


class TestLeadTimeEndpoint:
    @patch(
        f"{_EM}.compute_lead_time",
        return_value={"avg_lead_time_hours": 24.0, "deployed_pr_count": 5},
    )
    def test_returns_200(self, mock_lead, authed_client):
        resp = authed_client.get("/v1/metrics/lead-time")
        assert resp.status_code == 200
        data = resp.json()
        assert "avg_lead_time_hours" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/lead-time")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Code attribution
# ---------------------------------------------------------------------------


class TestCodeAttributionEndpoint:
    def test_returns_200_empty_db(self, authed_client):
        """Attribution endpoint queries DB directly — empty DB returns zeros."""
        resp = authed_client.get("/v1/metrics/code-attribution")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_attributions" in data
        assert "ai_ratio" in data
        assert data["total_attributions"] == 0

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/code-attribution")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Developer detail
# ---------------------------------------------------------------------------


class TestDeveloperEndpoint:
    def test_returns_200_empty_db(self, authed_client):
        """Developer endpoint queries DB — unknown user returns empty metrics."""
        resp = authed_client.get("/v1/metrics/developer/9999")
        assert resp.status_code == 200
        data = resp.json()
        assert data["user_id"] == 9999
        assert data["trace_count"] == 0

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/developer/1")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Session detail (404 expected for non-existent session)
# ---------------------------------------------------------------------------


class TestSessionDetailEndpoint:
    def test_404_for_missing_session(self, authed_client):
        resp = authed_client.get("/v1/metrics/session/no-such-conv")
        assert resp.status_code == 404

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/session/conv-1")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Feature lineage
# ---------------------------------------------------------------------------


class TestFeatureLineageEndpoint:
    def test_returns_200_for_feature(self, authed_client):
        """Feature lineage endpoint returns 200 with empty chain for new feature."""
        resp = authed_client.get("/v1/metrics/feature/PROJ-123/lineage")
        assert resp.status_code == 200
        data = resp.json()
        assert data["feature_tag"] == "PROJ-123"
        assert "links" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get(
            "/v1/metrics/feature/PROJ-123/lineage",
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# PR lineage (404 for unknown PR)
# ---------------------------------------------------------------------------


class TestPRLineageEndpoint:
    def test_404_for_missing_pr(self, authed_client):
        resp = authed_client.get("/v1/metrics/pr-lineage/99999")
        assert resp.status_code == 404

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/pr-lineage/1")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# PR lifecycle (404 for unknown PR)
# ---------------------------------------------------------------------------


class TestPRLifecycleEndpoint:
    @patch(
        "services.metrics.pr_lifecycle_metrics.compute_pr_lifecycle",
        return_value=None,
    )
    def test_404_when_no_pr(self, mock_compute, authed_client):
        resp = authed_client.get("/v1/metrics/pr-lifecycle/99999")
        assert resp.status_code == 404

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/pr-lifecycle/1")
        assert resp.status_code == 403
