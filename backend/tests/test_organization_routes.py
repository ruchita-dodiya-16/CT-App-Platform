"""
Mocked tests for organization routes — CRUD, members, roles, settings.

OrganizationService is patched at services.organization_service so that both the
route handlers AND the RBAC dependency closures see the mock.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "org@test.com",
    "user_name": "Org Tester",
    "roles": [],
    "org_id": 100,
    "org_role": "owner",
    "is_active": True,
}


def _override_user():
    return FAKE_USER


client = TestClient(app)

_mock_member = MagicMock(
    id=10,
    user_id=1,
    role="owner",
    is_active=True,
    joined_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    settings=None,
    user=None,
    organization_id=100,
)


class TestListOrganizations:
    @patch("services.organization_service.OrganizationService.list_organizations")
    def test_list_orgs(self, mock_list):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            org = SimpleNamespace(
                id=100,
                name="testorg",
                slug="testorg",
                display_name="Test Org",
                subscription_tier="pro",
                status="active",
            )
            mock_list.return_value = [org]
            r = client.get("/v1/organizations")
            assert r.status_code == 200
            assert len(r.json()["organizations"]) == 1
            assert r.json()["organizations"][0]["name"] == "testorg"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestGetOrganization:
    @patch("services.organization_service.OrganizationService.get_organization")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_get_org(self, mock_get_member, mock_get_org):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            org = SimpleNamespace(
                id=100,
                name="testorg",
                slug="testorg",
                display_name="Test Org",
                description="A test org",
                logo_url=None,
                status="active",
                subscription_tier="pro",
                settings={},
                features={},
                created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            )
            mock_get_org.return_value = org
            r = client.get("/v1/organizations/100")
            assert r.status_code == 200
            assert r.json()["organization"]["id"] == 100
            assert r.json()["member_role"] == "owner"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestInviteMember:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_invite_member(self, mock_get_member, mock_create_inv, _mock_perm):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            invitation = MagicMock(
                id=5,
                email="new@test.com",
                role="developer",
                expires_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                token="inv-token-123",
            )
            mock_create_inv.return_value = (invitation, None)
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "new@test.com", "role": "developer"},
            )
            assert r.status_code == 200
            assert "invitation" in r.json()
            assert r.json()["invitation"]["email"] == "new@test.com"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestListMembers:
    @patch("services.organization_service.OrganizationService.get_member_usage_limits")
    @patch("services.organization_service.OrganizationService.get_member_group_ids")
    @patch("services.organization_service.OrganizationService.list_members")
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_list_members(self, mock_get_member, _mock_perm, mock_list, mock_groups, mock_limits):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            user_mock = MagicMock(
                email="member@test.com",
                user_name="Member",
                auth_provider="password",
                two_factor_enabled=False,
            )
            member = MagicMock(
                id=10,
                user_id=2,
                role="developer",
                is_active=True,
                joined_at=datetime(2024, 6, 1, tzinfo=timezone.utc),
                settings=None,
                user=user_mock,
            )
            mock_list.return_value = [member]
            mock_groups.return_value = []
            mock_limits.return_value = {}

            with (
                patch("api.v1.routes.organizations.UsageService") as mock_usage,
                patch("services.platform_admin_service.PlatformAdminService") as mock_pa,
            ):
                mock_usage.get_org_usage.return_value = {"by_member": []}
                mock_pa.get_org_subscription.return_value = {}
                r = client.get("/v1/organizations/100/members")
            assert r.status_code == 200
            assert len(r.json()["members"]) == 1
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestInviteMemberPassword:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_invite_with_generate_password(self, mock_get_member, mock_create_inv, _mock_perm):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            invitation = MagicMock(
                id=9,
                email="provision@test.com",
                role="developer",
                expires_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                token="inv-token-prov",
            )
            mock_create_inv.return_value = (invitation, {"user_id": 99, "created": True, "password": "generated"})
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={
                    "email": "provision@test.com",
                    "role": "developer",
                    "auth_provider": "password",
                    "generate_password": True,
                },
            )
            assert r.status_code == 200
            assert r.json().get("password") == "generated"
            mock_create_inv.assert_called_once()
            kw = mock_create_inv.call_args[1]
            assert kw.get("generate_password") is True
            assert kw.get("auth_provider") == "password"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestPatchRolePartial:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.update_role")
    @patch("services.organization_service.OrganizationService.get_role_by_id")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_patch_role_permissions_only(self, mock_get_member, mock_get_role, mock_update, _mock_perm):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            mock_get_role.return_value = SimpleNamespace(
                id=7,
                organization_id=100,
                name="custom",
                is_system=False,
            )
            mock_update.return_value = SimpleNamespace(id=7, name="custom")
            r = client.patch(
                "/v1/organizations/100/roles/7",
                json={"permissions": {"members": ["read", "invite"]}},
            )
            assert r.status_code == 200
            assert r.json()["role"]["name"] == "custom"
            mock_update.assert_called_once()
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestListRoles:
    @patch("services.organization_service.OrganizationService.list_roles")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_list_roles(self, mock_get_member, mock_list_roles):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            role = SimpleNamespace(
                id=1,
                name="developer",
                display_name="Developer",
                description="Dev role",
                permissions={},
                priority=10,
                is_system=True,
            )
            mock_list_roles.return_value = [role]
            r = client.get("/v1/organizations/100/roles")
            assert r.status_code == 200
            assert len(r.json()["roles"]) == 1
            assert r.json()["roles"][0]["name"] == "developer"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestUpdateSettings:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.update_settings")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_update_settings(self, mock_get_member, mock_update, _mock_perm):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            org = MagicMock(settings={"theme": "dark"})
            mock_update.return_value = org
            r = client.patch(
                "/v1/organizations/100/settings",
                json={"settings": {"theme": "dark"}},
            )
            assert r.status_code == 200
            assert r.json()["settings"]["theme"] == "dark"
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.update_settings")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_update_settings_org_not_found(self, mock_get_member, mock_update, _mock_perm):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_get_member.return_value = _mock_member
            mock_update.return_value = None
            r = client.patch(
                "/v1/organizations/100/settings",
                json={"settings": {"theme": "light"}},
            )
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)
