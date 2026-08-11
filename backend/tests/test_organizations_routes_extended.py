"""Extended tests for organization routes — mocks OrganizationService + auth deps."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import OrgMemberContext, get_current_user

client = TestClient(app, raise_server_exceptions=False)

MOCK_USER = {
    "id": 1,
    "email": "alice@example.com",
    "user_name": "Alice",
    "org_id": 1,
    "roles": [],
}


def _org(id=1, name="Acme", slug="acme", status="active"):
    o = MagicMock()
    o.id = id
    o.name = name
    o.slug = slug
    o.display_name = name
    o.description = None
    o.logo_url = None
    o.status = status
    o.subscription_tier = "free"
    o.settings = {}
    o.features = {}
    o.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return o


def _mock_member(role="owner"):
    m = MagicMock()
    m.role = role
    m.is_active = True
    m.organization_id = 1
    m.user_id = 1
    return m


def _ctx(role="owner"):
    member = _mock_member(role)
    return OrgMemberContext(MOCK_USER, member, 1)


@contextmanager
def _auth(role="owner"):
    """Override auth so routes don't hit the DB for membership checks."""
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


# ── list_organizations ────────────────────────────────────────────────


class TestListOrganizations:
    def test_returns_empty_list(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.list_organizations",
                return_value=[],
            ):
                r = client.get("/v1/organizations")
        assert r.status_code == 200
        assert r.json()["organizations"] == []

    def test_returns_orgs(self):
        mock_org = _org()
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.list_organizations",
                return_value=[mock_org],
            ):
                r = client.get("/v1/organizations")
        assert r.status_code == 200
        assert len(r.json()["organizations"]) == 1
        assert r.json()["organizations"][0]["name"] == "Acme"


# ── create_organization ───────────────────────────────────────────────


class TestCreateOrganization:
    def test_creates_org_successfully(self):
        mock_org = _org()
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_organization",
                return_value=mock_org,
            ):
                r = client.post(
                    "/v1/organizations",
                    json={"name": "Acme", "slug": "acme"},
                )
        assert r.status_code == 201
        assert r.json()["name"] == "Acme"

    def test_returns_409_on_duplicate_slug(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_organization",
                side_effect=ValueError("slug already exists"),
            ):
                r = client.post(
                    "/v1/organizations",
                    json={"name": "Acme", "slug": "acme"},
                )
        assert r.status_code == 409

    def test_returns_400_for_invalid_slug(self):
        with _auth():
            r = client.post(
                "/v1/organizations",
                json={"name": "Acme", "slug": "!!!"},
            )
        assert r.status_code == 400


# ── get_organization ──────────────────────────────────────────────────


class TestGetOrganization:
    def test_returns_org(self):
        mock_org = _org()
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=mock_org,
            ):
                r = client.get("/v1/organizations/1")
        assert r.status_code == 200
        assert r.json()["organization"]["name"] == "Acme"
        assert "member_role" in r.json()

    def test_returns_404_when_not_found(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_organization",
                return_value=None,
            ):
                r = client.get("/v1/organizations/9999")
        assert r.status_code == 404


# ── update_organization ───────────────────────────────────────────────


class TestUpdateOrganization:
    def test_updates_org(self):
        mock_org = _org()
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_organization",
                return_value=mock_org,
            ):
                r = client.patch(
                    "/v1/organizations/1",
                    json={"name": "Updated Name"},
                )
        assert r.status_code == 200

    def test_returns_404_when_not_found(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.update_organization",
                return_value=None,
            ):
                r = client.patch(
                    "/v1/organizations/9999",
                    json={"name": "Updated"},
                )
        assert r.status_code == 404


# ── delete_organization ───────────────────────────────────────────────


