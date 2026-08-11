"""Comprehensive tests for the Confluence knowledge-base plugin.

Covers:
- exchange_oauth_code (success + failure)
- connect() with pre-exchanged access_token (Cloud)
- connect() with raw code (backward-compat Cloud)
- connect() Data Center PAT (success + invalid PAT)
- get_oauth_install_url
- refresh_credential
- search_pages / get_page / list_spaces (KB methods)
- handle_webhook
- verify_webhook_signature
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from plugins.knowledge_base.confluence.plugin import (
    ATLASSIAN_AUTH_URL,
    ATLASSIAN_RESOURCES_URL,
    ATLASSIAN_TOKEN_URL,
    CLOUD_SCOPES,
    ConfluencePlugin,
)

# ── helpers ─────────────────────────────────────────────────────────────────


def _make_http_resp(json_data, *, status_code: int = 200) -> MagicMock:
    """Return a MagicMock that looks like an httpx Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.content = b"body"
    if status_code >= 400:
        from httpx import HTTPStatusError, Request, Response

        resp.raise_for_status.side_effect = HTTPStatusError(
            f"HTTP {status_code}",
            request=MagicMock(spec=Request),
            response=MagicMock(spec=Response, status_code=status_code),
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp


def _make_async_client(*responses) -> MagicMock:
    """Build an async context-manager mock whose .post/.get returns responses in order."""
    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    if len(responses) == 1:
        client.post = AsyncMock(return_value=responses[0])
        client.get = AsyncMock(return_value=responses[0])
    else:
        # Alternate post / get calls in insertion order via side_effect
        client.post = AsyncMock(side_effect=list(responses))
        client.get = AsyncMock(side_effect=list(responses))
    return client


_TOKEN_RESP = {
    "access_token": "access-tok-123",
    "refresh_token": "refresh-tok-456",
    "scope": "read:confluence-content.all offline_access",
    "expires_in": 3600,
    "token_type": "Bearer",
}

_RESOURCES_RESP = [
    {
        "id": "cloud-id-abc",
        "name": "Acme Corp",
        "url": "https://acme.atlassian.net",
        "scopes": ["read:confluence-content.all"],
        "avatarUrl": "",
    }
]

_CURRENT_USER_CLOUD = {
    "accountId": "acc-001",
    "displayName": "Bot User",
    "email": "bot@acme.com",
}

_CURRENT_USER_DC = {
    "username": "bot_user",
    "displayName": "Bot DC User",
    "email": "bot@self-hosted.com",
}


@contextmanager
def _mock_persist(result=None):
    """Patch BasePlugin.persist_connection to avoid DB calls."""
    default = {"id": 1, "plugin_id": "confluence", "status": "connected", "integration_identifier": "Acme Corp"}
    with patch.object(ConfluencePlugin, "persist_connection", return_value=result or default) as m:
        yield m


@contextmanager
def _mock_persist_dc(result=None):
    default = {
        "id": 2,
        "plugin_id": "confluence",
        "status": "connected",
        "integration_identifier": "https://confluence.self.com",
    }
    with patch.object(ConfluencePlugin, "persist_connection", return_value=result or default) as m:
        yield m


# ── fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture
def plugin() -> ConfluencePlugin:
    return ConfluencePlugin()


# ── plugin metadata ──────────────────────────────────────────────────────────


class TestMetadata:
    def test_plugin_id(self, plugin):
        assert plugin.plugin_id == "confluence"

    def test_category(self, plugin):
        from plugins.categories import PluginCategory

        assert plugin.category == PluginCategory.KNOWLEDGE_BASE

    def test_capabilities_include_oauth(self, plugin):
        from plugins.categories import PluginCapability

        assert PluginCapability.OAUTH in plugin.capabilities

    def test_credential_type_oauth(self, plugin):
        from plugins.categories import CredentialType

        assert plugin.credential_policy.credential_type == CredentialType.OAUTH

    def test_supports_refresh(self, plugin):
        assert plugin.credential_policy.supports_refresh is True


# ── get_oauth_install_url ─────────────────────────────────────────────────────


class TestGetOauthInstallUrl:
    def test_returns_atlassian_url(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="conf-client-id",
                JIRA_CLIENT_ID="jira-client-id",
            )
            url = plugin.get_oauth_install_url("https://app.example.com/callback", "state-123")
        assert url.startswith(ATLASSIAN_AUTH_URL)
        assert "conf-client-id" in url
        assert "state-123" in url

    def test_falls_back_to_jira_client_id(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="",
                JIRA_CLIENT_ID="jira-client-id",
            )
            url = plugin.get_oauth_install_url("https://app.example.com/callback", "state-xyz")
        assert "jira-client-id" in url

    def test_includes_required_scopes(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                JIRA_CLIENT_ID="jid",
            )
            url = plugin.get_oauth_install_url("https://cb.example.com", "s")
        assert "offline_access" in url
        assert "read%3Aconfluence-content.all" in url or "read:confluence-content.all" in url

    def test_prompt_consent(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(CONFLUENCE_CLIENT_ID="c", JIRA_CLIENT_ID="j")
            url = plugin.get_oauth_install_url("https://cb.example.com", "s")
        assert "consent" in url


# ── exchange_oauth_code ───────────────────────────────────────────────────────


class TestExchangeOauthCode:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        token_resp = _make_http_resp(_TOKEN_RESP)
        resources_resp = _make_http_resp(_RESOURCES_RESP)

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
            )
            # _exchange_code uses one AsyncClient; _get_accessible_resources uses another
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(token_resp),
                    _make_async_client(resources_resp),
                ]
                result = await plugin.exchange_oauth_code("auth-code-xyz", "https://cb.example.com")

        assert result["access_token"] == "access-tok-123"
        assert result["refresh_token"] == "refresh-tok-456"
        assert result["cloud_id"] == "cloud-id-abc"
        assert result["site_name"] == "Acme Corp"
        assert result["site_url"] == "https://acme.atlassian.net"
        assert result["deployment_type"] == "cloud"

    @pytest.mark.asyncio
    async def test_no_resources_raises(self, plugin):
        token_resp = _make_http_resp(_TOKEN_RESP)
        empty_resources = _make_http_resp([])

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(token_resp),
                    _make_async_client(empty_resources),
                ]
                with pytest.raises(ValueError, match="No accessible Atlassian Cloud sites"):
                    await plugin.exchange_oauth_code("code", "https://cb.example.com")

    @pytest.mark.asyncio
    async def test_token_endpoint_failure(self, plugin):
        from httpx import HTTPStatusError, Request, Response

        bad_resp = _make_http_resp({"error": "invalid_code"}, status_code=400)

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value = _make_async_client(bad_resp)
                with pytest.raises(HTTPStatusError):
                    await plugin.exchange_oauth_code("bad-code", "https://cb.example.com")


