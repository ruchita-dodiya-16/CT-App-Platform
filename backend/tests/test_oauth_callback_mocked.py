"""
OAuth callback and login redirect tests with third-party I/O mocked.

Real providers (GitHub, Google, Azure) are not contacted; registry entries
are replaced with AsyncMock/MagicMock instances.

The OAuth state is now a signed JWT produced by core.oauth_state.encode_oauth_state;
tests use that helper directly to build valid state tokens.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.oauth_state import encode_oauth_state
from services.oauth_providers import UserIdentity


@pytest.fixture
def mock_github_oauth_provider():
    prov = MagicMock()
    prov.supports = MagicMock(return_value=True)
    prov.get_authorize_url = MagicMock(return_value="https://github.com/login/oauth/authorize?mock=1")
    prov.exchange_code = AsyncMock(return_value={"access_token": "mock_access", "scope": "read:user"})
    prov.get_user_info = AsyncMock(return_value={"id": 99, "login": "mockuser"})
    prov.get_user_email = AsyncMock(return_value="mockoauth@example.com")
    prov.extract_user_identity = MagicMock(return_value=UserIdentity(user_id="99", display_name="mockuser"))
    return prov


class TestOAuthLoginRedirect:
    def test_oauth_login_redirects_to_provider(self, client, mock_github_oauth_provider):
        with patch(
            "api.v1.routes.auth.OAuthProviderRegistry.get",
            return_value=mock_github_oauth_provider,
        ):
            r = client.get(
                "/v1/auth/oauth/github/login",
                follow_redirects=False,
            )
        assert r.status_code in (302, 307)
        assert "github.com" in (r.headers.get("location") or "")
        mock_github_oauth_provider.get_authorize_url.assert_called_once()


class TestOAuthCallbackMocked:
    def test_callback_invalid_state_redirects_with_error(self, client, mock_github_oauth_provider):
        """A garbage state string is not a valid JWT — callback redirects with error."""
        with patch(
            "api.v1.routes.auth.OAuthProviderRegistry.get",
            return_value=mock_github_oauth_provider,
        ):
            r = client.get(
                "/v1/auth/oauth/github/callback?code=abc&state=not-a-jwt",
                follow_redirects=False,
            )
        # New implementation: redirects to frontend with error query param
        assert r.status_code in (302, 307)
        location = r.headers.get("location", "")
        assert "error" in location or "invalid" in location

    def test_callback_missing_state_redirects_with_error(self, client, mock_github_oauth_provider):
        """Missing state parameter should redirect with error."""
        with patch(
            "api.v1.routes.auth.OAuthProviderRegistry.get",
            return_value=mock_github_oauth_provider,
        ):
            r = client.get(
                "/v1/auth/oauth/github/callback?code=abc",
                follow_redirects=False,
            )
        assert r.status_code in (302, 307)
        location = r.headers.get("location", "")
        assert "error" in location

    def test_callback_missing_code_redirects_with_error(self, client, mock_github_oauth_provider):
        """Valid state JWT but no code → redirect with error."""
        state_token = encode_oauth_state(
            flow="auth",
            provider="github",
            redirect_uri="http://localhost:3000/auth",
            mode="login",
        )
        with patch(
            "api.v1.routes.auth.OAuthProviderRegistry.get",
            return_value=mock_github_oauth_provider,
        ):
            r = client.get(
                f"/v1/auth/oauth/github/callback?state={state_token}",
                follow_redirects=False,
            )
        assert r.status_code in (302, 307, 400)

    def test_callback_login_success_redirects_with_token_query(self, client, mock_github_oauth_provider):
        """Valid state JWT + mocked exchange + mocked user persistence → success redirect."""
        state_token = encode_oauth_state(
            flow="auth",
            provider="github",
            redirect_uri="http://localhost:3000/auth",
            mode="login",
        )
        fake_user = {
            "id": 501,
            "email": "mockoauth@example.com",
            "user_name": "mockuser",
            "roles": [],
            "provider": "github",
        }
        with (
            patch("api.v1.routes.auth.OAuthProviderRegistry.get", return_value=mock_github_oauth_provider),
            patch("api.v1.routes.auth.AuthService.get_user_by_provider", return_value=None),
            patch("api.v1.routes.auth.AuthService.get_user_by_email", return_value=None),
            patch("api.v1.routes.auth.AuthService.create_user", return_value=fake_user),
            patch("api.v1.routes.auth.AuthService.link_or_update_auth_account", return_value=None),
            patch("api.v1.routes.auth.OrganizationService.get_user_memberships", return_value=[]),
        ):
            r = client.get(
                f"/v1/auth/oauth/github/callback?code=mockcode&state={state_token}",
                follow_redirects=False,
            )

        assert r.status_code in (302, 307)
        loc = r.headers.get("location", "")
        assert "auth" in loc
        assert "token=" in loc
        assert "mockoauth%40example.com" in loc or "mockoauth@example.com" in loc
