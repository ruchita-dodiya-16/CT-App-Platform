"""Targeted coverage tests for environment + invitation endpoints in
api/v1/routes/organizations.py.

Covers:
- _build_env_list helper (custom order, no order, missing values)
- GET  /{org_id}/environments
- PATCH /{org_id}/environments  (custom envs + env_order)
- POST /{org_id}/invitations     (invite_member)
- GET  /invitations/{token}      (get_invitation)
- POST /invitations/{token}/accept (accept_invitation)
- GET  /{org_id}/invitations     (list_invitations)
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import OrgMemberContext, get_current_user

client = TestClient(app, raise_server_exceptions=False)

# Organizations router is mounted at /v1/organizations
BASE = "/v1/organizations"

MOCK_USER = {
    "id": 10,
    "email": "tester@example.com",
    "user_name": "Tester",
    "org_id": 1,
    "roles": [],
}


def _org(id=1, settings=None):
    o = MagicMock()
    o.id = id
    o.name = "Acme Corp"
    o.display_name = "Acme Corp"
    o.slug = "acme"
    o.status = "active"
    o.settings = settings if settings is not None else {}
    o.features = {}
    o.subscription_tier = "free"
    o.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return o


def _mock_member(role="owner"):
    m = MagicMock()
    m.role = role
    m.is_active = True
    m.organization_id = 1
    m.user_id = 10
    return m


def _ctx(role="owner"):
    return OrgMemberContext(MOCK_USER, _mock_member(role), 1)


@contextmanager
def _auth(role="owner"):
    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    with (
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=_mock_member(role),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ):
        yield
    app.dependency_overrides.pop(get_current_user, None)


# ─── _build_env_list helper (unit-tested directly) ───────────────────────────

from api.v1.routes.organizations import _DEFAULT_ENVIRONMENTS, _build_env_list


class TestBuildEnvList:
    def test_returns_defaults_when_no_settings(self):
        result = _build_env_list({})
        values = [e["value"] for e in result]
        for d in _DEFAULT_ENVIRONMENTS:
            assert d["value"] in values

    def test_appends_custom_envs(self):
        settings = {"custom_environments": [{"value": "qa", "label": "QA"}]}
        result = _build_env_list(settings)
        values = [e["value"] for e in result]
        assert "qa" in values

    def test_applies_env_order(self):
        settings = {
            "custom_environments": [],
            "env_order": ["staging", "production", "development", "testing"],
        }
        result = _build_env_list(settings)
        result_values = [e["value"] for e in result]
        assert result_values.index("staging") < result_values.index("production")
        assert result_values.index("production") < result_values.index("development")

    def test_unknown_values_in_order_go_to_end(self):
        settings = {
            "custom_environments": [],
            "env_order": ["staging", "nonexistent"],
        }
        result = _build_env_list(settings)
        assert result[0]["value"] == "staging"

    def test_none_settings(self):
        result = _build_env_list(None)
        assert isinstance(result, list)
        assert len(result) >= 4


# ─── GET /{org_id}/environments ───────────────────────────────────────────────


class TestListEnvironments:
    def test_returns_default_envs(self):
        org = _org(settings={})
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org,
            ):
                resp = client.get(f"{BASE}/1/environments")
        assert resp.status_code == 200
        data = resp.json()
        assert "environments" in data
        values = [e["value"] for e in data["environments"]]
        assert "development" in values
        assert "staging" in values

    def test_returns_custom_envs(self):
        org = _org(settings={"custom_environments": [{"value": "qa", "label": "QA"}]})
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org,
            ):
                resp = client.get(f"{BASE}/1/environments")
        assert resp.status_code == 200
        values = [e["value"] for e in resp.json()["environments"]]
        assert "qa" in values

    def test_404_when_org_not_found(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=None,
            ):
                resp = client.get(f"{BASE}/99/environments")
        assert resp.status_code == 404

    def test_respects_stored_order(self):
        settings = {
            "custom_environments": [],
            "env_order": ["production", "development", "staging", "testing"],
        }
        org = _org(settings=settings)
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org,
            ):
                resp = client.get(f"{BASE}/1/environments")
        assert resp.status_code == 200
        values = [e["value"] for e in resp.json()["environments"]]
        assert values.index("production") < values.index("development")


# ─── PATCH /{org_id}/environments ─────────────────────────────────────────────


class TestUpdateEnvironments:
    def test_saves_custom_envs(self):
        updated_org = _org(settings={"custom_environments": [{"value": "sandbox", "label": "Sandbox"}]})
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_settings",
                return_value=updated_org,
            ):
                resp = client.patch(
                    f"{BASE}/1/environments",
                    json={"custom_environments": [{"value": "sandbox", "label": "Sandbox"}]},
                )
        assert resp.status_code == 200
        values = [e["value"] for e in resp.json()["environments"]]
        assert "sandbox" in values

    def test_saves_env_order(self):
        updated_settings = {
            "custom_environments": [],
            "env_order": ["staging", "production", "development", "testing"],
        }
        updated_org = _org(settings=updated_settings)
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_settings",
                return_value=updated_org,
            ) as mock_update:
                resp = client.patch(
                    f"{BASE}/1/environments",
                    json={
                        "custom_environments": [],
                        "env_order": ["staging", "production", "development", "testing"],
                    },
                )
        assert resp.status_code == 200
        call_kwargs = mock_update.call_args[0][1]
        assert "env_order" in call_kwargs

    def test_omitting_env_order_does_not_save_it(self):
        updated_org = _org(settings={"custom_environments": []})
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_settings",
                return_value=updated_org,
            ) as mock_update:
                resp = client.patch(
                    f"{BASE}/1/environments",
                    json={"custom_environments": []},
                )
        assert resp.status_code == 200
        call_kwargs = mock_update.call_args[0][1]
        assert "env_order" not in call_kwargs

    def test_404_when_org_not_found(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_settings",
                return_value=None,
            ):
                resp = client.patch(
                    f"{BASE}/1/environments",
                    json={"custom_environments": []},
                )
        assert resp.status_code == 404


# ─── POST /{org_id}/invitations ───────────────────────────────────────────────


def _mock_invitation(email="bob@example.com", role="developer"):
    inv = MagicMock()
    inv.id = 99
    inv.email = email
    inv.role = role
    inv.expires_at = datetime.utcnow() + timedelta(days=7)
    inv.token = "tok-abc123"
    return inv


class TestInviteMember:
    def test_successful_invite(self):
        inv = _mock_invitation()
        with _auth(role="owner"):
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_invitation",
                return_value=(inv, None),
            ):
                resp = client.post(
                    f"{BASE}/1/members/invite",
                    json={"email": "bob@example.com", "role": "developer"},
                )
        assert resp.status_code == 200
        assert resp.json()["invitation"]["token"] == "tok-abc123"

    def test_403_when_inviting_higher_role(self):
        """Developer cannot invite an admin (admin has lower index = higher privilege)."""
        with _auth(role="developer"):
            resp = client.post(
                f"{BASE}/1/members/invite",
                json={"email": "newadmin@example.com", "role": "admin"},
            )
        assert resp.status_code == 403

    def test_400_on_value_error_from_service(self):
        with _auth(role="owner"):
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_invitation",
                side_effect=ValueError("Seat limit reached"),
            ):
                resp = client.post(
                    f"{BASE}/1/members/invite",
                    json={"email": "extra@example.com", "role": "viewer"},
                )
        assert resp.status_code == 400
        assert "Seat limit" in resp.json()["detail"]

    def test_includes_user_info_when_created(self):
        inv = _mock_invitation()
        user_info = {"user_id": 77, "created": True, "password": "Temp#1234"}
        with _auth(role="owner"):
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_invitation",
                return_value=(inv, user_info),
            ):
                resp = client.post(
                    f"{BASE}/1/members/invite",
                    json={"email": "new@example.com", "role": "viewer"},
                )
        body = resp.json()
        assert body["user"]["user_id"] == 77
        assert body["password"] == "Temp#1234"


# ─── GET /invitations/{token} ─────────────────────────────────────────────────


class TestGetInvitation:
    def test_returns_invitation_details(self):
        inv = MagicMock()
        inv.id = 5
        inv.email = "alice@example.com"
        inv.role = "developer"
        inv.expires_at = datetime.utcnow() + timedelta(days=3)
        inv.created_at = datetime.utcnow() - timedelta(days=1)
        inv.accepted_at = None
        inv.organization_id = 1
        org = _org()

        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
                return_value=inv,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org,
            ),
        ):
            resp = client.get(f"{BASE}/invitations/tok-abc")

        assert resp.status_code == 200
        body = resp.json()
        assert body["invitation"]["email"] == "alice@example.com"
        assert body["invitation"]["is_expired"] is False
        assert body["organization"]["slug"] == "acme"

    def test_404_when_token_not_found(self):
        with patch(
            "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
            return_value=None,
        ):
            resp = client.get(f"{BASE}/invitations/bad-token")
        assert resp.status_code == 404

    def test_500_on_unexpected_error(self):
        with patch(
            "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
            side_effect=RuntimeError("DB exploded"),
        ):
            resp = client.get(f"{BASE}/invitations/err-token")
        assert resp.status_code == 500


# ─── POST /invitations/{token}/accept ────────────────────────────────────────


class TestAcceptInvitation:
    def test_successful_accept(self):
        member = MagicMock()
        member.organization_id = 1
        member.role = "developer"
        org = _org()

        app.dependency_overrides[get_current_user] = lambda: MOCK_USER
        try:
            with (
                patch(
                    "api.v1.routes.organizations.OrganizationService.accept_invitation",
                    return_value=member,
                ),
                patch(
                    "api.v1.routes.organizations.OrganizationService.get_organization",
                    return_value=org,
                ),
            ):
                resp = client.post(f"{BASE}/invitations/tok-abc/accept")
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        assert resp.status_code == 200
        assert resp.json()["message"] == "Invitation accepted"

    def test_400_on_value_error(self):
        app.dependency_overrides[get_current_user] = lambda: MOCK_USER
        try:
            with patch(
                "api.v1.routes.organizations.OrganizationService.accept_invitation",
                side_effect=ValueError("Invitation expired"),
            ):
                resp = client.post(f"{BASE}/invitations/old-tok/accept")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        assert resp.status_code == 400


# ─── GET /{org_id}/invitations ────────────────────────────────────────────────


class TestListInvitations:
    def _make_db_ctx(self, invitations=None):
        session = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.order_by.return_value = q
        q.all.return_value = invitations or []
        q.first.return_value = None
        session.query.return_value = q
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_returns_empty_list(self):
        db_ctx = self._make_db_ctx([])
        with _auth():
            with patch("api.v1.routes.organizations.get_db_session", return_value=db_ctx):
                resp = client.get(f"{BASE}/1/invitations")
        assert resp.status_code == 200
        assert resp.json()["invitations"] == []

    def test_returns_pending_invitations(self):
        inv = MagicMock()
        inv.id = 7
        inv.email = "pending@example.com"
        inv.role = "viewer"
        inv.token = "tok-pending"
        inv.expires_at = datetime.utcnow() + timedelta(days=5)
        inv.invited_by = None

        db_ctx = self._make_db_ctx([inv])
        with _auth():
            with patch("api.v1.routes.organizations.get_db_session", return_value=db_ctx):
                resp = client.get(f"{BASE}/1/invitations")
        assert resp.status_code == 200
        invitations = resp.json()["invitations"]
        assert len(invitations) == 1
        assert invitations[0]["email"] == "pending@example.com"