# ── connect() — Cloud with pre-exchanged access_token ────────────────────────


class TestConnectCloudWithAccessToken:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        user_resp = _make_http_resp(_CURRENT_USER_CLOUD)
        webhook_resp = _make_http_resp({"id": "wh-001"})

        config = {
            "deployment_type": "cloud",
            "access_token": "access-tok-123",
            "refresh_token": "refresh-tok-456",
            "cloud_id": "cloud-id-abc",
            "site_name": "Acme Corp",
            "site_url": "https://acme.atlassian.net",
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                BACKEND_URL="https://api.example.com",
                CONFLUENCE_WEBHOOK_SECRET="webhook-secret",
                CONFLUENCE_OAUTH_CALLBACK_URL="https://api.example.com/v1/auth/oauth/confluence/callback",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(user_resp),  # get_current_user
                    _make_async_client(webhook_resp),  # register_webhook
                ]
                with _mock_persist() as persist_mock:
                    result = await plugin.connect(1, config)

        assert result["status"] == "connected"
        assert result["deployment_type"] == "cloud"
        assert result["site"] == "Acme Corp"
        persist_mock.assert_called_once()
        call_kwargs = persist_mock.call_args.kwargs
        assert call_kwargs["access_token"] == "access-tok-123"
        assert call_kwargs["refresh_token"] == "refresh-tok-456"
        assert call_kwargs["integration_identifier"] == "Acme Corp"

    @pytest.mark.asyncio
    async def test_resolves_cloud_id_when_missing(self, plugin):
        """When cloud_id is not in config, it should be resolved via accessible-resources."""
        user_resp = _make_http_resp(_CURRENT_USER_CLOUD)
        resources_resp = _make_http_resp(_RESOURCES_RESP)
        webhook_resp = _make_http_resp({"id": "wh-002"})

        config = {
            "deployment_type": "cloud",
            "access_token": "access-tok-123",
            "refresh_token": "refresh-tok-456",
            # cloud_id intentionally omitted
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                BACKEND_URL="https://api.example.com",
                CONFLUENCE_WEBHOOK_SECRET="",
                CONFLUENCE_OAUTH_CALLBACK_URL="https://api.example.com/v1/auth/oauth/confluence/callback",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(resources_resp),  # _get_accessible_resources
                    _make_async_client(user_resp),  # get_current_user
                    _make_async_client(webhook_resp),  # register_webhook
                ]
                with _mock_persist() as persist_mock:
                    result = await plugin.connect(1, config)

        assert result["status"] == "connected"
        call_kwargs = persist_mock.call_args.kwargs
        assert call_kwargs["provider_data"]["cloud_id"] == "cloud-id-abc"

    @pytest.mark.asyncio
    async def test_webhook_failure_does_not_block_connect(self, plugin):
        """Webhook registration failure should be swallowed — connect still succeeds."""
        user_resp = _make_http_resp(_CURRENT_USER_CLOUD)
        webhook_resp = _make_http_resp({"error": "forbidden"}, status_code=403)

        config = {
            "deployment_type": "cloud",
            "access_token": "access-tok",
            "refresh_token": "",
            "cloud_id": "cloud-id-abc",
            "site_name": "Acme",
            "site_url": "https://acme.atlassian.net",
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                BACKEND_URL="https://api.example.com",
                CONFLUENCE_WEBHOOK_SECRET="s",
                CONFLUENCE_OAUTH_CALLBACK_URL="",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(user_resp),
                    _make_async_client(webhook_resp),
                ]
                with _mock_persist():
                    result = await plugin.connect(1, config)

        assert result["status"] == "connected"


