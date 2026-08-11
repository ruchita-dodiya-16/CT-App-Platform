"""Tests for dashboard preferences API endpoints (Phase 3)."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.metrics_models import DashboardPreference

# ── Helpers ────────────────────────────────────────────────────────────────


def _auth_headers(client, test_user, test_org):
    """Return headers with a valid JWT for the test user/org."""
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


# ── GET preferences ────────────────────────────────────────────────────────


def test_get_preferences_default_em(client, test_user, test_org):
    """No saved prefs → should return EM persona defaults."""
    headers = _auth_headers(client, test_user, test_org)
    resp = client.get("/v1/metrics/dashboard/preferences", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "layout_json" in data
    assert "widgets_json" in data
    assert isinstance(data["layout_json"], list)
    assert isinstance(data["widgets_json"], list)


def test_get_preferences_returns_saved(client, db_session, test_user, test_org):
    """After saving prefs, GET should return the saved values."""
    headers = _auth_headers(client, test_user, test_org)

    body = {
        "dashboard_key": "engineering_metrics",
        "layout_json": [{"i": "w-1", "x": 0, "y": 0, "w": 4, "h": 3}],
        "widgets_json": [{"id": "w-1", "type": "impact_insights", "title": "AI Impact", "size": "medium"}],
        "groups_json": [{"id": "g-1", "title": "Key Metrics", "order": 0, "collapsed": False}],
        "persona": "em",
    }

    put_resp = client.put("/v1/metrics/dashboard/preferences", json=body, headers=headers)
    assert put_resp.status_code == 200

    get_resp = client.get("/v1/metrics/dashboard/preferences", headers=headers)
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["persona"] == "em"
    assert len(data["layout_json"]) == 1
    assert data["layout_json"][0]["i"] == "w-1"


# ── PUT preferences ────────────────────────────────────────────────────────


def test_put_preferences_creates_record(client, db_session, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    body = {
        "dashboard_key": "engineering_metrics",
        "layout_json": [{"i": "w-2", "x": 4, "y": 0, "w": 4, "h": 3}],
        "widgets_json": [{"id": "w-2", "type": "waste_report", "title": "Waste", "size": "large"}],
        "persona": "vp",
    }
    resp = client.put("/v1/metrics/dashboard/preferences", json=body, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["persona"] == "vp"
    assert data["is_default"] is False


def test_put_preferences_updates_existing(client, db_session, test_user, test_org):
    """Second PUT should update the existing record, not create a duplicate."""
    headers = _auth_headers(client, test_user, test_org)

    body1 = {
        "dashboard_key": "engineering_metrics",
        "layout_json": [{"i": "w-3", "x": 0, "y": 0, "w": 6, "h": 3}],
        "widgets_json": [],
        "persona": "em",
    }
    body2 = {**body1, "persona": "ciso"}

    client.put("/v1/metrics/dashboard/preferences", json=body1, headers=headers)
    client.put("/v1/metrics/dashboard/preferences", json=body2, headers=headers)

    rows = (
        db_session.query(DashboardPreference)
        .filter(
            DashboardPreference.user_id == test_user.id,
            DashboardPreference.org_id == test_org.id,
            DashboardPreference.dashboard_key == "engineering_metrics",
        )
        .all()
    )
    assert len(rows) == 1
    assert rows[0].persona == "ciso"


# ── POST reset ─────────────────────────────────────────────────────────────


def test_reset_preferences(client, db_session, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)

    # Save custom prefs first
    body = {
        "dashboard_key": "engineering_metrics",
        "layout_json": [{"i": "custom-w", "x": 0, "y": 0, "w": 12, "h": 4}],
        "widgets_json": [],
        "persona": "custom",
    }
    client.put("/v1/metrics/dashboard/preferences", json=body, headers=headers)

    # Reset to EM defaults
    reset_resp = client.post(
        "/v1/metrics/dashboard/preferences/reset?dashboard_key=engineering_metrics&persona=em",
        headers=headers,
    )
    assert reset_resp.status_code == 200
    data = reset_resp.json()
    assert data["persona"] == "em"
    # Custom record should be gone
    rows = (
        db_session.query(DashboardPreference)
        .filter(
            DashboardPreference.user_id == test_user.id,
            DashboardPreference.org_id == test_org.id,
        )
        .all()
    )
    assert len(rows) == 0


# ── GET widget catalog ─────────────────────────────────────────────────────


def test_get_widget_catalog(client, test_user, test_org):
    headers = _auth_headers(client, test_user, test_org)
    resp = client.get("/v1/metrics/dashboard/widget-catalog", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "widgets" in data
    assert data["total"] >= 20
    types = [w["type"] for w in data["widgets"]]
    assert "impact_insights" in types
    assert "waste_report" in types
    assert "defect_rate" in types
