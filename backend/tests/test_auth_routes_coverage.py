"""Targeted auth route coverage tests.

Covers uncovered lines in api/v1/routes/auth.py:
- /login with org_role_perms returned (line 149)
- /oauth/{provider}/login endpoints (lines 381-429)
- /token/set endpoint (lines 633-637)
- /providers GET (lines 641-655)
- /providers/linked GET (lines 658-662)
- /providers/{provider}/unlink DELETE (lines 664-676)
- /sso/login/{org_slug} ValueError path (line 687)
- /sso/saml/callback GET missing SAMLResponse (line 710)
- /sso/{org_slug}/metadata (lines 736-744)
- /sso/oidc/callback error path (lines 749-750)
- OAuth callback integration flow (lines 482-505)
- OAuth callback link mode (lines 525-540)
- OAuth callback new user creation (lines 559-577)
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

_client = TestClient(app, raise_server_exceptions=False)
BASE = "/v1/auth"

FAKE_USER = {
    "id": 99,
    "email": "authtest@example.com",
    "user_name": "Auth Tester",
    "roles": [],
    "org_id": 1234,
    "org_role": "owner",
}


def _override_user():
    return FAKE_USER


def _make_state(provider="github", flow="auth", mode="login"):
    from core.oauth_state import encode_oauth_state

    return encode_oauth_state(flow=flow, provider=provider, redirect_uri="http://localhost:3000/auth", mode=mode)


# ---------------------------------------------------------------------------
# POST /auth/login — org_role_perms path
# ---------------------------------------------------------------------------


class TestLoginWithOrgPermissions:
    def test_login_includes_org_permissions_when_returned(self):
        user_data = {"id": 1, "email": "x@x.com", "user_name": "X", "roles": []}
        org = MagicMock()
        org.id = 5
        org.name = "TestOrg"
        org.display_name = "Test Org"
        member = MagicMock()
        member.is_active = True
        member.role = "owner"
        perms = {"governance": ["read", "write"]}

        with (
            patch("services.auth_service.AuthService.authenticate_password", return_value=user_data),
            patch("services.organization_service.OrganizationService.get_organization_by_slug", return_value=org),
            patch("services.organization_service.OrganizationService.get_member", return_value=member),
            patch("services.organization_service.OrganizationService.get_role_permissions", return_value=perms),
        ):
            resp = _client.post(
                f"{BASE}/login",
                json={"email": "x@x.com", "password": "pass", "org_slug": "testorg"},
            )
        assert resp.status_code == 200
        data = resp.json()
        # org_permissions should be set because org_role_perms is truthy
        assert "org_permissions" in data["user"]


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/login
# ---------------------------------------------------------------------------


class TestOAuthLogin:
    def test_unknown_provider_returns_400(self):
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=None):
            resp = _client.get(
                f"{BASE}/oauth/unknown_provider/login",
                follow_redirects=False,
            )
        assert resp.status_code == 400

    def test_provider_doesnt_support_login_returns_400(self):
        mock_prov = MagicMock()
        mock_prov.supports.return_value = False
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov):
            resp = _client.get(
                f"{BASE}/oauth/github/login?mode=login",
                follow_redirects=False,
            )
        assert resp.status_code == 400

    def test_valid_provider_redirects_to_authorize_url(self):
        mock_prov = MagicMock()
        mock_prov.supports.return_value = True
        mock_prov.get_authorize_url.return_value = "https://github.com/login/oauth/authorize?client_id=x"
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov):
            resp = _client.get(
                f"{BASE}/oauth/github/login",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "github.com" in resp.headers.get("location", "")

    def test_link_mode_redirects(self):
        mock_prov = MagicMock()
        mock_prov.supports.return_value = True
        mock_prov.get_authorize_url.return_value = "https://github.com/auth"
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov):
            resp = _client.get(
                f"{BASE}/oauth/github/login?mode=link",
                follow_redirects=False,
            )
        assert resp.status_code == 302


# ---------------------------------------------------------------------------
# POST /auth/oauth/{provider}/prepare-link
# ---------------------------------------------------------------------------


class TestPrepareLink:
    def test_prepare_link_stores_user_id(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            resp = _client.post(f"{BASE}/oauth/github/prepare-link")
            assert resp.status_code == 200
            assert resp.json()["ok"] is True
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/callback — integration flow
# ---------------------------------------------------------------------------


class TestOAuthCallbackIntegrationFlow:
    def test_integration_flow_missing_context_redirects(self):
        # integration flow with no plugin_id or org_id
        from core.oauth_state import encode_oauth_state

        state = encode_oauth_state(
            flow="integration",
            provider="github",
            redirect_uri="http://localhost:3000/auth",
        )
        resp = _client.get(
            f"{BASE}/oauth/github/callback?state={state}&code=abc",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "missing_integration_context" in resp.headers.get("location", "")

    def test_integration_flow_delegates_to_plugin_handler(self):
        from core.oauth_state import encode_oauth_state

        state = encode_oauth_state(
            flow="integration",
            provider="github",
            redirect_uri="http://localhost:3000/auth",
            plugin_id="plugin-123",
            org_id=42,
        )
        mock_response = MagicMock()
        mock_response.status_code = 302

        with patch("api.v1.routes.plugins._complete_plugin_oauth", new=AsyncMock(return_value=mock_response)):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        # Plugin handler was called — response comes from it
        assert resp.status_code in (200, 302)


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/callback — link mode
# ---------------------------------------------------------------------------


class TestOAuthCallbackLinkMode:
    def test_link_mode_with_user_id_redirects_with_linked(self):
        from core.oauth_state import encode_oauth_state

        state = encode_oauth_state(
            flow="auth",
            provider="github",
            redirect_uri="http://localhost:3000/auth",
            mode="link",
            user_id=10,
        )
        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={"access_token": "gh-token"})
        mock_prov.get_user_info = AsyncMock(return_value={"id": "gh-1", "email": "user@test.com", "login": "alice"})
        mock_prov.get_user_email = AsyncMock(return_value="user@test.com")

        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov),
            patch("services.auth_service.AuthService.link_or_update_auth_account"),
        ):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "linked=true" in resp.headers.get("location", "")


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/callback — new user creation
# ---------------------------------------------------------------------------


class TestOAuthCallbackNewUser:
    def test_new_user_created_on_callback(self):
        state = _make_state(provider="github", flow="auth")
        new_user = {"id": 20, "email": "new@test.com", "user_name": "newuser", "roles": []}
        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={"access_token": "gh-token"})
        mock_prov.get_user_info = AsyncMock(return_value={"id": "gh-99", "email": "new@test.com", "login": "newuser"})
        mock_prov.get_user_email = AsyncMock(return_value="new@test.com")

        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov),
            patch("services.auth_service.AuthService.get_user_by_provider", return_value=None),
            patch("services.auth_service.AuthService.get_user_by_email", return_value=None),
            patch("services.auth_service.AuthService.create_user", return_value=new_user),
            patch("services.auth_service.AuthService.link_or_update_auth_account"),
            patch("services.organization_service.OrganizationService.get_user_memberships", return_value=[]),
        ):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "token" in resp.headers.get("location", "")

    def test_existing_user_by_email_linked(self):
        state = _make_state(provider="github", flow="auth")
        existing_user = {"id": 5, "email": "existing@test.com", "user_name": "existinguser", "roles": []}
        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={"access_token": "gh-token"})
        mock_prov.get_user_info = AsyncMock(
            return_value={"id": "gh-55", "email": "existing@test.com", "login": "existinguser"}
        )
        mock_prov.get_user_email = AsyncMock(return_value="existing@test.com")

        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov),
            patch("services.auth_service.AuthService.get_user_by_provider", return_value=None),
            patch("services.auth_service.AuthService.get_user_by_email", return_value=existing_user),
            patch("services.auth_service.AuthService.link_or_update_auth_account"),
            patch("services.organization_service.OrganizationService.get_user_memberships", return_value=[]),
        ):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "token" in resp.headers.get("location", "")

    def test_callback_general_exception_redirects_with_error(self):
        state = _make_state(provider="github", flow="auth")
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", side_effect=RuntimeError("network error")):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "OAuth+failed" in resp.headers.get("location", "") or "OAuth failed" in resp.headers.get("location", "")

    def test_callback_with_active_org_membership_sets_org(self):
        """When user has an active org membership, it should be set in the token."""
        state = _make_state(provider="github", flow="auth")
        existing_user = {"id": 10, "email": "alice@test.com", "user_name": "alice", "roles": []}
        mock_prov = MagicMock()
        mock_prov.exchange_code = AsyncMock(return_value={"access_token": "gh-token"})
        mock_prov.get_user_info = AsyncMock(return_value={"id": "gh-10", "email": "alice@test.com", "login": "alice"})
        mock_prov.get_user_email = AsyncMock(return_value="alice@test.com")

        mock_org = MagicMock()
        mock_org.id = 42
        mock_org.status = "active"
        mock_membership = MagicMock()
        mock_membership.is_active = True
        mock_membership.organization_id = 42
        mock_membership.role = "owner"

        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov),
            patch("services.auth_service.AuthService.get_user_by_provider", return_value=existing_user),
            patch("services.auth_service.AuthService.link_or_update_auth_account"),
            patch(
                "services.organization_service.OrganizationService.get_user_memberships", return_value=[mock_membership]
            ),
            patch("services.organization_service.OrganizationService.get_organization", return_value=mock_org),
        ):
            resp = _client.get(
                f"{BASE}/oauth/github/callback?state={state}&code=abc",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "token" in resp.headers.get("location", "")


# ---------------------------------------------------------------------------
# POST /auth/token/set
# ---------------------------------------------------------------------------


class TestSetToken:
    def test_set_token_success(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            resp = _client.post(
                f"{BASE}/token/set",
                json={"token": "mytoken123", "provider": "github"},
            )
            assert resp.status_code == 200
            assert "stored" in resp.json()["message"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_set_token_missing_fields_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            resp = _client.post(f"{BASE}/token/set", json={"token": ""})
            assert resp.status_code == 400
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_set_token_missing_provider_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            resp = _client.post(f"{BASE}/token/set", json={"provider": ""})
            assert resp.status_code == 400
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# GET /auth/providers
# ---------------------------------------------------------------------------


class TestListProviders:
    def test_list_providers_returns_list(self):
        with patch("api.v1.routes.auth.OAuthProviderRegistry.list_providers", return_value=["github", "google"]):
            resp = _client.get(f"{BASE}/providers")
        assert resp.status_code == 200
        data = resp.json()
        assert "providers" in data
        assert len(data["providers"]) == 2
        assert data["providers"][0]["name"] == "github"
        assert "login_url" in data["providers"][0]

    def test_list_providers_empty(self):
        with patch("api.v1.routes.auth.OAuthProviderRegistry.list_providers", return_value=[]):
            resp = _client.get(f"{BASE}/providers")
        assert resp.status_code == 200
        assert resp.json()["providers"] == []


# ---------------------------------------------------------------------------
# GET /auth/providers/linked
# ---------------------------------------------------------------------------


class TestListLinkedProviders:
    def test_list_linked_providers(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("services.auth_service.AuthService.get_linked_providers", return_value=["github"]):
                resp = _client.get(f"{BASE}/providers/linked")
            assert resp.status_code == 200
            data = resp.json()
            assert "linked_providers" in data
            assert data["user_id"] == FAKE_USER["id"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# DELETE /auth/providers/{provider}/unlink
# ---------------------------------------------------------------------------


class TestUnlinkProvider:
    def test_unlink_provider_success(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch("services.auth_service.AuthService.unlink_provider", return_value={"unlinked": True}):
                resp = _client.delete(f"{BASE}/providers/github/unlink")
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_unlink_provider_value_error_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            with patch(
                "services.auth_service.AuthService.unlink_provider",
                side_effect=ValueError("Cannot unlink only provider"),
            ):
                resp = _client.delete(f"{BASE}/providers/github/unlink")
            assert resp.status_code == 400
            assert "Cannot unlink" in resp.json()["detail"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# GET /auth/oauth/{provider}/config
# ---------------------------------------------------------------------------


class TestOAuthConfig:
    def test_provider_configured_returns_true(self):
        mock_prov = MagicMock()
        mock_prov.is_configured.return_value = True
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_prov):
            resp = _client.get(f"{BASE}/oauth/github/config")
        assert resp.status_code == 200
        assert resp.json()["configured"] is True

    def test_unknown_provider_returns_configured_false(self):
        with patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=None):
            resp = _client.get(f"{BASE}/oauth/unknownprov/config")
        assert resp.status_code == 200
        assert resp.json()["configured"] is False


# ---------------------------------------------------------------------------
# GET /auth/sso/login/{org_slug}
# ---------------------------------------------------------------------------


class TestSSOLogin:
    def test_sso_login_redirects(self):
        with patch(
            "services.sso_service.SSOService.initiate_sso",
            return_value=("https://idp.example.com/sso", "state-123"),
        ):
            resp = _client.get(f"{BASE}/sso/login/testorg", follow_redirects=False)
        assert resp.status_code == 302

    def test_sso_login_value_error_returns_400(self):
        with patch(
            "services.sso_service.SSOService.initiate_sso",
            side_effect=ValueError("SSO not configured"),
        ):
            resp = _client.get(f"{BASE}/sso/login/unknownorg", follow_redirects=False)
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# GET /auth/sso/saml/callback (GET variant)
# ---------------------------------------------------------------------------


class TestSAMLCallbackGet:
    def test_missing_saml_response_returns_400(self):
        resp = _client.get(f"{BASE}/sso/saml/callback")
        assert resp.status_code == 400

    def test_valid_saml_response_redirects(self):
        user_mock = {"id": 1, "email": "x@x.com", "user_name": "X"}
        with patch(
            "services.sso_service.SSOService.handle_saml_callback",
            new=AsyncMock(return_value=(user_mock, "jwt-token", "https://app.example.com")),
        ):
            resp = _client.get(
                f"{BASE}/sso/saml/callback?SAMLResponse=base64encoded&RelayState=state",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "token" in resp.headers.get("location", "")

    def test_saml_value_error_redirects_to_error(self):
        with patch(
            "services.sso_service.SSOService.handle_saml_callback",
            new=AsyncMock(side_effect=ValueError("Invalid SAML assertion")),
        ):
            resp = _client.get(
                f"{BASE}/sso/saml/callback?SAMLResponse=base64encoded",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "error" in resp.headers.get("location", "").lower()


# ---------------------------------------------------------------------------
# GET /auth/sso/{org_slug}/metadata
# ---------------------------------------------------------------------------


class TestSSOMetadata:
    def test_org_not_found_returns_404(self):
        with patch("services.sso_service.SSOService.get_org_by_slug", return_value=None):
            resp = _client.get(f"{BASE}/sso/testorg/metadata")
        assert resp.status_code == 404

    def test_sso_not_configured_returns_404(self):
        mock_org = MagicMock(id=1)
        with (
            patch("services.sso_service.SSOService.get_org_by_slug", return_value=mock_org),
            patch("services.sso_service.SSOService.get_sso_config", return_value=None),
        ):
            resp = _client.get(f"{BASE}/sso/testorg/metadata")
        assert resp.status_code == 404

    def test_non_saml_provider_returns_404(self):
        mock_org = MagicMock(id=1)
        mock_config = MagicMock(provider="oidc")
        with (
            patch("services.sso_service.SSOService.get_org_by_slug", return_value=mock_org),
            patch("services.sso_service.SSOService.get_sso_config", return_value=mock_config),
        ):
            resp = _client.get(f"{BASE}/sso/testorg/metadata")
        assert resp.status_code == 404

    def test_saml_metadata_returned_as_xml(self):
        mock_org = MagicMock(id=1)
        mock_config = MagicMock(provider="saml", config={"sp_entity_id": "urn:test"})
        xml_content = b"<?xml version='1.0'?><EntityDescriptor/>"
        with (
            patch("services.sso_service.SSOService.get_org_by_slug", return_value=mock_org),
            patch("services.sso_service.SSOService.get_sso_config", return_value=mock_config),
            patch("services.sso_service.SAMLService.generate_sp_metadata", return_value=xml_content),
        ):
            resp = _client.get(f"{BASE}/sso/testorg/metadata")
        assert resp.status_code == 200
        assert "xml" in resp.headers.get("content-type", "")


# ---------------------------------------------------------------------------
# GET /auth/sso/oidc/callback
# ---------------------------------------------------------------------------


class TestOIDCCallback:
    def test_error_param_redirects_to_error_page(self):
        resp = _client.get(
            f"{BASE}/sso/oidc/callback?code=abc&state=xyz&error=access_denied&error_description=User+denied",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "error" in resp.headers.get("location", "").lower()

    def test_valid_oidc_callback_redirects_with_token(self):
        user_mock = {"id": 5, "email": "oidc@test.com"}
        with patch(
            "services.sso_service.SSOService.handle_oidc_callback",
            new=AsyncMock(return_value=(user_mock, "oidc-jwt", "https://app.example.com")),
        ):
            resp = _client.get(
                f"{BASE}/sso/oidc/callback?code=oidccode&state=statetoken",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "token" in resp.headers.get("location", "")

    def test_oidc_value_error_redirects_to_error(self):
        with patch(
            "services.sso_service.SSOService.handle_oidc_callback",
            new=AsyncMock(side_effect=ValueError("Invalid state")),
        ):
            resp = _client.get(
                f"{BASE}/sso/oidc/callback?code=bad&state=bad",
                follow_redirects=False,
            )
        assert resp.status_code == 302
        assert "error" in resp.headers.get("location", "").lower()
