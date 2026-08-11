"""
Mocked tests for auth routes (signup, login, me, switch-org, logout).

Patches AuthService/OrganizationService at the module level used by the
v1 auth routes. No real DB or external APIs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "user@test.com",
    "user_name": "Test User",
    "roles": ["viewer"],
    "org_id": 42,
    "org_role": "developer",
    "is_active": True,
    "is_verified": True,
}


def _override_user():
    return FAKE_USER


client = TestClient(app)


class TestSignup:
    @patch("api.v1.routes.auth.AuthService")
    def test_signup_success(self, mock_svc):
        mock_svc.create_user.return_value = {
            "id": 5,
            "email": "new@test.com",
            "user_name": "New User",
        }
        r = client.post(
            "/v1/auth/signup",
            json={"email": "new@test.com", "password": "StrongP@ss1", "user_name": "New User"},
        )
        assert r.status_code == 200
        assert r.json()["user"]["email"] == "new@test.com"

    @patch("api.v1.routes.auth.AuthService")
    def test_signup_duplicate_email(self, mock_svc):
        mock_svc.create_user.side_effect = ValueError("Email already exists")
        r = client.post(
            "/v1/auth/signup",
            json={"email": "dup@test.com", "password": "StrongP@ss1", "user_name": "Dup"},
        )
        assert r.status_code == 400
        assert "already exists" in r.json()["detail"].lower()


class TestLogin:
    @patch("api.v1.routes.auth.AuthService")
    def test_login_success(self, mock_svc):
        mock_svc.authenticate_password.return_value = {
            "id": 1,
            "email": "user@test.com",
            "user_name": "Test User",
            "roles": [],
        }
        r = client.post(
            "/v1/auth/login",
            json={"email": "user@test.com", "password": "StrongP@ss1"},
        )
        assert r.status_code == 200
        assert "token" in r.json()

    @patch("api.v1.routes.auth.AuthService")
    def test_login_wrong_password(self, mock_svc):
        mock_svc.authenticate_password.return_value = None
        r = client.post(
            "/v1/auth/login",
            json={"email": "user@test.com", "password": "WrongPass1!"},
        )
        assert r.status_code == 401
        assert "invalid" in r.json()["detail"].lower()

    @patch("api.v1.routes.auth.OrganizationService")
    @patch("api.v1.routes.auth.AuthService")
    def test_login_with_org_slug(self, mock_auth, mock_org):
        mock_auth.authenticate_password.return_value = {
            "id": 1,
            "email": "user@test.com",
            "user_name": "Test",
            "roles": [],
        }
        mock_org_obj = MagicMock(id=42, display_name="TestOrg", name="testorg")
        mock_org.get_organization_by_slug.return_value = mock_org_obj
        mock_member = MagicMock(role="admin", is_active=True)
        mock_org.get_member.return_value = mock_member
        mock_org.get_role_permissions.return_value = None

        r = client.post(
            "/v1/auth/login",
            json={"email": "user@test.com", "password": "StrongP@ss1", "org_slug": "testorg"},
        )
        assert r.status_code == 200
        assert r.json()["user"]["org_id"] == 42


class TestGetMe:
    def test_get_me_authenticated(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("api.v1.routes.auth.OrganizationService") as mock_org:
                mock_org.get_user_memberships.return_value = []
                mock_org.get_organization.return_value = None
                r = client.get("/v1/auth/me")
            assert r.status_code == 200
            assert r.json()["user"]["email"] == "user@test.com"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestPatchMe:
    def test_update_profile(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("api.v1.routes.auth.AuthService") as mock_svc:
                mock_svc.update_user_profile.return_value = {
                    "id": 1,
                    "email": "user@test.com",
                    "user_name": "Updated",
                }
                r = client.patch("/v1/auth/me", json={"user_name": "Updated"})
            assert r.status_code == 200
            assert r.json()["user"]["user_name"] == "Updated"
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestSwitchOrg:
    def test_switch_org_success(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("api.v1.routes.auth.OrganizationService") as mock_org:
                mock_org_obj = MagicMock(
                    id=99,
                    name="new-org",
                    display_name="New Org",
                    slug="new-org",
                )
                mock_org.get_organization_by_slug.return_value = mock_org_obj
                mock_member = MagicMock(role="admin", is_active=True)
                mock_org.get_member.return_value = mock_member
                r = client.post("/v1/auth/switch-org", json={"org_slug": "new-org"})
            assert r.status_code == 200
            assert "token" in r.json()
            assert r.json()["organization"]["id"] == 99
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_switch_org_not_found(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("api.v1.routes.auth.OrganizationService") as mock_org:
                mock_org.get_organization_by_slug.return_value = None
                r = client.post("/v1/auth/switch-org", json={"org_slug": "nope"})
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestLogout:
    def test_logout(self):
        r = client.post("/v1/auth/logout")
        assert r.status_code == 200
        assert "logged out" in r.json()["message"].lower()
