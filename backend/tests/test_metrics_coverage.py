"""Coverage-boosting tests for metrics routes and dashboard_defaults.

Covers:
- get_spend_series
- list_developers
- list_teams
- get_org_team_metrics
- get_team_metrics (404 path)
- get_feature_metrics
- get_recent_prs
- get_dashboard_templates
- Dashboard view CRUD (list/create/update/delete)
- dashboard_defaults: all templates, seed_default_views, _slugify
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from api.app import app
from services.rbac import get_current_user

# ---------------------------------------------------------------------------
# Shared auth setup (mirrors test_metrics_api.py pattern)
# ---------------------------------------------------------------------------

ORG_ID = 42


@pytest.fixture
def authed_client(client):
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
    def _no_org_user():
        return {"id": 1, "email": "homeless@test.com"}

    app.dependency_overrides[get_current_user] = _no_org_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


_EM = "services.metrics.engineering_metrics"

# ---------------------------------------------------------------------------
# Spend series
# ---------------------------------------------------------------------------


class TestSpendSeriesEndpoint:
    @patch(
        f"{_EM}.compute_spend_time_series",
        return_value={"buckets": [], "total_cost_usd": 0.0},
    )
    def test_returns_200(self, mock_spend, authed_client):
        resp = authed_client.get("/v1/metrics/spend-series")
        assert resp.status_code == 200
        data = resp.json()
        assert "buckets" in data
        assert "total_cost_usd" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/spend-series")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# List developers
# ---------------------------------------------------------------------------


class TestListDevelopersEndpoint:
    def test_returns_200_empty_db(self, authed_client):
        """Empty org → returns empty developers list."""
        resp = authed_client.get("/v1/metrics/developers")
        assert resp.status_code == 200
        data = resp.json()
        assert "developers" in data
        assert "total" in data
        assert isinstance(data["developers"], list)

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/developers")
        assert resp.status_code == 403

    def test_search_param_accepted(self, authed_client):
        """Search param should be accepted without error."""
        resp = authed_client.get("/v1/metrics/developers?search=alice")
        assert resp.status_code == 200

    def test_limit_param_accepted(self, authed_client):
        resp = authed_client.get("/v1/metrics/developers?limit=10")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# List teams
# ---------------------------------------------------------------------------


class TestListTeamsEndpoint:
    def test_returns_200_empty_db(self, authed_client):
        resp = authed_client.get("/v1/metrics/teams")
        assert resp.status_code == 200
        data = resp.json()
        assert "teams" in data
        assert "total" in data
        assert isinstance(data["teams"], list)

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/teams")
        assert resp.status_code == 403

    def test_search_param_accepted(self, authed_client):
        resp = authed_client.get("/v1/metrics/teams?search=backend")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Org-wide team metrics
# ---------------------------------------------------------------------------


class TestOrgTeamMetricsEndpoint:
    def test_returns_200(self, authed_client):
        resp = authed_client.get("/v1/metrics/team/_all")
        assert resp.status_code == 200
        data = resp.json()
        assert "member_count" in data
        assert "total_traces" in data
        assert "total_spend_usd" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/team/_all")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Team metrics (specific team — 404 for unknown)
# ---------------------------------------------------------------------------


class TestTeamMetricsEndpoint:
    def test_200_for_unknown_team_with_zero_stats(self, authed_client):
        """Unknown team returns 200 with zero aggregates (no 404)."""
        resp = authed_client.get("/v1/metrics/team/99999")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_traces" in data
        assert data["total_traces"] == 0

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/team/1")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Feature metrics
# ---------------------------------------------------------------------------


class TestFeatureMetricsEndpoint:
    def test_returns_200_empty_db(self, authed_client):
        resp = authed_client.get("/v1/metrics/feature/PROJ-999")
        assert resp.status_code == 200
        data = resp.json()
        assert "feature_tag" in data

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/feature/PROJ-999")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Recent PRs
# ---------------------------------------------------------------------------


class TestRecentPRsEndpoint:
    def test_returns_200(self, authed_client):
        resp = authed_client.get("/v1/metrics/pr-lineage/recent")
        assert resp.status_code == 200
        data = resp.json()
        assert "prs" in data
        assert isinstance(data["prs"], list)

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/pr-lineage/recent")
        assert resp.status_code == 403

    def test_limit_param_accepted(self, authed_client):
        resp = authed_client.get("/v1/metrics/pr-lineage/recent?limit=5")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Dashboard templates
# ---------------------------------------------------------------------------


class TestDashboardTemplatesEndpoint:
    def test_returns_200_with_templates(self, authed_client):
        resp = authed_client.get("/v1/metrics/dashboard/templates")
        assert resp.status_code == 200
        data = resp.json()
        assert "templates" in data
        assert len(data["templates"]) >= 4
        keys = [t["key"] for t in data["templates"]]
        assert "engineering" in keys
        assert "management" in keys
        assert "security" in keys

    def test_requires_org_id(self, no_org_client):
        resp = no_org_client.get("/v1/metrics/dashboard/templates")
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Dashboard views CRUD
# Needs real org/user in DB — reuse the JWT helper from preferences tests.
# ---------------------------------------------------------------------------


def _auth_headers(client, test_user, test_org):
    import os

    import jwt as pyjwt

    secret = os.environ.get("JWT_SECRET", "test_secret")
    token = pyjwt.encode(
        {
            "sub": str(test_user.id),
            "email": test_user.email,
            "user_name": getattr(test_user, "user_name", "Test User"),
            "roles": [],
            "org_id": test_org.id,
            "org_role": "admin",
            "exp": datetime.now(timezone.utc) + timedelta(days=1),
        },
        secret,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


def test_list_views_returns_200(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    resp = client.get("/v1/metrics/dashboard/views", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "org_views" in data or "views" in data or "total" in data


def test_list_views_requires_org_id(client):
    from api.app import app
    from services.rbac import get_current_user

    def _no_org():
        return {"id": 1, "email": "x@x.com"}

    app.dependency_overrides[get_current_user] = _no_org
    resp = client.get("/v1/metrics/dashboard/views")
    app.dependency_overrides.pop(get_current_user, None)
    assert resp.status_code == 403


def test_create_and_delete_view(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    body = {
        "label": "Coverage Test View",
        "icon": "Code2",
        "scope": "personal",
        "template_key": "engineering",
    }
    create_resp = client.post("/v1/metrics/dashboard/views", json=body, headers=headers)
    assert create_resp.status_code in (200, 201)
    data = create_resp.json()
    assert data.get("label") == "Coverage Test View"
    view_id = data["id"]

    # Delete it
    del_resp = client.delete(f"/v1/metrics/dashboard/views/{view_id}", headers=headers)
    assert del_resp.status_code in (200, 204)


def test_create_view_missing_label_returns_422(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    resp = client.post("/v1/metrics/dashboard/views", json={}, headers=headers)
    assert resp.status_code == 422


def test_create_view_requires_org_id(client):
    from api.app import app
    from services.rbac import get_current_user

    def _no_org():
        return {"id": 1, "email": "x@x.com"}

    app.dependency_overrides[get_current_user] = _no_org
    resp = client.post(
        "/v1/metrics/dashboard/views",
        json={"label": "X", "scope": "org", "template_key": "engineering"},
    )
    app.dependency_overrides.pop(get_current_user, None)
    assert resp.status_code == 403


def test_delete_nonexistent_view_returns_404(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    resp = client.delete("/v1/metrics/dashboard/views/999999", headers=headers)
    assert resp.status_code == 404


def test_update_view(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    # Create first
    create_resp = client.post(
        "/v1/metrics/dashboard/views",
        json={"label": "View To Update", "scope": "personal", "template_key": "engineering"},
        headers=headers,
    )
    assert create_resp.status_code in (200, 201)
    view_id = create_resp.json()["id"]

    # Update label
    update_resp = client.put(
        f"/v1/metrics/dashboard/views/{view_id}",
        json={"label": "Updated Label"},
        headers=headers,
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["label"] == "Updated Label"


def test_update_nonexistent_view_returns_404(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    resp = client.put(
        "/v1/metrics/dashboard/views/999999",
        json={"label": "Updated"},
        headers=headers,
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# dashboard_defaults: pure unit tests for all template functions
# ---------------------------------------------------------------------------


class TestDashboardDefaults:
    def test_engineering_template_structure(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("engineering")
        assert "layout" in t
        assert "widgets" in t
        assert "groups" in t
        assert len(t["widgets"]) > 0
        assert len(t["layout"]) == len(t["widgets"])
        assert t["template_key"] == "engineering"

    def test_management_template_structure(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("management")
        assert "layout" in t
        assert "widgets" in t
        assert len(t["widgets"]) > 0
        assert t["template_key"] == "management"

    def test_security_template_structure(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("security")
        assert "layout" in t
        assert "widgets" in t
        assert len(t["widgets"]) > 0
        assert t["template_key"] == "security"

    def test_executive_template_structure(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("executive")
        assert "layout" in t
        assert "widgets" in t
        assert len(t["widgets"]) <= 6, "Executive template should have max 6 tiles"
        assert t["template_key"] == "executive"

    def test_blank_template_structure(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("blank")
        assert t["layout"] == []
        assert t["widgets"] == []
        assert t["groups"] == []

    def test_unknown_template_falls_back_to_engineering(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template("nonexistent_key")
        assert t["template_key"] == "engineering"

    def test_none_template_falls_back_to_engineering(self):
        from services.metrics.dashboard_defaults import get_template

        t = get_template(None)
        assert t["template_key"] == "engineering"

    def test_get_persona_default_em(self):
        from services.metrics.dashboard_defaults import get_persona_default

        t = get_persona_default("em")
        assert t["persona"] == "em"
        assert t["template_key"] == "engineering"

    def test_get_persona_default_vp(self):
        from services.metrics.dashboard_defaults import get_persona_default

        t = get_persona_default("vp")
        assert t["persona"] == "vp"
        assert t["template_key"] == "management"

    def test_get_persona_default_ciso(self):
        from services.metrics.dashboard_defaults import get_persona_default

        t = get_persona_default("ciso")
        assert t["persona"] == "ciso"
        assert t["template_key"] == "security"

    def test_slugify_basic(self):
        from services.metrics.dashboard_defaults import _slugify

        assert _slugify("Engineering") == "engineering"
        assert _slugify("My Custom View") == "my-custom-view"
        assert _slugify("  spaces  ") == "spaces"

    def test_slugify_special_chars(self):
        from services.metrics.dashboard_defaults import _slugify

        assert _slugify("Q&A Board!") == "qa-board"

    def test_slugify_empty_returns_view(self):
        from services.metrics.dashboard_defaults import _slugify

        assert _slugify("") == "view"
        assert _slugify("---") == "view"

    def test_all_templates_have_valid_widget_types(self):
        from services.metrics.dashboard_defaults import WIDGET_CATALOG_BY_TYPE, get_template

        for key in ("engineering", "management", "security", "executive"):
            t = get_template(key)
            for w in t["widgets"]:
                assert w["type"] in WIDGET_CATALOG_BY_TYPE, (
                    f"Widget type {w['type']!r} in {key!r} template not in WIDGET_CATALOG"
                )

    def test_seed_default_views_creates_views(self):
        """seed_default_views creates views when none exist."""

        from services.metrics.dashboard_defaults import seed_default_views

        db = MagicMock()
        # Simulate no existing views
        db.query.return_value.filter.return_value.count.return_value = 0
        db.flush = MagicMock()

        views = seed_default_views(db, org_id=1, created_by_user_id=1)
        # Should add 4 views (engineering, management, security, executive)
        assert db.add.call_count == 4
        assert len(views) == 4

    def test_seed_default_views_skips_when_views_exist(self):
        """seed_default_views is a no-op when org already has views."""

        from services.metrics.dashboard_defaults import seed_default_views

        db = MagicMock()
        db.query.return_value.filter.return_value.count.return_value = 2

        views = seed_default_views(db, org_id=1, created_by_user_id=1)
        db.add.assert_not_called()
        assert views == []
