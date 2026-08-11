"""Comprehensive tests for the Jira plugin.

Covers:
- exchange_oauth_code (success + failure)
- connect() Cloud with pre-exchanged access_token
- connect() Cloud with auth code (legacy inline exchange)
- connect() Data Center PAT (success + invalid PAT)
- get_oauth_install_url
- disconnect() webhook cleanup
- refresh_credential()
- create_ticket()
- search_issues() (fetch_tickets)
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from plugins.ticket_orchestration.jira.plugin import (
    ATLASSIAN_AUTH_URL,
    ATLASSIAN_TOKEN_URL,
    JiraPlugin,
    _exchange_code_for_tokens,
)

# ── Helpers ────────────────────────────────────────────────────────────────────


def _mock_httpx_response(json_data: dict, status_code: int = 200) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.content = b"content"
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}", request=MagicMock(), response=resp
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp


def _make_async_client(response: MagicMock) -> AsyncMock:
    client = AsyncMock()
    client.post = AsyncMock(return_value=response)
    client.get = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _mock_plugin_row(
    *,
    deployment_type: str = "cloud",
    cloud_id: str = "cloud-abc",
    instance_url: str = "",
    access_token: str = "tok",
    refresh_token: str = "ref",
    webhook_ids: list | None = None,
    status: str = "connected",
) -> MagicMock:
    row = MagicMock()
    row.status = status
    row.access_token = access_token
    row.refresh_token = refresh_token
    row.integration_identifier = cloud_id or instance_url
    row.provider_data = {
        "deployment_type": deployment_type,
        "cloud_id": cloud_id,
        "instance_url": instance_url,
        "webhook_ids": webhook_ids or [],
    }
    return row


MOCK_RESOURCES = [{"id": "cloud-abc", "name": "Acme Corp", "url": "https://acme.atlassian.net"}]
MOCK_MYSELF_CLOUD = {
    "accountId": "account-1",
    "displayName": "Test User",
    "emailAddress": "test@acme.com",
}
MOCK_MYSELF_DC = {
    "name": "svc-account",
    "displayName": "Service Account",
    "emailAddress": "svc@company.com",
}
MOCK_PERSIST_RESULT = {
    "id": 42,
    "plugin_id": "jira",
    "status": "connected",
    "integration_identifier": "Acme Corp",
}


# ── Fixtures ───────────────────────────────────────────────────────────────────


@pytest.fixture
def plugin():
    return JiraPlugin()


# ── exchange_oauth_code ────────────────────────────────────────────────────────


class TestExchangeOauthCode:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        token_resp = _mock_httpx_response(
            {"access_token": "at_xyz", "refresh_token": "rt_xyz", "expires_in": 3600, "scope": "read:jira-work"}
        )
        client = _make_async_client(token_resp)
        with (
            patch("plugins.ticket_orchestration.jira.plugin.httpx.AsyncClient", return_value=client),
            patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.JIRA_CLIENT_ID = "client-id"
            mock_settings.return_value.JIRA_CLIENT_SECRET = "client-secret"
            result = await plugin.exchange_oauth_code(
                "auth-code-123", "https://api.example.com/v1/auth/oauth/jira/callback"
            )

        assert result["access_token"] == "at_xyz"
        assert result["refresh_token"] == "rt_xyz"

    @pytest.mark.asyncio
    async def test_failure_raises(self, plugin):
        err_resp = _mock_httpx_response({"error": "invalid_grant"}, status_code=400)
        client = _make_async_client(err_resp)
        with (
            patch("plugins.ticket_orchestration.jira.plugin.httpx.AsyncClient", return_value=client),
            patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.JIRA_CLIENT_ID = "client-id"
            mock_settings.return_value.JIRA_CLIENT_SECRET = "client-secret"
            with pytest.raises(httpx.HTTPStatusError):
                await plugin.exchange_oauth_code("bad-code", "https://api.example.com/callback")


# ── connect() Cloud ────────────────────────────────────────────────────────────


class TestConnectCloudWithAccessToken:
    """Route pre-exchanges the code — connect() receives access_token directly."""

    @pytest.mark.asyncio
    async def test_success(self, plugin):
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value=MOCK_MYSELF_CLOUD)
        mock_api.register_cloud_webhook = AsyncMock(return_value={"webhookRegistrationResult": []})

        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._get_accessible_resources",
                new=AsyncMock(return_value=MOCK_RESOURCES),
            ),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
            patch.object(plugin, "persist_connection", return_value=MOCK_PERSIST_RESULT),
            patch.object(plugin, "_cache_cloud_mapping"),
        ):
            result = await plugin.connect(
                99,
                {
                    "deployment_type": "cloud",
                    "access_token": "at_pre_exchanged",
                    "refresh_token": "rt_pre_exchanged",
                    "scopes": ["read:jira-work", "write:jira-work"],
                },
            )

        assert result["status"] == "connected"
        assert result["deployment_type"] == "cloud"
        assert result["site"] == "Acme Corp"

    @pytest.mark.asyncio
    async def test_persist_called_with_correct_args(self, plugin):
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value=MOCK_MYSELF_CLOUD)
        mock_api.register_cloud_webhook = AsyncMock(return_value={"webhookRegistrationResult": []})

        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._get_accessible_resources",
                new=AsyncMock(return_value=MOCK_RESOURCES),
            ),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
            patch.object(plugin, "persist_connection", return_value=MOCK_PERSIST_RESULT) as mock_persist,
            patch.object(plugin, "_cache_cloud_mapping"),
        ):
            await plugin.connect(
                99,
                {
                    "deployment_type": "cloud",
                    "access_token": "at_pre_exchanged",
                    "refresh_token": "rt_pre_exchanged",
                },
                user={"id": 7},
            )

        mock_persist.assert_called_once()
        call_kwargs = mock_persist.call_args
        assert call_kwargs.args[0] == 99  # org_id
        assert call_kwargs.kwargs["access_token"] == "at_pre_exchanged"
        assert call_kwargs.kwargs["refresh_token"] == "rt_pre_exchanged"
        assert call_kwargs.kwargs["connected_by"] == 7

    @pytest.mark.asyncio
    async def test_no_accessible_resources_raises(self, plugin):
        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._get_accessible_resources",
                new=AsyncMock(return_value=[]),
            ),
        ):
            with pytest.raises(ValueError, match="No accessible Atlassian Cloud sites"):
                await plugin.connect(
                    1,
                    {
                        "deployment_type": "cloud",
                        "access_token": "tok",
                        "refresh_token": "ref",
                    },
                )


class TestConnectCloudWithCode:
    """Legacy path: auth code is passed directly to connect() for inline exchange."""

    @pytest.mark.asyncio
    async def test_success(self, plugin):
        token_resp_data = {"access_token": "at_from_code", "refresh_token": "rt_from_code"}
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value=MOCK_MYSELF_CLOUD)
        mock_api.register_cloud_webhook = AsyncMock(return_value={"webhookRegistrationResult": []})

        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._exchange_code_for_tokens",
                new=AsyncMock(return_value=token_resp_data),
            ),
            patch(
                "plugins.ticket_orchestration.jira.plugin._get_accessible_resources",
                new=AsyncMock(return_value=MOCK_RESOURCES),
            ),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
            patch.object(plugin, "persist_connection", return_value=MOCK_PERSIST_RESULT),
            patch.object(plugin, "_cache_cloud_mapping"),
        ):
            result = await plugin.connect(
                1,
                {
                    "deployment_type": "cloud",
                    "code": "auth-code-abc",
                    "redirect_uri": "https://api.example.com/v1/auth/oauth/jira/callback",
                },
            )

        assert result["status"] == "connected"
        assert result["deployment_type"] == "cloud"


# ── connect() Data Center ──────────────────────────────────────────────────────


class TestConnectDataCenterPat:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value=MOCK_MYSELF_DC)
        mock_api.register_dc_webhook = AsyncMock(return_value={"id": "wh-dc-1"})

        with (
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
            patch.object(
                plugin,
                "persist_connection",
                return_value={
                    "id": 10,
                    "plugin_id": "jira",
                    "status": "connected",
                    "integration_identifier": "https://jira.company.com",
                },
            ),
        ):
            result = await plugin.connect(
                5,
                {
                    "deployment_type": "data_center",
                    "instance_url": "https://jira.company.com",
                    "pat": "PAT_secret_token",
                    "default_project_key": "SEC",
                },
            )

        assert result["status"] == "connected"
        assert result["deployment_type"] == "data_center"
        assert result["instance_url"] == "https://jira.company.com"

    @pytest.mark.asyncio
    async def test_persist_called_with_pat(self, plugin):
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value=MOCK_MYSELF_DC)
        mock_api.register_dc_webhook = AsyncMock(return_value={"id": "wh-dc-1"})

        with (
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
            patch.object(
                plugin,
                "persist_connection",
                return_value={
                    "id": 10,
                    "plugin_id": "jira",
                    "status": "connected",
                    "integration_identifier": "https://jira.company.com",
                },
            ) as mock_persist,
        ):
            await plugin.connect(
                5,
                {
                    "deployment_type": "data_center",
                    "instance_url": "https://jira.company.com",
                    "pat": "PAT_secret_token",
                },
            )

        call_kwargs = mock_persist.call_args.kwargs
        assert call_kwargs["access_token"] == "PAT_secret_token"
        assert call_kwargs["integration_identifier"] == "https://jira.company.com"

    @pytest.mark.asyncio
    async def test_missing_instance_url_raises(self, plugin):
        with pytest.raises(ValueError, match="instance_url and pat are required"):
            await plugin.connect(1, {"deployment_type": "data_center", "pat": "tok"})

    @pytest.mark.asyncio
    async def test_missing_pat_raises(self, plugin):
        with pytest.raises(ValueError, match="instance_url and pat are required"):
            await plugin.connect(1, {"deployment_type": "data_center", "instance_url": "https://jira.co"})

    @pytest.mark.asyncio
    async def test_invalid_pat_raises(self, plugin):
        """_JiraApiClient.get_myself raises HTTPStatusError on 401 → propagates out."""
        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "401 Unauthorized",
                request=MagicMock(),
                response=MagicMock(status_code=401),
            )
        )

        with patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api):
            with pytest.raises(httpx.HTTPStatusError):
                await plugin.connect(
                    1,
                    {
                        "deployment_type": "data_center",
                        "instance_url": "https://jira.company.com",
                        "pat": "INVALID_PAT",
                    },
                )


# ── get_oauth_install_url ──────────────────────────────────────────────────────


class TestGetOauthInstallUrl:
    def test_contains_correct_base_url(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "test-client-id"
            url = plugin.get_oauth_install_url("https://api.example.com/v1/auth/oauth/jira/callback", "state-123")
        assert url.startswith(ATLASSIAN_AUTH_URL)

    def test_contains_client_id(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "my-client-id"
            url = plugin.get_oauth_install_url("https://cb.example.com", "state-xyz")
        assert "my-client-id" in url

    def test_contains_required_scopes(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "cid"
            url = plugin.get_oauth_install_url("https://cb.example.com", "s")
        assert "offline_access" in url
        assert "read%3Ajira-work" in url or "read:jira-work" in url

    def test_contains_state(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "cid"
            url = plugin.get_oauth_install_url("https://cb.example.com", "my-state-token")
        assert "my-state-token" in url

    def test_contains_redirect_uri(self, plugin):
        callback = "https://api.example.com/v1/auth/oauth/jira/callback"
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "cid"
            url = plugin.get_oauth_install_url(callback, "s")
        assert "redirect_uri" in url

    def test_contains_consent_prompt(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_CLIENT_ID = "cid"
            url = plugin.get_oauth_install_url("https://cb.example.com", "s")
        assert "consent" in url


# ── disconnect / webhook cleanup ───────────────────────────────────────────────


class TestDisconnect:
    @pytest.mark.asyncio
    async def test_calls_persist_disconnection(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", webhook_ids=[])

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch.object(plugin, "persist_disconnection") as mock_disc,
            patch.object(plugin, "_evict_cloud_mapping"),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient") as MockClient,
        ):
            MockClient.return_value = AsyncMock()
            await plugin.disconnect(1)

        mock_disc.assert_called_once_with(1)

    @pytest.mark.asyncio
    async def test_calls_cloud_webhook_cleanup(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", cloud_id="cld-1", webhook_ids=[101, 102])

        mock_api = AsyncMock()
        mock_api.delete_cloud_webhook = AsyncMock()

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch.object(plugin, "persist_disconnection"),
            patch.object(plugin, "_evict_cloud_mapping"),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            await plugin.disconnect(1)

        assert mock_api.delete_cloud_webhook.call_count == 2

    @pytest.mark.asyncio
    async def test_calls_dc_webhook_cleanup(self, plugin):
        row = _mock_plugin_row(deployment_type="data_center", instance_url="https://jira.co", webhook_ids=["wh-1"])

        mock_api = AsyncMock()
        mock_api.delete_dc_webhook = AsyncMock()

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch.object(plugin, "persist_disconnection"),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            await plugin.disconnect(1)

        mock_api.delete_dc_webhook.assert_called_once_with("wh-1")

    @pytest.mark.asyncio
    async def test_no_row_does_not_raise(self, plugin):
        with (
            patch.object(plugin, "_get_plugin_config", return_value=None),
            patch.object(plugin, "persist_disconnection"),
        ):
            await plugin.disconnect(1)  # Should not raise


# ── refresh_credential ─────────────────────────────────────────────────────────


class TestRefreshCredential:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        new_token_data = {
            "access_token": "new_at",
            "refresh_token": "new_rt",
            "expires_in": 3600,
        }

        mock_row = MagicMock()
        mock_row.access_token = "old_at"
        mock_row.refresh_token = "old_rt"

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_repo = MagicMock()
        mock_repo.get_for_org.return_value = mock_row
        mock_session.flush = MagicMock()

        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._refresh_tokens",
                new=AsyncMock(return_value=new_token_data),
            ),
            patch("database.db.get_db_session", return_value=mock_session),
            patch("database.repositories.plugin_repo.PluginConfigRepository", return_value=mock_repo),
        ):
            result = await plugin.refresh_credential(1, {"refresh_token": "old_rt"})

        assert result["access_token"] == "new_at"
        assert result["refresh_token"] == "new_rt"

    @pytest.mark.asyncio
    async def test_no_refresh_token_returns_none(self, plugin):
        result = await plugin.refresh_credential(1, {})
        assert result is None

    @pytest.mark.asyncio
    async def test_refresh_failure_returns_none(self, plugin):
        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._refresh_tokens",
                new=AsyncMock(side_effect=Exception("network error")),
            ),
            patch.object(plugin, "update_credential_status"),
        ):
            result = await plugin.refresh_credential(1, {"refresh_token": "rt"})

        assert result is None


# ── create_ticket ──────────────────────────────────────────────────────────────


class TestCreateTicket:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", cloud_id="cld-1")
        mock_issue_resp = {"id": "10001", "key": "PROJ-42", "self": "https://..."}

        mock_api = AsyncMock()
        mock_api.create_issue = AsyncMock(return_value=mock_issue_resp)

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch.object(plugin, "ensure_credential_valid", new=AsyncMock()),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            result = await plugin.create_ticket(
                1,
                "PROJ",
                "Fix the security vulnerability",
                description="Full description",
                issue_type="Bug",
            )

        assert result["key"] == "PROJ-42"
        mock_api.create_issue.assert_called_once_with(
            "PROJ",
            "Bug",
            "Fix the security vulnerability",
            description="Full description",
        )

    @pytest.mark.asyncio
    async def test_not_connected_raises(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            with pytest.raises(RuntimeError, match="Jira not connected"):
                await plugin.create_ticket(1, "PROJ", "Test")


# ── search_issues (fetch_tickets) ──────────────────────────────────────────────


class TestFetchTickets:
    @pytest.mark.asyncio
    async def test_search_issues(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", cloud_id="cld-1")
        mock_issues = [
            {"id": "10001", "key": "SEC-1", "fields": {"summary": "SQL Injection in login"}},
            {"id": "10002", "key": "SEC-2", "fields": {"summary": "XSS in profile page"}},
        ]

        mock_api = AsyncMock()
        mock_api.search_issues = AsyncMock(return_value=mock_issues)

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch.object(plugin, "ensure_credential_valid", new=AsyncMock()),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            result = await plugin.search_issues(1, "project = SEC AND status = Open")

        assert len(result) == 2
        assert result[0]["key"] == "SEC-1"
        mock_api.search_issues.assert_called_once_with("project = SEC AND status = Open")

    @pytest.mark.asyncio
    async def test_not_connected_returns_empty(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            result = await plugin.search_issues(1, "project = TEST")
        assert result == []


# ── health_check ───────────────────────────────────────────────────────────────


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_healthy(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", cloud_id="cld-1")

        mock_api = AsyncMock()
        mock_api.get_myself = AsyncMock(return_value={"accountId": "acc1"})

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            result = await plugin.health_check(1)

        assert result["healthy"] is True

    @pytest.mark.asyncio
    async def test_not_connected(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            result = await plugin.health_check(1)
        assert result["healthy"] is False
        assert result["reason"] == "not_connected"

    @pytest.mark.asyncio
    async def test_api_error(self, plugin):
        row = _mock_plugin_row(deployment_type="cloud", cloud_id="cld-1")

        mock_api = AsyncMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_api.get_myself = AsyncMock(
            side_effect=httpx.HTTPStatusError("401", request=MagicMock(), response=mock_resp)
        )

        with (
            patch.object(plugin, "_get_plugin_config", return_value=row),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient", return_value=mock_api),
        ):
            result = await plugin.health_check(1)

        assert result["healthy"] is False
        assert "401" in result["reason"]


# ── webhook signature verification ────────────────────────────────────────────


class TestWebhookSignature:
    def test_no_secret_always_passes(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_WEBHOOK_SECRET = ""
            ok, reason = plugin.verify_webhook_signature(b"body", {})
        assert ok is True
        assert reason == "ok"

    def test_missing_sig_header_fails(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_WEBHOOK_SECRET = "my-secret"
            ok, reason = plugin.verify_webhook_signature(b"body", {})
        assert ok is False
        assert reason == "missing_signature"

    def test_valid_hmac_passes(self, plugin):
        import hashlib
        import hmac as hmac_lib

        secret = "test-webhook-secret"
        body = b'{"webhookEvent":"jira:issue_created"}'
        expected_sig = hmac_lib.new(secret.encode(), body, hashlib.sha256).hexdigest()

        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_WEBHOOK_SECRET = secret
            ok, reason = plugin.verify_webhook_signature(body, {"x-hub-signature": f"sha256={expected_sig}"})
        assert ok is True

    def test_invalid_hmac_fails(self, plugin):
        with patch("plugins.ticket_orchestration.jira.plugin.get_settings") as mock_settings:
            mock_settings.return_value.JIRA_WEBHOOK_SECRET = "my-secret"
            ok, reason = plugin.verify_webhook_signature(b"body", {"x-hub-signature": "sha256=badhash"})
        assert ok is False
        assert reason == "hmac_mismatch"
