"""Tests for self-service organization creation."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

MOCK_USER = {
    "id": 1,
    "email": "test@example.com",
    "org_id": None,
    "user_name": "tester",
    "roles": [],
    "is_active": True,
}

client = TestClient(app, raise_server_exceptions=False)


def setup_auth():
    app.dependency_overrides[get_current_user] = lambda: MOCK_USER


def teardown_auth():
    app.dependency_overrides.pop(get_current_user, None)


class TestCreateOrganization:
    def test_create_org_success(self):
        setup_auth()
        mock_org = MagicMock()
        mock_org.id = 42
        mock_org.name = "Test Org"
        mock_org.slug = "test-org"
        mock_org.display_name = "Test Org"
        mock_org.description = "A test organization"
        mock_org.status = "active"
        try:
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_organization",
                return_value=mock_org,
            ):
                resp = client.post(
                    "/v1/organizations",
                    json={
                        "name": "Test Org",
                        "slug": "test-org",
                        "description": "A test organization",
                    },
                )
                assert resp.status_code == 201
                data = resp.json()
                assert data["slug"] == "test-org"
                assert data["name"] == "Test Org"
        finally:
            teardown_auth()

    def test_create_org_duplicate_slug(self):
        setup_auth()
        try:
            with patch(
                "api.v1.routes.organizations.OrganizationService.create_organization",
                side_effect=ValueError("Organization slug 'test-org' already exists"),
            ):
                resp = client.post(
                    "/v1/organizations",
                    json={
                        "name": "Test Org",
                        "slug": "test-org",
                    },
                )
                assert resp.status_code == 409
        finally:
            teardown_auth()

    def test_create_org_invalid_slug(self):
        setup_auth()
        try:
            resp = client.post(
                "/v1/organizations",
                json={"name": "Test", "slug": "!!!"},
            )
            assert resp.status_code == 400
        finally:
            teardown_auth()


class TestPermissionCacheIntegration:
    def test_cache_invalidation(self):
        from core.cache import permission_cache

        permission_cache.set(
            "perms:1:1",
            {"governance": ["read"]},
        )
        assert permission_cache.get("perms:1:1") is not None

        permission_cache.invalidate("perms:1:")
        assert permission_cache.get("perms:1:1") is None

    def test_plan_cache(self):
        from core.cache import plan_cache

        plan_cache.set("plan:1", {"id": 1, "name": "free"})
        assert plan_cache.get("plan:1") is not None

        plan_cache.delete("plan:1")
        assert plan_cache.get("plan:1") is None