class TestDeleteOrganization:
    def test_owner_can_delete(self):
        with _auth("owner"):
            with (
                patch(
                    "api.v1.routes.organizations.OrganizationService.get_member",
                    return_value=_mock_member("owner"),
                ),
                patch(
                    "api.v1.routes.organizations.OrganizationService.delete_organization",
                    return_value=True,
                ),
            ):
                r = client.delete("/v1/organizations/1")
        assert r.status_code == 200
        assert "archived" in r.json()["message"]

    def test_non_owner_is_rejected(self):
        with _auth("developer"):
            with patch(
                "api.v1.routes.organizations.OrganizationService.get_member",
                return_value=_mock_member("developer"),
            ):
                r = client.delete("/v1/organizations/1")
        assert r.status_code == 403

    def test_returns_404_when_not_found(self):
        with _auth("owner"):
            with (
                patch(
                    "api.v1.routes.organizations.OrganizationService.get_member",
                    return_value=_mock_member("owner"),
                ),
                patch(
                    "api.v1.routes.organizations.OrganizationService.delete_organization",
                    return_value=False,
                ),
            ):
                r = client.delete("/v1/organizations/1")
        assert r.status_code == 404


# ── list_members ──────────────────────────────────────────────────────


class TestListMembers:
    def test_returns_empty_members(self):
        """list_members with no members — avoids mocking complex usage helpers."""
        with _auth():
            with (
                patch(
                    "api.v1.routes.organizations.OrganizationService.list_members",
                    return_value=[],
                ),
                patch(
                    "api.v1.routes.organizations.UsageService.get_org_usage",
                    return_value={"by_member": []},
                ),
                patch(
                    "services.platform_admin_service.PlatformAdminService.get_org_subscription",
                    return_value=None,
                ),
            ):
                r = client.get("/v1/organizations/1/members")
        assert r.status_code == 200
        assert r.json()["members"] == []


# ── list_groups ───────────────────────────────────────────────────────


class TestListGroups:
    def test_returns_empty_groups(self):
        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.list_groups",
                return_value=[],
            ):
                r = client.get("/v1/organizations/1/groups")
        assert r.status_code == 200
        assert r.json()["groups"] == []


class TestCreateGroup:
    def test_returns_410_deprecated(self):
        """Groups endpoint is deprecated and always returns 410."""
        with _auth():
            r = client.post(
                "/v1/organizations/1/groups",
                json={"name": "Team A"},
            )
        assert r.status_code == 410


# ── list_roles ────────────────────────────────────────────────────────


class TestListRoles:
    def test_returns_roles(self):
        mock_role = MagicMock()
        mock_role.id = 1
        mock_role.name = "developer"
        mock_role.display_name = "Developer"
        mock_role.description = None
        mock_role.permissions = {}
        mock_role.priority = 10
        mock_role.is_system = False

        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.list_roles",
                return_value=[mock_role],
            ):
                r = client.get("/v1/organizations/1/roles")
        assert r.status_code == 200
        assert len(r.json()["roles"]) == 1


class TestCreateRole:
    def test_creates_custom_role(self):
        mock_role = MagicMock()
        mock_role.id = 5
        mock_role.name = "auditor"

        with _auth():
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_custom_role",
                return_value=mock_role,
            ):
                r = client.post(
                    "/v1/organizations/1/roles",
                    json={
                        "name": "auditor",
                        "display_name": "Auditor",
                        "permissions": {"governance": ["read"]},
                    },
                )
        assert r.status_code == 200


# ── _enforce_read_with_actions helper ─────────────────────────────────


class TestEnforceReadWithActions:
    def test_adds_read_when_missing(self):
        from api.v1.routes.organizations import _enforce_read_with_actions

        permissions = {"governance": ["write"]}
        result = _enforce_read_with_actions(permissions)
        assert "read" in result["governance"]

    def test_does_not_duplicate_read(self):
        from api.v1.routes.organizations import _enforce_read_with_actions

        permissions = {"governance": ["read", "write"]}
        result = _enforce_read_with_actions(permissions)
        assert result["governance"].count("read") == 1

    def test_skips_read_only_categories(self):
        from api.v1.routes.organizations import _enforce_read_with_actions

        permissions = {"governance": ["read"]}
        result = _enforce_read_with_actions(permissions)
        assert result["governance"] == ["read"]

    def test_handles_empty_list(self):
        from api.v1.routes.organizations import _enforce_read_with_actions

        permissions = {"governance": []}
        result = _enforce_read_with_actions(permissions)
        assert result["governance"] == []
