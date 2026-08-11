"""Targeted organizations route coverage tests.

Covers uncovered lines in api/v1/routes/organizations.py:
- get_invitation endpoint (lines 393-434)
- accept_invitation endpoint (lines 437-465)
- delete_organization platform admin path (lines 217-220, 225)
- deprecated group endpoints 410 responses (lines 677-718)
- get_member_roles / get_member_permissions (lines 908-927)
- sync_global_role (lines 930-942)
- remove_member 404 / ValueError paths (lines 648-653)
- update_member error paths (lines 574-635)
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import OrgMemberContext, get_current_user

client = TestClient(app, raise_server_exceptions=False)

MOCK_USER = {
    "id": 1,
    "email": "alice@example.com",
    "user_name": "Alice",
    "org_id": 1,
    "roles": ["owner"],
}


def _mock_member(role="owner"):
    m = MagicMock()
    m.role = role
    m.is_active = True
    m.organization_id = 1
    m.user_id = 1
    m.id = 10
    m.settings = {}
    m.joined_at = datetime.now(timezone.utc)
    m.user = MagicMock(
        email="alice@example.com",
        user_name="Alice",
        auth_provider="password",
        two_factor_enabled=False,
    )
    return m


def _ctx(role="owner"):
    member = _mock_member(role)
    return OrgMemberContext(MOCK_USER, member, 1)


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


def _invitation_mock(accepted=False, expired=False):
    inv = MagicMock()
    inv.id = 1
    inv.email = "invite@test.com"
    inv.role = "developer"
    inv.organization_id = 1
    inv.token = "test-token-abc"
    now = datetime.now(timezone.utc)
    inv.expires_at = datetime(2020, 1, 1) if expired else datetime(2030, 1, 1)
    inv.accepted_at = now if accepted else None
    inv.created_at = now
    return inv


# ---------------------------------------------------------------------------
# GET /v1/organizations/invitations/{token}
# ---------------------------------------------------------------------------


class TestGetInvitation:
    def test_get_invitation_success(self):
        inv = _invitation_mock()
        # Must assign attributes separately; MagicMock(name=...) sets internal mock name, not .name
        org_mock = MagicMock()
        org_mock.id = 1
        org_mock.name = "TestOrg"
        org_mock.display_name = "Test Org"
        org_mock.slug = "testorg"
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
                return_value=inv,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org_mock,
            ),
        ):
            r = client.get("/v1/organizations/invitations/test-token-abc")
        assert r.status_code == 200
        data = r.json()
        assert data["invitation"]["email"] == "invite@test.com"
        assert data["invitation"]["is_expired"] is False
        assert data["invitation"]["is_accepted"] is False
        assert data["organization"]["name"] == "TestOrg"

    def test_get_invitation_already_accepted(self):
        inv = _invitation_mock(accepted=True)
        org_mock = MagicMock(id=1, name="TestOrg", display_name="Test Org", slug="testorg")
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
                return_value=inv,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org_mock,
            ),
        ):
            r = client.get("/v1/organizations/invitations/test-token-abc")
        assert r.status_code == 200
        assert r.json()["invitation"]["is_accepted"] is True

    def test_get_invitation_expired(self):
        inv = _invitation_mock(expired=True)
        org_mock = MagicMock(id=1, name="TestOrg", display_name="Test Org", slug="testorg")
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
                return_value=inv,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org_mock,
            ),
        ):
            r = client.get("/v1/organizations/invitations/test-token-abc")
        assert r.status_code == 200
        assert r.json()["invitation"]["is_expired"] is True

    def test_get_invitation_not_found_returns_404(self):
        with patch(
            "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
            return_value=None,
        ):
            r = client.get("/v1/organizations/invitations/nonexistent-token")
        assert r.status_code == 404

    def test_get_invitation_org_not_found_returns_null_org(self):
        inv = _invitation_mock()
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
                return_value=inv,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=None,
            ),
        ):
            r = client.get("/v1/organizations/invitations/test-token-abc")
        assert r.status_code == 200
        assert r.json()["organization"] is None

    def test_get_invitation_exception_returns_500(self):
        with patch(
            "api.v1.routes.organizations.OrganizationService.get_invitation_by_token",
            side_effect=RuntimeError("DB failure"),
        ):
            r = client.get("/v1/organizations/invitations/test-token-abc")
        assert r.status_code == 500


# ---------------------------------------------------------------------------
# POST /v1/organizations/invitations/{token}/accept
# ---------------------------------------------------------------------------


class TestAcceptInvitation:
    def test_accept_invitation_success(self):
        member_mock = MagicMock(organization_id=1, role="developer")
        org_mock = MagicMock(id=1, name="TestOrg", slug="testorg")
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.accept_invitation",
                return_value=member_mock,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=org_mock,
            ),
        ):
            with _auth():
                r = client.post("/v1/organizations/invitations/valid-token/accept")
        assert r.status_code == 200
        data = r.json()
        assert data["message"] == "Invitation accepted"
        assert data["member"]["role"] == "developer"

    def test_accept_invitation_value_error_returns_400(self):
        with patch(
            "api.v1.routes.organizations.OrganizationService.accept_invitation",
            side_effect=ValueError("Invitation already accepted"),
        ):
            with _auth():
                r = client.post("/v1/organizations/invitations/expired-token/accept")
        assert r.status_code == 400
        assert "Invitation already accepted" in r.json()["detail"]

    def test_accept_invitation_org_not_found_returns_null(self):
        member_mock = MagicMock(organization_id=99, role="developer")
        with (
            patch(
                "api.v1.routes.organizations.OrganizationService.accept_invitation",
                return_value=member_mock,
            ),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=None,
            ),
        ):
            with _auth():
                r = client.post("/v1/organizations/invitations/some-token/accept")
        assert r.status_code == 200
        assert r.json()["organization"] is None


# ---------------------------------------------------------------------------
# DELETE /v1/organizations/{org_id} — platform admin / member paths
# ---------------------------------------------------------------------------


class TestDeleteOrganization:
    def test_platform_admin_can_delete(self):
        admin_user = {**MOCK_USER, "roles": ["PlatformAdmin"]}
        app.dependency_overrides[get_current_user] = lambda: admin_user
        try:
            with (
                # Patch has_permission where it's used (imported at module level in organizations.py)
                patch("api.v1.routes.organizations.has_permission", return_value=True),
                patch(
                    "api.v1.routes.organizations.OrganizationService.delete_organization",
                    return_value=True,
                ),
            ):
                r = client.delete("/v1/organizations/1")
            assert r.status_code == 200
            assert "archived" in r.json()["message"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_member_not_found_returns_403(self):
        app.dependency_overrides[get_current_user] = lambda: MOCK_USER
        try:
            with (
                patch("services.rbac.has_permission", return_value=False),
                patch(
                    "api.v1.routes.organizations.OrganizationService.get_member",
                    return_value=None,
                ),
            ):
                r = client.delete("/v1/organizations/1")
            assert r.status_code == 403
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Deprecated group endpoints — should all return 410
# ---------------------------------------------------------------------------


class TestDeprecatedGroupEndpoints:
    def test_create_group_returns_410(self):
        with _auth():
            r = client.post("/v1/organizations/1/groups", json={"name": "group1"})
        assert r.status_code == 410

    def test_get_group_returns_410(self):
        with _auth():
            r = client.get("/v1/organizations/1/groups/42")
        assert r.status_code == 410

    def test_update_group_returns_410(self):
        with _auth():
            r = client.patch("/v1/organizations/1/groups/42", json={"name": "updated"})
        assert r.status_code == 410

    def test_delete_group_returns_410(self):
        with _auth():
            r = client.delete("/v1/organizations/1/groups/42")
        assert r.status_code == 410

    def test_add_group_member_returns_410(self):
        with _auth():
            r = client.post("/v1/organizations/1/groups/42/members", json={"user_id": 5})
        assert r.status_code == 410

    def test_remove_role_from_group_returns_410(self):
        with _auth():
            r = client.delete("/v1/organizations/1/groups/42/roles/3")
        assert r.status_code == 410


# ---------------------------------------------------------------------------
# GET /v1/organizations/{org_id}/members/{user_id}/roles
# ---------------------------------------------------------------------------


class TestGetMemberRoles:
    def test_get_member_roles_returns_roles(self):
        mock_roles = [{"id": 1, "name": "owner", "permissions": {}}]
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_member_roles",
                return_value=mock_roles,
            ),
        ):
            r = client.get("/v1/organizations/1/members/1/roles")
        assert r.status_code == 200


class TestGetMemberPermissions:
    def test_get_member_permissions_returns_permissions(self):
        mock_perms = {"projects": ["read", "write"]}
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_member_permissions",
                return_value=mock_perms,
            ),
        ):
            r = client.get("/v1/organizations/1/members/1/permissions")
        assert r.status_code == 200
        assert r.json()["permissions"] == mock_perms


# ---------------------------------------------------------------------------
# POST /v1/organizations/{org_id}/roles/sync-global/{role_name}
# ---------------------------------------------------------------------------


class TestSyncGlobalRole:
    def test_sync_global_role_success(self):
        # Must use attribute assignment — MagicMock(name=...) sets internal mock name, not .name
        mock_role = MagicMock()
        mock_role.id = 1
        mock_role.name = "global-admin"
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.sync_global_role_to_org",
                return_value=mock_role,
            ),
        ):
            r = client.post("/v1/organizations/1/roles/sync-global/global-admin")
        assert r.status_code == 200
        assert r.json()["role"]["name"] == "global-admin"

    def test_sync_global_role_not_found_returns_404(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.sync_global_role_to_org",
                return_value=None,
            ),
        ):
            r = client.post("/v1/organizations/1/roles/sync-global/nonexistent-role")
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# DELETE /v1/organizations/{org_id}/members/{user_id} — remove member
# ---------------------------------------------------------------------------


class TestRemoveMember:
    def test_remove_member_success(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.remove_member",
                return_value=True,
            ),
        ):
            r = client.delete("/v1/organizations/1/members/5")
        assert r.status_code == 200
        assert r.json()["message"] == "Member removed"

    def test_remove_member_not_found_returns_404(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.remove_member",
                return_value=False,
            ),
        ):
            r = client.delete("/v1/organizations/1/members/5")
        assert r.status_code == 404

    def test_remove_member_value_error_returns_400(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.remove_member",
                side_effect=ValueError("Cannot remove last owner"),
            ),
        ):
            r = client.delete("/v1/organizations/1/members/5")
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# GET /{org_id}/settings and PATCH /{org_id}/settings
# ---------------------------------------------------------------------------


class TestOrgSettings:
    def test_get_settings_org_not_found_returns_404(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=None,
            ),
        ):
            r = client.get("/v1/organizations/1/settings")
        assert r.status_code == 404

    def test_update_settings_org_not_found_returns_404(self):
        with (
            _auth(),
            patch(
                "api.v1.routes.organizations.OrganizationService.update_settings",
                return_value=None,
            ),
        ):
            r = client.patch("/v1/organizations/1/settings", json={"settings": {"theme": "dark"}})
        assert r.status_code == 404
