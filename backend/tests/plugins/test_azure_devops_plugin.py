"""Tests for Azure DevOps plugin."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.categories import PluginCapability, PluginCategory
from plugins.version_control.azure_devops.plugin import AzureDevOpsPlugin, _ado_get


@pytest.fixture
def ado():
    return AzureDevOpsPlugin()


class TestMetadata:
    def test_plugin_id(self, ado):
        assert ado.plugin_id == "azure_devops"

    def test_category(self, ado):
        assert ado.category == PluginCategory.VERSION_CONTROL

    def test_capabilities(self, ado):
        expected = {
            PluginCapability.OAUTH,
            PluginCapability.WEBHOOKS,
            PluginCapability.FETCH_REPOS,
            PluginCapability.FETCH_BRANCHES,
            PluginCapability.CLONE_REPO,
            PluginCapability.VERIFY_TOKEN,
        }
        assert ado.capabilities == expected

    def test_credential_policy(self, ado):
        assert ado.credential_policy.supports_refresh is True
        assert ado.credential_policy.ttl_seconds == 3600


class TestValidateCredential:
    @pytest.mark.asyncio
    async def test_valid_token(self, ado):
        with patch.object(ado, "verify_token", new_callable=AsyncMock) as mock_verify:
            mock_verify.return_value = {"ok": True, "display_name": "user"}
            result = await ado.validate_credential(1, "good-token")
            assert result is True
            mock_verify.assert_awaited_once_with("good-token")

    @pytest.mark.asyncio
    async def test_invalid_token(self, ado):
        with patch.object(ado, "verify_token", new_callable=AsyncMock) as mock_verify:
            mock_verify.return_value = {"ok": False, "error": "expired"}
            result = await ado.validate_credential(1, "bad-token")
            assert result is False

    @pytest.mark.asyncio
    async def test_exception_returns_false(self, ado):
        with patch.object(ado, "verify_token", new_callable=AsyncMock) as mock_verify:
            mock_verify.side_effect = RuntimeError("network")
            result = await ado.validate_credential(1, "any")
            assert result is False


class TestVerifyToken:
    @pytest.mark.asyncio
    async def test_missing_token(self, ado):
        result = await ado.verify_token("")
        assert result == {"ok": False, "error": "missing"}

    @pytest.mark.asyncio
    async def test_success(self, ado):
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "displayName": "Alice",
            "emailAddress": "a@b.com",
            "id": "u123",
        }
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await ado.verify_token("tok")
        assert result["ok"] is True
        assert result["display_name"] == "Alice"


class TestListRepositories:
    @pytest.mark.asyncio
    async def test_with_org_and_project(self, ado):
        repos = [
            {
                "id": "r1",
                "name": "repo1",
                "defaultBranch": "refs/heads/main",
                "remoteUrl": "https://dev.azure.com/org/proj/_git/repo1",
                "project": {"id": "p1", "name": "proj"},
            }
        ]
        with patch.object(ado, "_list_repos", new_callable=AsyncMock) as mock_lr:
            mock_lr.return_value = repos
            result = await ado.list_repositories("tok", {"organization": "org", "project": "proj"})
            mock_lr.assert_awaited_once_with("tok", "org", "proj")
            assert len(result) == 1

    @pytest.mark.asyncio
    async def test_discovers_orgs_when_no_params(self, ado):
        with (
            patch.object(ado, "_list_organizations", new_callable=AsyncMock) as mock_orgs,
            patch.object(ado, "_list_projects", new_callable=AsyncMock) as mock_proj,
            patch.object(ado, "_list_repos", new_callable=AsyncMock) as mock_repos,
        ):
            mock_orgs.return_value = [{"name": "myorg"}]
            mock_proj.return_value = [{"name": "myproj"}]
            mock_repos.return_value = [{"id": "r1", "name": "repo"}]
            result = await ado.list_repositories("tok", {})
            assert len(result) == 1


class TestListBranches:
    @pytest.mark.asyncio
    async def test_returns_sorted_branches(self, ado):
        refs_payload = {
            "value": [
                {"name": "refs/heads/main", "objectId": "abc"},
                {"name": "refs/heads/dev", "objectId": "def"},
            ]
        }
        with patch("plugins.version_control.azure_devops.plugin._ado_get", new_callable=AsyncMock) as mock_get:
            mock_get.return_value = refs_payload
            repo = {"external_id": "r1", "owner": "org", "repo_data": {"organization": "org", "project_name": "proj"}}
            result = await ado.list_branches("tok", repo)
            assert result[0]["name"] == "dev"
            assert result[1]["name"] == "main"

    @pytest.mark.asyncio
    async def test_raises_on_incomplete_metadata(self, ado):
        with pytest.raises(ValueError, match="incomplete"):
            await ado.list_branches("tok", {"repo_data": {}})


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_returns_event_type(self, ado):
        result = await ado.handle_webhook(1, {"eventType": "git.push"}, {})
        assert result["status"] == "processed"
        assert result["event_type"] == "ado.git.push"

    @pytest.mark.asyncio
    async def test_unknown_event(self, ado):
        result = await ado.handle_webhook(1, {}, {})
        assert result["status"] == "processed"
        assert result["event_type"] == "ado.unknown"


class TestGetCredentialPolicy:
    def test_policy_fields(self, ado):
        p = ado.credential_policy
        assert p.refresh_threshold_pct == 0.17
        assert p.validate_interval == 7200


class TestErrorHandling:
    @pytest.mark.asyncio
    async def test_ado_get_raises_on_all_auth_failures(self):
        mock_resp = MagicMock(status_code=401)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            with pytest.raises(RuntimeError, match="authentication failed"):
                await _ado_get("https://example.com", "bad-tok")
