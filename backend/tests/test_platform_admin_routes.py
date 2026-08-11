"""
Tests for the platform-admin API: /v1/platform-admin/*

All routes require CTAdmin/CTSales/CTSupport; tests override require_platform_admin
via app.dependency_overrides and mock SessionLocal to avoid real DB.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.v1.routes.platform_admin import require_platform_admin

CT_ADMIN_USER = {
    "id": 1,
    "email": "ctadmin@cognitivtrust.com",
    "user_name": "CT Admin",
    "roles": ["CTAdmin"],
    "platform_role": "CTAdmin",
}

NORMAL_USER = {
    "id": 99,
    "email": "user@example.com",
    "user_name": "Normal User",
    "roles": [],
    "platform_role": None,
}

client = TestClient(app, raise_server_exceptions=False)


# ── fixtures ─────────────────────────────────────────────────────────


def _override_ct_admin():
    return CT_ADMIN_USER


def _setup_admin():
    app.dependency_overrides[require_platform_admin] = _override_ct_admin


def _teardown_admin():
    app.dependency_overrides.pop(require_platform_admin, None)


@contextmanager
def _admin_ctx():
    _setup_admin()
    try:
        yield
    finally:
        _teardown_admin()


def _mock_db_session():
    """Return a mock Session whose .query(...) chains return sensible defaults."""
    session = MagicMock()
    # Default chain: session.query(X).filter(Y).first() → None
    session.query.return_value.filter.return_value.first.return_value = None
    session.query.return_value.filter.return_value.scalar.return_value = 0
    session.query.return_value.filter.return_value.all.return_value = []
    session.query.return_value.count.return_value = 0
    session.query.return_value.all.return_value = []
    session.query.return_value.scalar.return_value = 0
    session.query.return_value.filter.return_value.filter.return_value.scalar.return_value = 0
    session.query.return_value.order_by.return_value.offset.return_value.limit.return_value.all.return_value = []
    session.query.return_value.filter.return_value.order_by.return_value.offset.return_value.limit.return_value.all.return_value = []
    session.query.return_value.filter.return_value.group_by.return_value.order_by.return_value.limit.return_value.all.return_value = []
    session.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
    return session


@contextmanager
def _mock_session_local(session=None):
    if session is None:
        session = _mock_db_session()
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    with patch("api.v1.routes.platform_admin.SessionLocal", return_value=ctx):
        yield session


# ── access control ────────────────────────────────────────────────────


class TestRequirePlatformAdmin:
    def test_normal_user_is_rejected(self):
        from services.rbac import get_current_user

        app.dependency_overrides[get_current_user] = lambda: NORMAL_USER
        try:
            r = client.get("/v1/platform-admin/stats")
            assert r.status_code == 403
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_ct_admin_role_allows_access(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/stats")
        assert r.status_code == 200

    def test_ct_sales_role_allows_access(self):
        def _sales():
            return {"id": 2, "roles": ["CTSales"], "platform_role": "CTSales"}

        app.dependency_overrides[require_platform_admin] = _sales
        try:
            with _mock_session_local():
                r = client.get("/v1/platform-admin/stats")
            assert r.status_code == 200
        finally:
            app.dependency_overrides.pop(require_platform_admin, None)


# ── /stats ────────────────────────────────────────────────────────────


class TestDashboardStats:
    def test_returns_expected_keys(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/stats")
        assert r.status_code == 200
        data = r.json()
        assert "total_organizations" in data
        assert "active_organizations" in data
        assert "total_users" in data
        assert "total_traces" in data

    def test_defaults_to_zero_counts(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/stats")
        assert r.status_code == 200
        data = r.json()
        assert data["total_organizations"] == 0
        assert data["total_users"] == 0


# ── /organizations ────────────────────────────────────────────────────


class TestListOrganizations:
    def test_returns_empty_list(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/organizations")
        assert r.status_code == 200
        data = r.json()
        assert data["organizations"] == []
        assert data["total"] == 0

    def test_pagination_params_accepted(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/organizations?limit=10&offset=5")
        assert r.status_code == 200
        data = r.json()
        assert data["limit"] == 10
        assert data["offset"] == 5


class TestGetOrganization:
    def test_returns_404_when_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/organizations/9999")
        assert r.status_code == 404

    def test_returns_org_data(self):
        mock_org = MagicMock()
        mock_org.id = 1
        mock_org.name = "Acme"
        mock_org.slug = "acme"
        mock_org.display_name = "Acme Corp"
        mock_org.description = None
        mock_org.status = "active"
        mock_org.subscription_tier = "pro"
        mock_org.features = {}
        mock_org.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)

        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_org
        session.query.return_value.filter.return_value.scalar.return_value = 3

        with _admin_ctx(), _mock_session_local(session):
            r = client.get("/v1/platform-admin/organizations/1")
        assert r.status_code == 200
        data = r.json()
        assert data["name"] == "Acme"
        assert data["status"] == "active"


class TestOnboardOrganization:
    def test_returns_409_if_slug_exists(self):
        mock_existing_org = MagicMock()
        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_existing_org

        with _admin_ctx(), _mock_session_local(session):
            r = client.post(
                "/v1/platform-admin/organizations/onboard",
                json={
                    "name": "Test Org",
                    "slug": "test-org",
                    "owner_email": "owner@test.com",
                },
            )
        assert r.status_code == 409

    def test_returns_404_if_owner_not_found(self):
        session = _mock_db_session()
        call_count = 0

        def first_side_effect():
            nonlocal call_count
            call_count += 1
            # First call (check slug): no existing org
            # Second call (find owner): no user
            return None

        session.query.return_value.filter.return_value.first.side_effect = first_side_effect

        with _admin_ctx(), _mock_session_local(session):
            r = client.post(
                "/v1/platform-admin/organizations/onboard",
                json={
                    "name": "New Org",
                    "slug": "new-org",
                    "owner_email": "missing@example.com",
                },
            )
        assert r.status_code == 404


class TestUpdateOrganization:
    def test_returns_404_when_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.patch(
                "/v1/platform-admin/organizations/9999",
                json={"status": "suspended"},
            )
        assert r.status_code == 404

    def test_updates_org_fields(self):
        mock_org = MagicMock()
        mock_org.id = 1
        mock_org.name = "Acme"
        mock_org.slug = "acme"
        mock_org.display_name = "Acme Corp"
        mock_org.description = None
        mock_org.status = "suspended"
        mock_org.subscription_tier = "pro"
        mock_org.features = {}
        mock_org.created_at = None

        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_org

        with _admin_ctx(), _mock_session_local(session):
            r = client.patch(
                "/v1/platform-admin/organizations/1",
                json={"status": "suspended"},
            )
        assert r.status_code == 200


class TestDeleteOrganization:
    def test_returns_404_when_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.delete("/v1/platform-admin/organizations/9999")
        assert r.status_code == 404

    def test_soft_deletes_org(self):
        mock_org = MagicMock()
        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_org

        with _admin_ctx(), _mock_session_local(session):
            r = client.delete("/v1/platform-admin/organizations/1")
        assert r.status_code == 200
        assert r.json()["status"] == "deleted"


# ── /organizations/{id}/subscription ────────────────────────────────


class TestGetSubscription:
    def test_returns_none_when_no_subscription(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/organizations/1/subscription")
        assert r.status_code == 200
        assert r.json()["subscription"] is None


class TestPatchSubscription:
    def test_returns_404_when_no_subscription(self):
        with _admin_ctx(), _mock_session_local():
            r = client.patch(
                "/v1/platform-admin/organizations/1/subscription",
                json={"status": "active"},
            )
        assert r.status_code == 404


# ── /organizations/{id}/features ─────────────────────────────────────


class TestGetOrgFeatures:
    def test_returns_404_when_org_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/organizations/9999/features")
        assert r.status_code == 404

    def test_returns_feature_map(self):
        mock_org = MagicMock()
        mock_org.features = {}
        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_org

        with _admin_ctx(), _mock_session_local(session):
            r = client.get("/v1/platform-admin/organizations/1/features")
        assert r.status_code == 200
        assert "features" in r.json()


class TestPatchOrgFeatures:
    def test_returns_404_when_org_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.patch(
                "/v1/platform-admin/organizations/9999/features",
                json={"features": {}},
            )
        assert r.status_code == 404


# ── /users ────────────────────────────────────────────────────────────


class TestListUsers:
    def test_returns_empty_list(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/users")
        assert r.status_code == 200
        data = r.json()
        assert data["users"] == []
        assert data["total"] == 0

    def test_search_param_accepted(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/users?search=alice")
        assert r.status_code == 200


class TestGetUser:
    def test_returns_404_when_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/users/9999")
        assert r.status_code == 404

    def test_returns_user_data(self):
        mock_user = MagicMock()
        mock_user.id = 42
        mock_user.email = "alice@example.com"
        mock_user.user_name = "alice"
        mock_user.auth_provider = "password"
        mock_user.is_active = True
        mock_user.is_verified = True
        mock_user.profile_data = {}
        mock_user.created_at = None
        mock_user.org_memberships = []

        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_user

        with _admin_ctx(), _mock_session_local(session):
            r = client.get("/v1/platform-admin/users/42")
        assert r.status_code == 200
        data = r.json()
        assert data["email"] == "alice@example.com"


class TestUpdateUserRoles:
    def test_returns_404_when_not_found(self):
        with _admin_ctx(), _mock_session_local():
            r = client.patch(
                "/v1/platform-admin/users/9999/roles",
                json={"platform_role": "CTAdmin"},
            )
        assert r.status_code == 404

    def test_invalid_platform_role_returns_400(self):
        mock_user = MagicMock()
        mock_user.profile_data = {}
        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_user

        with _admin_ctx(), _mock_session_local(session):
            r = client.patch(
                "/v1/platform-admin/users/1/roles",
                json={"platform_role": "NotARole"},
            )
        assert r.status_code == 400

    def test_valid_platform_role_accepted(self):
        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.email = "alice@example.com"
        mock_user.user_name = "alice"
        mock_user.auth_provider = "password"
        mock_user.is_active = True
        mock_user.is_verified = True
        mock_user.profile_data = {}
        mock_user.created_at = None

        session = _mock_db_session()
        session.query.return_value.filter.return_value.first.return_value = mock_user

        with _admin_ctx(), _mock_session_local(session):
            r = client.patch(
                "/v1/platform-admin/users/1/roles",
                json={"platform_role": "CTAdmin"},
            )
        assert r.status_code == 200


# ── /subscription-plans ───────────────────────────────────────────────


class TestListSubscriptionPlans:
    def test_returns_plans_list(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/subscription-plans")
        assert r.status_code == 200
        assert "plans" in r.json()


class TestBrainOutboxOps:
    def test_list_brain_outbox_returns_rows(self):
        mock_row = MagicMock()
        with (
            _admin_ctx(),
            _mock_session_local(),
            patch("api.v1.routes.platform_admin.list_outbox_events", return_value=([mock_row], 1)),
            patch(
                "api.v1.routes.platform_admin.serialize_outbox_event",
                return_value={"id": 7, "status": "dead_lettered"},
            ),
        ):
            r = client.get("/v1/platform-admin/brain-outbox?status=dead_lettered")
        assert r.status_code == 200
        data = r.json()
        assert data["total"] == 1
        assert data["events"][0]["id"] == 7

    def test_replay_brain_outbox_enqueues_dispatch(self):
        with (
            _admin_ctx(),
            _mock_session_local(),
            patch("api.v1.routes.platform_admin.requeue_outbox_events", return_value=[11, 12]),
            patch("api.v1.routes.platform_admin.enqueue_brain_outbox_dispatch_batch.delay") as mock_delay,
        ):
            r = client.post(
                "/v1/platform-admin/brain-outbox/replay",
                json={"outbox_ids": [11, 12], "dispatch": True},
            )
        assert r.status_code == 200
        assert r.json()["requeued"] == 2
        mock_delay.assert_called_once_with([11, 12])

    def test_backfill_brain_outbox_reports_created_ids(self):
        with (
            _admin_ctx(),
            _mock_session_local(),
            patch(
                "api.v1.routes.platform_admin.backfill_outbox_from_webhook_events",
                return_value={"scanned": 3, "created": 2, "existing": 1, "outbox_ids": [21, 22]},
            ),
            patch("api.v1.routes.platform_admin.enqueue_brain_outbox_dispatch_batch.delay") as mock_delay,
        ):
            r = client.post(
                "/v1/platform-admin/brain-outbox/backfill",
                json={"org_id": 7, "limit": 25, "dispatch": True},
            )
        assert r.status_code == 200
        assert r.json()["created"] == 2
        assert r.json()["dispatch_enqueued"] is True
        mock_delay.assert_called_once_with([21, 22])


# ── /usage-analytics ──────────────────────────────────────────────────


class TestUsageAnalytics:
    def test_returns_expected_structure(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/usage-analytics")
        assert r.status_code == 200
        data = r.json()
        assert "period_days" in data
        assert "total_traces" in data
        assert "by_organization" in data
        assert "by_agent" in data
        assert "by_verdict" in data

    def test_period_days_param_respected(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/usage-analytics?days=7")
        assert r.status_code == 200
        assert r.json()["period_days"] == 7

    def test_invalid_days_returns_422(self):
        with _admin_ctx(), _mock_session_local():
            r = client.get("/v1/platform-admin/usage-analytics?days=0")
        assert r.status_code == 422
