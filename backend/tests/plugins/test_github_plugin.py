"""Tests for GitHub plugin (GitHub App mode)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.version_control.github.plugin import GitHubPlugin


@pytest.fixture
def gh():
    return GitHubPlugin()


class TestMetadata:
    def test_plugin_id(self, gh):
        assert gh.plugin_id == "github"

    def test_category(self, gh):
        assert gh.category == PluginCategory.VERSION_CONTROL

    def test_capabilities(self, gh):
        assert PluginCapability.FETCH_REPOS in gh.capabilities
        assert PluginCapability.LIST_PULL_REQUESTS in gh.capabilities
        assert PluginCapability.APP_INSTALL in gh.capabilities
        # OAuth capability must NOT be present after migration
        assert PluginCapability.OAUTH not in gh.capabilities

    def test_credential_type_is_app_key(self, gh):
        assert gh.credential_policy.credential_type == CredentialType.APP_PRIVATE_KEY

    def test_supports_refresh(self, gh):
        assert gh.credential_policy.supports_refresh is True


class TestValidateCredential:
    @pytest.mark.asyncio
    async def test_valid_token(self, gh):
        with patch.object(gh, "verify_token_remote", new_callable=AsyncMock) as mock_v:
            mock_v.return_value = {"ok": True, "login": "octocat"}
            assert await gh.validate_credential(1, "good") is True

    @pytest.mark.asyncio
    async def test_invalid_token(self, gh):
        with patch.object(gh, "verify_token_remote", new_callable=AsyncMock) as mock_v:
            mock_v.return_value = {"ok": False, "error": "bad"}
            assert await gh.validate_credential(1, "bad") is False

    @pytest.mark.asyncio
    async def test_exception_returns_false(self, gh):
        with patch.object(gh, "verify_token_remote", new_callable=AsyncMock) as mock_v:
            mock_v.side_effect = Exception("timeout")
            assert await gh.validate_credential(1, "tok") is False


class TestVerifyTokenRemote:
    @pytest.mark.asyncio
    async def test_missing_token(self, gh):
        result = await gh.verify_token_remote("")
        assert result == {"ok": False, "error": "missing"}

    @pytest.mark.asyncio
    async def test_success(self, gh):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"login": "octocat", "id": 42}
        mock_resp.headers = {"X-OAuth-Scopes": "repo,user"}
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await gh.verify_token_remote("tok")
        assert result["ok"] is True
        assert result["login"] == "octocat"


class TestListRepositories:
    @pytest.mark.asyncio
    async def test_returns_repos(self, gh):
        """list_repositories uses /installation/repositories (App-scoped)."""
        mock_resp = MagicMock(status_code=200)
        # App endpoint returns {"repositories": [...], "total_count": N}
        mock_resp.json.return_value = {
            "repositories": [
                {
                    "id": 1,
                    "name": "repo1",
                    "full_name": "user/repo1",
                    "private": False,
                    "default_branch": "main",
                    "html_url": "https://github.com/user/repo1",
                    "owner": {"login": "user"},
                },
            ]
        }
        mock_resp.links = {}
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await gh.list_repositories("ghs_tok", {})

        assert len(result) == 1
        assert result[0]["name"] == "repo1"
        # Verify the App endpoint was called, not the OAuth user endpoint
        called_url = mock_client.get.call_args[0][0]
        assert "/installation/repositories" in called_url


class TestListBranches:
    @pytest.mark.asyncio
    async def test_returns_branches(self, gh):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = [
            {"name": "main", "protected": True, "commit": {"sha": "abc123"}},
        ]
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await gh.list_branches("tok", {"owner": "user", "name": "repo1"})
        assert result[0]["name"] == "main"
        assert result[0]["commit"] == "abc123"

    @pytest.mark.asyncio
    async def test_raises_on_missing_owner(self, gh):
        with pytest.raises(ValueError, match="owner/name missing"):
            await gh.list_branches("tok", {"name": "repo"})


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_extracts_event_from_headers(self, gh):
        result = await gh.handle_webhook(1, {}, {"x-github-event": "push"})
        assert result["status"] == "processed"
        assert result["category"] == "commit"  # push maps to "commit" category

    @pytest.mark.asyncio
    async def test_unknown_event(self, gh):
        result = await gh.handle_webhook(1, {}, {})
        assert result["status"] == "processed"
        assert result["category"] == "other"


class TestRefreshCredential:
    @pytest.mark.asyncio
    async def test_default_returns_none(self, gh):
        result = await gh.refresh_credential(1, {})
        assert result is None