# ── connect() — Cloud with raw code (backward compat) ────────────────────────


class TestConnectCloudWithCode:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        token_resp = _make_http_resp(_TOKEN_RESP)
        resources_resp = _make_http_resp(_RESOURCES_RESP)
        user_resp = _make_http_resp(_CURRENT_USER_CLOUD)
        webhook_resp = _make_http_resp({"id": "wh-003"})

        config = {
            "deployment_type": "cloud",
            "code": "raw-auth-code",
            "redirect_uri": "https://api.example.com/v1/auth/oauth/confluence/callback",
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
                BACKEND_URL="https://api.example.com",
                CONFLUENCE_WEBHOOK_SECRET="",
                CONFLUENCE_OAUTH_CALLBACK_URL="https://api.example.com/v1/auth/oauth/confluence/callback",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(token_resp),  # _exchange_code
                    _make_async_client(resources_resp),  # _get_accessible_resources
                    _make_async_client(user_resp),  # get_current_user
                    _make_async_client(webhook_resp),  # register_webhook
                ]
                with _mock_persist() as persist_mock:
                    result = await plugin.connect(1, config)

        assert result["status"] == "connected"
        assert result["deployment_type"] == "cloud"
        call_kwargs = persist_mock.call_args.kwargs
        assert call_kwargs["access_token"] == "access-tok-123"

    @pytest.mark.asyncio
    async def test_empty_code_raises(self, plugin):
        config = {
            "deployment_type": "cloud",
            # no code, no access_token, no linked_jira_access_token
        }
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_OAUTH_CALLBACK_URL="https://api.example.com/callback",
            )
            with pytest.raises(ValueError, match="requires 'access_token'"):
                await plugin.connect(1, config)


# ── connect() — Data Center PAT ──────────────────────────────────────────────


