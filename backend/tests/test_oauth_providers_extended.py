"""Extended tests for OAuth provider implementations."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from core.config import get_settings
from plugins.version_control.azure_devops.plugin import AzureDevOpsPlugin
from services.oauth_providers import (
    GitHubProvider,
    GoogleProvider,
    OAuthCapability,
    UserIdentity,
)


def _mock_http_client(response):
    """Patch httpx.AsyncClient with a mock response."""
    ctx = patch("httpx.AsyncClient")
    mock_client = ctx.start()
    inst = mock_client.return_value
    inst.__aenter__ = AsyncMock(return_value=inst)
    inst.__aexit__ = AsyncMock(return_value=False)
    inst.post = AsyncMock(return_value=response)
    inst.get = AsyncMock(return_value=response)
    return ctx


def _ok_response(data):
    resp = MagicMock()
    resp.json.return_value = data
    resp.status_code = 200
    resp.raise_for_status = MagicMock()
    return resp


class TestGitHubProvider:
    def setup_method(self):
        get_settings.cache_clear()
        with patch.dict(
            os.environ,
            {
                "GH_CLIENT_ID": "gh_id",
                "GH_CLIENT_SECRET": "gh_secret",
            },
        ):
            self.provider = GitHubProvider()
        get_settings.cache_clear()

    def test_get_authorize_url(self):
        url = self.provider.get_authorize_url(
            "http://localhost/cb",
            "state123",
        )
        assert "github.com/login/oauth/authorize" in url
        assert "client_id=gh_id" in url
        assert "state=state123" in url

    def test_login_scopes_are_identity_only(self):
        """Guard: login OAuth must not carry integration/repo scopes."""
        scopes = set(self.provider.scopes.replace(",", " ").split())
        assert "read:user" in scopes
        assert "user:email" in scopes
        # Integration scopes must NOT be in login scopes
        forbidden = {"repo", "admin:org_hook", "admin:repo_hook", "workflow", "read:org"}
        for scope in forbidden:
            assert scope not in scopes, (
                f"Forbidden scope '{scope}' found in login scopes. Integration scopes belong in the GitHub App."
            )

    def test_capabilities(self):
        assert self.provider.supports(
            OAuthCapability.LOGIN_MODE,
        )
        assert self.provider.supports(
            OAuthCapability.LINK_MODE,
        )
        assert not self.provider.supports(
            OAuthCapability.REFRESH_TOKEN,
        )

    @pytest.mark.asyncio
    async def test_exchange_code(self):
        resp = _ok_response(
            {
                "access_token": "gho_abc",
                "token_type": "bearer",
            }
        )
        ctx = _mock_http_client(resp)
        try:
            result = await self.provider.exchange_code(
                "code123",
                "http://localhost/cb",
            )
            assert result["access_token"] == "gho_abc"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_get_user_info(self):
        resp = _ok_response(
            {
                "id": 12345,
                "login": "octocat",
                "name": "Octo Cat",
            }
        )
        ctx = _mock_http_client(resp)
        try:
            result = await self.provider.get_user_info(
                "token_abc",
            )
            assert result["login"] == "octocat"
        finally:
            ctx.stop()

    def test_extract_user_identity(self):
        info = {
            "id": 42,
            "name": "Dev User",
            "login": "devuser",
        }
        identity = self.provider.extract_user_identity(
            info,
            "dev@example.com",
        )
        assert isinstance(identity, UserIdentity)
        assert identity.user_id == "42"
        assert identity.display_name == "Dev User"


class TestGoogleProvider:
    def setup_method(self):
        get_settings.cache_clear()
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "g_id",
                "GOOGLE_CLIENT_SECRET": "g_secret",
            },
        ):
            self.provider = GoogleProvider()
        get_settings.cache_clear()

    def test_get_authorize_url(self):
        url = self.provider.get_authorize_url(
            "http://localhost/cb",
            "s1",
        )
        assert "accounts.google.com" in url
        assert "client_id=g_id" in url
        assert "access_type=offline" in url

    def test_capabilities(self):
        assert self.provider.supports(
            OAuthCapability.LOGIN_MODE,
        )
        assert self.provider.supports(
            OAuthCapability.REFRESH_TOKEN,
        )
        assert not self.provider.supports(
            OAuthCapability.LINK_MODE,
        )

    @pytest.mark.asyncio
    async def test_exchange_code(self):
        resp = _ok_response(
            {
                "access_token": "ya29.abc",
                "refresh_token": "1//ref",
            }
        )
        ctx = _mock_http_client(resp)
        try:
            result = await self.provider.exchange_code(
                "code_g",
                "http://localhost/cb",
            )
            assert result["access_token"] == "ya29.abc"
        finally:
            ctx.stop()

    def test_extract_user_identity(self):
        info = {"id": "google_123", "name": "Jane Doe"}
        identity = self.provider.extract_user_identity(
            info,
            "jane@gmail.com",
        )
        assert identity.user_id == "google_123"
        assert identity.display_name == "Jane Doe"


class TestAzureDevOpsPlugin:
    """Tests for Azure DevOps OAuth via the plugin (not the global provider)."""

    def setup_method(self):
        get_settings.cache_clear()
        self.plugin = AzureDevOpsPlugin()
        get_settings.cache_clear()

    def test_get_authorize_url(self):
        get_settings.cache_clear()
        with patch.dict(
            os.environ,
            {
                "ADO_CLIENT_ID": "az_id",
                "AZURE_DEVOPS_TENANT_ID": "organizations",
            },
        ):
            url = self.plugin.get_authorize_url(
                "az_id",
                "http://localhost/cb",
                "st1",
            )
        get_settings.cache_clear()
        assert "login.microsoftonline.com" in url
        assert "client_id=az_id" in url
        assert "state=st1" in url

    @pytest.mark.asyncio
    async def test_exchange_code_success(self):
        resp = _ok_response(
            {
                "access_token": "eyJ_az",
                "refresh_token": "0.ARUA",
                "expires_in": 3600,
                "token_type": "Bearer",
            }
        )
        ctx = _mock_http_client(resp)
        try:
            get_settings.cache_clear()
            with patch.dict(
                os.environ,
                {
                    "ADO_CLIENT_ID": "az_id",
                    "ADO_CLIENT_SECRET": "az_secret",
                    "AZURE_DEVOPS_TENANT_ID": "organizations",
                },
            ):
                result = await self.plugin.exchange_code(
                    "az_code",
                    "http://localhost/cb",
                    "az_id",
                    "az_secret",
                )
            get_settings.cache_clear()
            assert result["access_token"] == "eyJ_az"
            assert result["refresh_token"] == "0.ARUA"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_exchange_code_failure(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = "invalid_grant: code expired"

        ctx = _mock_http_client(mock_resp)
        try:
            get_settings.cache_clear()
            with patch.dict(
                os.environ,
                {
                    "ADO_CLIENT_ID": "az_id",
                    "ADO_CLIENT_SECRET": "az_secret",
                    "AZURE_DEVOPS_TENANT_ID": "organizations",
                },
            ):
                with pytest.raises(
                    ValueError,
                    match="Token exchange failed",
                ):
                    await self.plugin.exchange_code(
                        "bad_code",
                        "http://localhost/cb",
                        "az_id",
                        "az_secret",
                    )
            get_settings.cache_clear()
        finally:
            ctx.stop()


class TestErrorHandling:
    @pytest.mark.asyncio
    async def test_github_exchange_http_error(self):
        get_settings.cache_clear()
        with patch.dict(
            os.environ,
            {
                "GH_CLIENT_ID": "id",
                "GH_CLIENT_SECRET": "sec",
            },
        ):
            provider = GitHubProvider()
        get_settings.cache_clear()

        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "401",
            request=MagicMock(),
            response=MagicMock(status_code=401),
        )
        ctx = _mock_http_client(mock_resp)
        try:
            with pytest.raises(httpx.HTTPStatusError):
                await provider.exchange_code(
                    "bad",
                    "http://localhost/cb",
                )
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_azure_plugin_missing_client_id(self):
        """Azure plugin should raise ValueError when client_id is empty."""
        plugin = AzureDevOpsPlugin()
        with pytest.raises(
            ValueError,
            match="not configured",
        ):
            plugin.get_authorize_url("", "http://x", "s")


# ─────────────────────────────────────────────────────────────
# GitHubProvider.get_user_email — missing coverage
# ─────────────────────────────────────────────────────────────


class TestGitHubProviderGetUserEmail:
    def setup_method(self):
        get_settings.cache_clear()
        with patch.dict(os.environ, {"GH_CLIENT_ID": "id", "GH_CLIENT_SECRET": "sec"}):
            self.provider = GitHubProvider()
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_returns_primary_verified_email(self):
        emails = [
            {"email": "other@x.com", "primary": False, "verified": True},
            {"email": "main@x.com", "primary": True, "verified": True},
        ]
        ctx = _mock_http_client(_ok_response(emails))
        try:
            result = await self.provider.get_user_email("tok")
            assert result == "main@x.com"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_falls_back_to_first_email(self):
        emails = [{"email": "first@x.com", "primary": False, "verified": False}]
        ctx = _mock_http_client(_ok_response(emails))
        try:
            result = await self.provider.get_user_email("tok")
            assert result == "first@x.com"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_raises_when_no_emails(self):
        ctx = _mock_http_client(_ok_response([]))
        try:
            with pytest.raises(ValueError, match="No email"):
                await self.provider.get_user_email("tok")
        finally:
            ctx.stop()


# ─────────────────────────────────────────────────────────────
# GoogleProvider — missing coverage
# ─────────────────────────────────────────────────────────────


class TestGoogleProviderExtended:
    def setup_method(self):
        get_settings.cache_clear()
        with patch.dict(
            os.environ,
            {
                "GOOGLE_CLIENT_ID": "g_id",
                "GOOGLE_CLIENT_SECRET": "g_sec",
            },
        ):
            self.provider = GoogleProvider()
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_get_user_info(self):
        user_data = {"id": "123", "email": "user@gmail.com", "name": "Test User"}
        ctx = _mock_http_client(_ok_response(user_data))
        try:
            result = await self.provider.get_user_info("tok")
            assert result["email"] == "user@gmail.com"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_get_user_email(self):
        user_data = {"email": "user@gmail.com"}
        ctx = _mock_http_client(_ok_response(user_data))
        try:
            result = await self.provider.get_user_email("tok")
            assert result == "user@gmail.com"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_get_user_email_raises_when_no_email(self):
        ctx = _mock_http_client(_ok_response({}))
        try:
            with pytest.raises(ValueError, match="No email"):
                await self.provider.get_user_email("tok")
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_refresh_access_token_returns_none_when_no_token(self):
        result = await self.provider.refresh_access_token("")
        assert result is None

    @pytest.mark.asyncio
    async def test_refresh_access_token_success(self):
        refresh_data = {"access_token": "new_tok", "expires_in": 3600, "token_type": "Bearer"}
        ctx = _mock_http_client(_ok_response(refresh_data))
        try:
            result = await self.provider.refresh_access_token("refresh_tok")
            assert result["access_token"] == "new_tok"
            assert result["refresh_token"] == "refresh_tok"
        finally:
            ctx.stop()

    @pytest.mark.asyncio
    async def test_refresh_access_token_handles_http_error(self):
        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "401", request=MagicMock(), response=MagicMock(status_code=401)
        )
        ctx = _mock_http_client(mock_resp)
        try:
            result = await self.provider.refresh_access_token("bad_refresh")
            assert result is None
        finally:
            ctx.stop()


# ─────────────────────────────────────────────────────────────
# OAuthProvider base class refresh_access_token
# ─────────────────────────────────────────────────────────────


class TestOAuthProviderBaseRefresh:
    @pytest.mark.asyncio
    async def test_base_refresh_returns_none(self):
        """Base class refresh_access_token returns None (line 91)."""
        from services.oauth_providers import OAuthProvider

        # Calling the default implementation via GitHubProvider (no refresh support)
        get_settings.cache_clear()
        with patch.dict(os.environ, {"GH_CLIENT_ID": "id", "GH_CLIENT_SECRET": "sec"}):
            provider = GitHubProvider()
        get_settings.cache_clear()
        result = await OAuthProvider.refresh_access_token(provider, "tok")
        assert result is None
