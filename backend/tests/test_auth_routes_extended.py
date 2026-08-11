"""Extended auth route tests.

Covers:
- /auth/signup — 500 error path
- /auth/login — org_slug not found, not a member
- /auth/oauth/{provider}/callback — state missing, state expired, provider mismatch,
  IdP error, missing code, missing access_token
All DB and OAuth calls are mocked.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app

_client = TestClient(app, raise_server_exceptions=False)
BASE = "/v1/auth"


# ---------------------------------------------------------------------------
# POST /auth/signup
# ---------------------------------------------------------------------------


class TestSignupExtended:
    def test_500_on_unexpected_exception(self):
        with patch(
            "services.auth_service.AuthService.create_user",
            side_effect=RuntimeError("DB exploded"),
        ):
            resp = _client.post(
                f"{BASE}/signup",
                json={"email": "x@x.com", "user_name": "XX", "password": "Pass123456!"},
            )
        assert resp.status_code == 500

    def test_400_on_value_error(self):
        with patch(
            "services.auth_service.AuthService.create_user",
            side_effect=ValueError("Email already taken"),
        ):
            resp = _client.post(
                f"{BASE}/signup",
                json={"email": "dup@x.com", "user_name": "DupUser", "password": "Pass123456!"},
            )
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# POST /auth/login
# ---------------------------------------------------------------------------


class TestLoginExtended:
    def test_401_when_invalid_credentials(self):
        with patch("services.auth_service.AuthService.authenticate_password", return_value=None):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "wrong"},
            )
        assert resp.status_code == 401

    def test_404_when_org_slug_not_found(self):
        user_data = {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}
        with (
            patch("services.auth_service.AuthService.authenticate_password", return_value=user_data),
            patch("services.organization_service.OrganizationService.get_organization_by_slug", return_value=None),
        ):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "pass", "org_slug": "nonexistent"},
            )
        assert resp.status_code == 404

    def test_403_when_not_a_member(self):
        user_data = {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}
        org = MagicMock()
        org.id = 1
        org.display_name = "Acme"
        org.name = "Acme"
        with (
            patch("services.auth_service.AuthService.authenticate_password", return_value=user_data),
            patch("services.organization_service.OrganizationService.get_organization_by_slug", return_value=org),
            patch("services.organization_service.OrganizationService.get_member", return_value=None),
        ):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "pass", "org_slug": "acme"},
            )
        assert resp.status_code == 403

    def test_403_when_member_inactive(self):
        user_data = {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}
        org = MagicMock()
        org.id = 1
        org.display_name = "Acme"
        member = MagicMock()
        member.is_active = False
        with (
            patch("services.auth_service.AuthService.authenticate_password", return_value=user_data),
            patch("services.organization_service.OrganizationService.get_organization_by_slug", return_value=org),
            patch("services.organization_service.OrganizationService.get_member", return_value=member),
        ):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "pass", "org_slug": "acme"},
            )
        assert resp.status_code == 403

    def test_successful_login_with_org(self):
        user_data = {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}
        org = MagicMock()
        org.id = 1
        org.name = "Acme"
        org.display_name = "Acme"
        member = MagicMock()
        member.is_active = True
        member.role = "owner"
        with (
            patch("services.auth_service.AuthService.authenticate_password", return_value=user_data),
            patch("services.organization_service.OrganizationService.get_organization_by_slug", return_value=org),
            patch("services.organization_service.OrganizationService.get_member", return_value=member),
            patch("services.organization_service.OrganizationService.get_role_permissions", return_value=None),
        ):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "pass", "org_slug": "acme"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert data["user"]["org_id"] == 1


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/callback
# ---------------------------------------------------------------------------

REDIRECT_URI = "http://localhost:3000/auth"


def _make_state(provider="github", flow="auth"):
    from core.oauth_state import encode_oauth_state

    return encode_oauth_state(flow=flow, provider=provider, redirect_uri=REDIRECT_URI)


class TestOAuthCallbackExtended:
    def test_redirects_on_missing_state(self):
        resp = _client.get(
            f"{BASE}/oauth/github/callback?code=abc",
            follow_redirects=False,
        )
        # Missing state → ValueError inside route → redirects with error
        assert resp.status_code == 302
        assert "error" in resp.headers.get("location", "")

    def test_redirects_on_invalid_state_jwt(self):
        resp = _client.get(
            f"{BASE}/oauth/github/callback?state=invalid.jwt.here&code=abc",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "invalid_state" in resp.headers.get("location", "")

    def test_redirects_on_idp_error(self):
        state = _make_state()
        resp = _client.get(
            f"{BASE}/oauth/github/callback?state={state}&error=access_denied",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "error" in resp.headers.get("location", "")

    def test_redirects_on_missing_code(self):
        state = _make_state()
        resp = _client.get(
            f"{BASE}/oauth/github/callback?state={state}",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "missing_code" in resp.headers.get("location", "")

    def test_redirects_on_provider_mismatch_in_state(self):
        state = _make_state(provider="gitlab")  # gitlab, not github
        resp = _client.get(
            f"{BASE}/oauth/github/callback?state={state}&code=abc",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "invalid_state" in resp.headers.get("location", "")

    def test_redirects_on_no_access_token(self):
        state = _make_state()
        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={})  # no access_token

        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=goodcode",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "no_access_token" in resp.headers.get("location", "")

    def test_successful_callback_redirects_with_token(self):
        state = _make_state()
        user_data = {"id": 10, "email": "alice@example.com", "user_name": "alice", "roles": []}

        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={"access_token": "gh-tok"})
        mock_prov.get_user_info = AsyncMock(return_value={"id": "gh-1", "email": "alice@example.com", "login": "alice"})
        mock_prov.get_user_email = AsyncMock(return_value="alice@example.com")

        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov),
            patch("services.auth_service.AuthService.get_user_by_provider", return_value=user_data),
            patch("services.auth_service.AuthService.link_or_update_auth_account"),
            patch("services.organization_service.OrganizationService.get_user_memberships", return_value=[]),
        ):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=goodcode",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        location = resp.headers.get("location", "")
        assert "token" in location