class TestConnectDataCenterPat:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        user_resp = _make_http_resp(_CURRENT_USER_DC)
        webhook_resp = _make_http_resp({"id": "wh-dc-001"})

        config = {
            "deployment_type": "data_center",
            "instance_url": "https://confluence.self.com",
            "pat": "my-secret-pat",
            "default_space_key": "SEC",
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(BACKEND_URL="https://api.example.com")
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.side_effect = [
                    _make_async_client(user_resp),
                    _make_async_client(webhook_resp),
                ]
                with _mock_persist_dc() as persist_mock:
                    result = await plugin.connect(1, config)

        assert result["status"] == "connected"
        assert result["deployment_type"] == "data_center"
        call_kwargs = persist_mock.call_args.kwargs
        assert call_kwargs["access_token"] == "my-secret-pat"
        assert call_kwargs["integration_identifier"] == "https://confluence.self.com"
        assert call_kwargs["provider_data"]["deployment_type"] == "data_center"

    @pytest.mark.asyncio
    async def test_missing_instance_url_raises(self, plugin):
        config = {"deployment_type": "data_center", "pat": "token", "instance_url": ""}
        with pytest.raises(ValueError, match="instance_url and pat are required"):
            await plugin.connect(1, config)

    @pytest.mark.asyncio
    async def test_missing_pat_raises(self, plugin):
        config = {"deployment_type": "data_center", "instance_url": "https://confluence.self.com", "pat": ""}
        with pytest.raises(ValueError, match="instance_url and pat are required"):
            await plugin.connect(1, config)

    @pytest.mark.asyncio
    async def test_invalid_pat_http_error(self, plugin):
        from httpx import HTTPStatusError

        bad_resp = _make_http_resp({"error": "unauthorized"}, status_code=401)

        config = {
            "deployment_type": "data_center",
            "instance_url": "https://confluence.self.com",
            "pat": "bad-pat",
        }

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(BACKEND_URL="https://api.example.com")
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value = _make_async_client(bad_resp)
                with pytest.raises(HTTPStatusError):
                    await plugin.connect(1, config)


# ── refresh_credential ────────────────────────────────────────────────────────


class TestRefreshCredential:
    @pytest.mark.asyncio
    async def test_success(self, plugin):
        new_tokens = {
            "access_token": "new-access-999",
            "refresh_token": "new-refresh-999",
            "expires_in": 3600,
        }
        refresh_resp = _make_http_resp(new_tokens)

        mock_row = MagicMock()
        mock_repo = MagicMock()
        mock_repo.get_for_org.return_value = mock_row
        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value = _make_async_client(refresh_resp)
                # refresh_credential imports these lazily inside the function body
                with patch("database.db.get_db_session", return_value=mock_session):
                    with patch(
                        "database.repositories.plugin_repo.PluginConfigRepository",
                        return_value=mock_repo,
                    ):
                        result = await plugin.refresh_credential(1, {"refresh_token": "old-refresh"})

        assert result is not None
        assert result["access_token"] == "new-access-999"
        assert result["refresh_token"] == "new-refresh-999"

    @pytest.mark.asyncio
    async def test_no_refresh_token_returns_none(self, plugin):
        result = await plugin.refresh_credential(1, {})
        assert result is None

    @pytest.mark.asyncio
    async def test_http_failure_returns_none(self, plugin):
        from httpx import HTTPStatusError

        bad_resp = _make_http_resp({"error": "invalid_grant"}, status_code=400)

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(
                CONFLUENCE_CLIENT_ID="cid",
                CONFLUENCE_CLIENT_SECRET="csec",
                JIRA_CLIENT_ID="",
                JIRA_CLIENT_SECRET="",
            )
            with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                mock_cls.return_value = _make_async_client(bad_resp)
                with patch.object(plugin, "update_credential_status"):
                    result = await plugin.refresh_credential(1, {"refresh_token": "stale"})

        assert result is None


# ── search_pages ──────────────────────────────────────────────────────────────


class TestSearchPages:
    @pytest.mark.asyncio
    async def test_returns_results(self, plugin):
        search_data = {
            "results": [
                {
                    "id": "p1",
                    "title": "Security Runbook",
                    "_links": {"webui": "/wiki/spaces/SEC/pages/p1"},
                    "space": {"key": "SEC"},
                },
                {
                    "id": "p2",
                    "title": "IR Policy",
                    "_links": {"webui": "/wiki/spaces/SEC/pages/p2"},
                    "space": {"key": "SEC"},
                },
            ]
        }
        search_resp = _make_http_resp(search_data)

        mock_row = MagicMock()
        mock_row.access_token = "access-tok"
        mock_row.provider_data = {"deployment_type": "cloud", "cloud_id": "cloud-id-abc"}

        with patch.object(plugin, "_get_plugin_config", return_value=mock_row):
            with patch.object(plugin, "ensure_credential_valid", new_callable=AsyncMock):
                with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                    mock_cls.return_value = _make_async_client(search_resp)
                    results = await plugin.search_pages(1, "security runbook", space_key="SEC")

        assert len(results) == 2
        assert results[0]["id"] == "p1"
        assert results[0]["title"] == "Security Runbook"
        assert results[0]["space"] == "SEC"

    @pytest.mark.asyncio
    async def test_not_connected_returns_empty(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            results = await plugin.search_pages(1, "query")
        assert results == []


# ── get_page ─────────────────────────────────────────────────────────────────


class TestGetPage:
    @pytest.mark.asyncio
    async def test_returns_page(self, plugin):
        page_data = {"id": "p-42", "title": "My Page", "body": {"storage": {"value": "<p>Hello</p>"}}}
        page_resp = _make_http_resp(page_data)

        mock_row = MagicMock()
        mock_row.access_token = "access-tok"
        mock_row.provider_data = {"deployment_type": "cloud", "cloud_id": "cloud-id-abc"}

        with patch.object(plugin, "_get_plugin_config", return_value=mock_row):
            with patch.object(plugin, "ensure_credential_valid", new_callable=AsyncMock):
                with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                    mock_cls.return_value = _make_async_client(page_resp)
                    result = await plugin.get_page(1, "p-42")

        assert result["id"] == "p-42"
        assert result["title"] == "My Page"

    @pytest.mark.asyncio
    async def test_not_connected_raises(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            with pytest.raises(RuntimeError, match="not connected"):
                await plugin.get_page(1, "p-99")


# ── list_spaces ───────────────────────────────────────────────────────────────


class TestListSpaces:
    @pytest.mark.asyncio
    async def test_returns_spaces(self, plugin):
        spaces_data = {
            "results": [
                {"id": "sp1", "key": "SEC", "name": "Security", "type": "global"},
                {"id": "sp2", "key": "ENG", "name": "Engineering", "type": "global"},
            ],
            "_links": {},
        }
        spaces_resp = _make_http_resp(spaces_data)

        mock_row = MagicMock()
        mock_row.access_token = "access-tok"
        mock_row.provider_data = {"deployment_type": "cloud", "cloud_id": "cloud-id-abc"}

        with patch.object(plugin, "_get_plugin_config", return_value=mock_row):
            with patch.object(plugin, "ensure_credential_valid", new_callable=AsyncMock):
                with patch("plugins.knowledge_base.confluence.plugin.httpx.AsyncClient") as mock_cls:
                    mock_cls.return_value = _make_async_client(spaces_resp)
                    results = await plugin.list_spaces(1)

        assert len(results) == 2
        assert results[0]["key"] == "SEC"
        assert results[1]["key"] == "ENG"

    @pytest.mark.asyncio
    async def test_not_connected_returns_empty(self, plugin):
        with patch.object(plugin, "_get_plugin_config", return_value=None):
            results = await plugin.list_spaces(1)
        assert results == []


# ── handle_webhook ────────────────────────────────────────────────────────────


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_page_created_event(self, plugin):
        payload = {
            "event": "page_created",
            "page": {"id": "12345", "title": "New Runbook"},
            "space": {"key": "SEC"},
            "actor": {"displayName": "Alice"},
        }
        result = await plugin.handle_webhook(1, payload, {})
        assert result["category"] == "page"
        assert result["event_type"] == "created"
        assert result["source"] == "confluence"
        assert result["external_id"] == "12345"
        assert result["metadata"]["page_title"] == "New Runbook"

    @pytest.mark.asyncio
    async def test_blog_updated_maps_to_page_category(self, plugin):
        payload = {"event": "blog_updated", "page": {"id": "blog-1", "title": "Blog Post"}, "space": {}}
        result = await plugin.handle_webhook(1, payload, {})
        assert result["category"] == "page"
        assert result["event_type"] == "updated"

    @pytest.mark.asyncio
    async def test_unknown_event(self, plugin):
        payload = {"event": "some_unknown_event", "page": {}, "space": {}}
        result = await plugin.handle_webhook(None, payload, {})
        assert result["category"] == "unknown"
        assert result["event_type"] == "some_unknown_event"

    @pytest.mark.asyncio
    async def test_space_removed(self, plugin):
        payload = {"event": "space_removed", "page": {}, "space": {"key": "OLD"}}
        result = await plugin.handle_webhook(1, payload, {})
        assert result["category"] == "project_mgmt"
        assert result["event_type"] == "deleted"
        assert result["external_id"] == "OLD"


# ── verify_webhook_signature ──────────────────────────────────────────────────


class TestVerifyWebhookSignature:
    def test_no_secret_always_passes(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(CONFLUENCE_WEBHOOK_SECRET="")
            ok, reason = plugin.verify_webhook_signature(b"body", {})
        assert ok is True
        assert reason == "ok"

    def test_missing_signature_header_fails(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(CONFLUENCE_WEBHOOK_SECRET="secret123")
            ok, reason = plugin.verify_webhook_signature(b"body", {})
        assert ok is False
        assert reason == "missing_signature"

    def test_valid_hmac_passes(self, plugin):
        import hashlib
        import hmac as _hmac

        body = b'{"event":"page_created"}'
        secret = "my-webhook-secret"
        sig = "sha256=" + _hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(CONFLUENCE_WEBHOOK_SECRET=secret)
            ok, reason = plugin.verify_webhook_signature(body, {"x-hub-signature": sig})
        assert ok is True
        assert reason == "ok"

    def test_invalid_hmac_fails(self, plugin):
        with patch("plugins.knowledge_base.confluence.plugin.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(CONFLUENCE_WEBHOOK_SECRET="real-secret")
            ok, reason = plugin.verify_webhook_signature(
                b"body",
                {"x-hub-signature": "sha256=deadbeef"},
            )
        assert ok is False
        assert reason == "hmac_mismatch"
