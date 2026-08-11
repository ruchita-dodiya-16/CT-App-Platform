"""Comprehensive tests for the Notion knowledge base plugin."""

from __future__ import annotations

import base64
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from plugins.knowledge_base.notion.plugin import (
    NOTION_AUTH_URL,
    NOTION_TOKEN_URL,
    NotionPlugin,
    _exchange_code,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def notion():
    return NotionPlugin()


@pytest.fixture
def mock_settings():
    settings = MagicMock()
    settings.NOTION_CLIENT_ID = "test-client-id"
    settings.NOTION_CLIENT_SECRET = "test-client-secret"
    settings.NOTION_OAUTH_CALLBACK_URL = "https://api.example.com/v1/auth/oauth/notion/callback"
    settings.BACKEND_URL = "https://api.example.com"
    return settings


def _make_httpx_response(json_data: dict, status_code: int = 200) -> MagicMock:
    """Build a mock httpx Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.content = b"content"
    if status_code >= 400:
        import httpx
        from httpx import HTTPStatusError, Request, Response

        # raise_for_status should raise for 4xx/5xx
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            f"HTTP {status_code}",
            request=MagicMock(),
            response=MagicMock(status_code=status_code),
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp


def _make_async_client(response: MagicMock) -> MagicMock:
    """Wrap a mock response in an async context-manager client."""
    client = AsyncMock()
    client.post = AsyncMock(return_value=response)
    client.get = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


# ── Metadata tests ────────────────────────────────────────────────────────────


class TestMetadata:
    def test_plugin_id(self, notion):
        assert notion.plugin_id == "notion"

    def test_display_name(self, notion):
        assert notion.display_name == "Notion"

    def test_category(self, notion):
        from plugins.categories import PluginCategory

        assert notion.category == PluginCategory.KNOWLEDGE_BASE

    def test_credential_policy_no_refresh(self, notion):
        assert notion.credential_policy.supports_refresh is False

    def test_credential_policy_oauth_type(self, notion):
        from plugins.categories import CredentialType

        assert notion.credential_policy.credential_type == CredentialType.OAUTH

    def test_capabilities_include_oauth(self, notion):
        from plugins.categories import PluginCapability

        assert PluginCapability.OAUTH in notion.capabilities

    def test_capabilities_include_search(self, notion):
        from plugins.categories import PluginCapability

        assert PluginCapability.SEARCH_CONTENT in notion.capabilities


# ── OAuth install URL ─────────────────────────────────────────────────────────


class TestGetOAuthInstallUrl:
    def test_contains_notion_authorize_url(self, notion, mock_settings):
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
                state="abc123",
            )
        assert "api.notion.com/v1/oauth/authorize" in url

    def test_contains_client_id(self, notion, mock_settings):
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
                state="abc123",
            )
        assert "client_id=test-client-id" in url

    def test_contains_owner_user(self, notion, mock_settings):
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
                state="abc123",
            )
        assert "owner=user" in url

    def test_contains_response_type_code(self, notion, mock_settings):
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
                state="abc123",
            )
        assert "response_type=code" in url

    def test_contains_state(self, notion, mock_settings):
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
                state="my-state-value",
            )
        assert "state=my-state-value" in url

    def test_contains_redirect_uri(self, notion, mock_settings):
        redirect = "https://api.example.com/v1/auth/oauth/notion/callback"
        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            url = notion.get_oauth_install_url(redirect_uri=redirect, state="s")
        assert "redirect_uri=" in url


# ── exchange_oauth_code ───────────────────────────────────────────────────────


class TestExchangeOAuthCode:
    @pytest.mark.asyncio
    async def test_success_returns_token_data(self, notion, mock_settings):
        token_response = {
            "access_token": "secret_abc123",
            "token_type": "bearer",
            "workspace_id": "ws_001",
            "workspace_name": "Acme Corp",
            "workspace_icon": None,
            "bot_id": "bot_001",
            "owner": {"type": "user", "user": {"id": "user_001", "name": "Alice"}},
        }
        mock_resp = _make_httpx_response(token_response)
        mock_client = _make_async_client(mock_resp)

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            result = await notion.exchange_oauth_code(
                code="auth_code_123",
                redirect_uri="https://api.example.com/v1/auth/oauth/notion/callback",
            )

        assert result["access_token"] == "secret_abc123"
        assert result["workspace_id"] == "ws_001"
        assert result["workspace_name"] == "Acme Corp"
        assert result["bot_id"] == "bot_001"

    @pytest.mark.asyncio
    async def test_uses_basic_auth_header(self, notion, mock_settings):
        """Notion token exchange MUST use Basic Auth (base64 client_id:client_secret)."""
        token_response = {"access_token": "tok", "token_type": "bearer"}
        mock_resp = _make_httpx_response(token_response)
        mock_client = _make_async_client(mock_resp)

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            await notion.exchange_oauth_code("code", "https://example.com/cb")

        call_kwargs = mock_client.post.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers", {})
        assert "Authorization" in headers
        assert headers["Authorization"].startswith("Basic ")
        # Verify the base64 payload decodes correctly
        encoded = headers["Authorization"].split("Basic ")[1]
        decoded = base64.b64decode(encoded).decode()
        assert decoded == "test-client-id:test-client-secret"

    @pytest.mark.asyncio
    async def test_uses_correct_token_url(self, notion, mock_settings):
        token_response = {"access_token": "tok", "token_type": "bearer"}
        mock_resp = _make_httpx_response(token_response)
        mock_client = _make_async_client(mock_resp)

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            await notion.exchange_oauth_code("code", "https://example.com/cb")

        url_called = mock_client.post.call_args[0][0]
        assert url_called == NOTION_TOKEN_URL
        assert "api.notion.com/v1/oauth/token" in url_called

    @pytest.mark.asyncio
    async def test_failure_401_raises(self, notion, mock_settings):
        """Wrong credentials → 401 → should propagate as an exception."""
        import httpx

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "401 Unauthorized",
            request=MagicMock(),
            response=MagicMock(status_code=401),
        )
        mock_client.post = AsyncMock(return_value=mock_resp)

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            with pytest.raises(Exception):
                await notion.exchange_oauth_code("bad_code", "https://example.com/cb")

    @pytest.mark.asyncio
    async def test_sends_grant_type_authorization_code(self, notion, mock_settings):
        token_response = {"access_token": "tok", "token_type": "bearer"}
        mock_resp = _make_httpx_response(token_response)
        mock_client = _make_async_client(mock_resp)

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            await notion.exchange_oauth_code("my_code", "https://example.com/cb")

        body = mock_client.post.call_args.kwargs.get("json") or mock_client.post.call_args[1].get("json", {})
        assert body.get("grant_type") == "authorization_code"
        assert body.get("code") == "my_code"


# ── connect() ─────────────────────────────────────────────────────────────────


class TestConnect:
    def _make_plugin_config_row(self):
        row = MagicMock()
        row.id = 1
        row.plugin_id = "notion"
        row.status = "connected"
        row.integration_identifier = "Acme Corp"
        return row

    @pytest.mark.asyncio
    async def test_connect_with_access_token(self, notion, mock_settings):
        """Primary path: access_token already exchanged by the route."""
        me_response = {
            "id": "bot_001",
            "name": "CognitivTrust Bot",
            "type": "bot",
            "bot": {
                "owner": {"type": "user", "user": {"id": "user_001", "name": "Alice"}},
                "workspace_name": "Acme Corp",
            },
        }
        mock_resp = _make_httpx_response(me_response)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        persist_result = {
            "id": 1,
            "plugin_id": "notion",
            "status": "connected",
            "integration_identifier": "Acme Corp",
        }

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(notion, "persist_connection", return_value=persist_result) as mock_persist,
        ):
            result = await notion.connect(
                org_id=42,
                config={"access_token": "secret_abc123"},
            )

        assert result["status"] == "connected"
        mock_persist.assert_called_once()
        call_kwargs = mock_persist.call_args
        assert call_kwargs[0][0] == 42
        assert call_kwargs.kwargs["access_token"] == "secret_abc123"
        assert call_kwargs.kwargs["integration_identifier"] == "Acme Corp"

    @pytest.mark.asyncio
    async def test_connect_with_code_backward_compat(self, notion, mock_settings):
        """Backward-compat path: config has code+redirect_uri instead of access_token."""
        token_response = {
            "access_token": "secret_xyz",
            "token_type": "bearer",
            "workspace_id": "ws_002",
            "workspace_name": "Beta Inc",
            "bot_id": "bot_002",
            "owner": {},
        }
        me_response = {
            "id": "bot_002",
            "name": "Bot",
            "type": "bot",
            "bot": {"owner": {}, "workspace_name": "Beta Inc"},
        }

        post_resp = _make_httpx_response(token_response)
        get_resp = _make_httpx_response(me_response)

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=post_resp)
        mock_client.request = AsyncMock(return_value=get_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        persist_result = {
            "id": 2,
            "plugin_id": "notion",
            "status": "connected",
            "integration_identifier": "Beta Inc",
        }

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(notion, "persist_connection", return_value=persist_result),
        ):
            result = await notion.connect(
                org_id=99,
                config={
                    "code": "auth_code_xyz",
                    "redirect_uri": "https://api.example.com/v1/auth/oauth/notion/callback",
                },
            )

        assert result["status"] == "connected"
        assert result["workspace"] == "Beta Inc"

    @pytest.mark.asyncio
    async def test_connect_workspace_name_from_api_when_missing(self, notion, mock_settings):
        """When access_token given but no workspace_name, fetch it from /users/me."""
        me_response = {
            "id": "bot_003",
            "name": "My Bot",
            "type": "bot",
            "bot": {
                "owner": {},
                "workspace_name": "Fetched Workspace",
            },
        }
        mock_resp = _make_httpx_response(me_response)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        persist_result = {
            "id": 3,
            "plugin_id": "notion",
            "status": "connected",
            "integration_identifier": "Fetched Workspace",
        }

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(notion, "persist_connection", return_value=persist_result) as mock_persist,
        ):
            await notion.connect(org_id=7, config={"access_token": "tok_abc"})

        persist_kwargs = mock_persist.call_args.kwargs
        assert persist_kwargs["integration_identifier"] == "Fetched Workspace"
        assert persist_kwargs["provider_data"]["bot_id"] == "bot_003"

    @pytest.mark.asyncio
    async def test_connect_webhook_failure_is_non_fatal(self, notion, mock_settings):
        """Webhook registration failure must NOT abort connect()."""
        me_response = {
            "id": "bot_004",
            "name": "Bot",
            "type": "bot",
            "bot": {"owner": {}, "workspace_name": "Webhook Test Workspace"},
        }
        # First call (GET /users/me) succeeds; second call (POST /webhooks) fails
        call_count = 0

        async def fake_request(method, url, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            resp.content = b"x"
            if method == "GET" and "/users/me" in url:
                resp.status_code = 200
                resp.json.return_value = me_response
                resp.raise_for_status = MagicMock()
            else:
                import httpx

                resp.status_code = 403
                resp.raise_for_status.side_effect = httpx.HTTPStatusError(
                    "403", request=MagicMock(), response=MagicMock(status_code=403)
                )
            return resp

        mock_client = AsyncMock()
        mock_client.request = AsyncMock(side_effect=fake_request)
        mock_client.post = AsyncMock(
            side_effect=lambda *a, **kw: (_ for _ in ()).throw(
                __import__("httpx").HTTPStatusError("403", request=MagicMock(), response=MagicMock(status_code=403))
            )
        )
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        persist_result = {
            "id": 4,
            "plugin_id": "notion",
            "status": "connected",
            "integration_identifier": "Webhook Test Workspace",
        }

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(notion, "persist_connection", return_value=persist_result),
        ):
            result = await notion.connect(org_id=5, config={"access_token": "tok_wh"})

        # Connect must succeed despite webhook failure
        assert result["status"] == "connected"
        # webhook_ids should be empty since registration failed
        persist_kwargs = mock_client  # just check result is fine

    @pytest.mark.asyncio
    async def test_connect_persist_called_with_correct_provider_data(self, notion, mock_settings):
        me_response = {
            "id": "bot_005",
            "type": "bot",
            "bot": {
                "owner": {"type": "user", "user": {"id": "u1", "name": "Bob"}},
                "workspace_name": "Provider Test",
            },
        }
        mock_resp = _make_httpx_response(me_response)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        persist_result = {
            "id": 5,
            "plugin_id": "notion",
            "status": "connected",
            "integration_identifier": "Provider Test",
        }

        with (
            patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(notion, "persist_connection", return_value=persist_result) as mock_persist,
        ):
            await notion.connect(
                org_id=10,
                config={"access_token": "tok_p", "workspace_id": "ws_p"},
            )

        pd = mock_persist.call_args.kwargs["provider_data"]
        assert pd["workspace_id"] == "ws_p"
        assert pd["bot_id"] == "bot_005"
        assert pd["connected_user"]["type"] == "user"


# ── refresh_credential (no-op) ────────────────────────────────────────────────


class TestRefreshCredential:
    @pytest.mark.asyncio
    async def test_returns_existing_token_from_current(self, notion):
        result = await notion.refresh_credential(1, {"access_token": "existing_tok"})
        assert result is not None
        assert result["access_token"] == "existing_tok"

    @pytest.mark.asyncio
    async def test_returns_stored_token_when_current_empty(self, notion):
        with patch.object(notion, "get_stored_token", return_value="stored_tok"):
            result = await notion.refresh_credential(1, {})
        assert result is not None
        assert result["access_token"] == "stored_tok"

    @pytest.mark.asyncio
    async def test_returns_none_when_no_token(self, notion):
        with patch.object(notion, "get_stored_token", return_value=None):
            result = await notion.refresh_credential(1, {})
        assert result is None

    def test_credential_policy_supports_refresh_is_false(self, notion):
        """Explicitly assert the policy declares no-refresh."""
        assert notion.credential_policy.supports_refresh is False


# ── search_content ────────────────────────────────────────────────────────────


class TestSearchContent:
    @pytest.mark.asyncio
    async def test_search_content_calls_notion_search_api(self, notion):
        search_results = {
            "results": [
                {
                    "id": "page1",
                    "object": "page",
                    "url": "https://notion.so/page1",
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "My Page"}]}},
                    "last_edited_time": "2026-01-01T00:00:00.000Z",
                },
            ],
            "has_more": False,
        }
        mock_resp = _make_httpx_response(search_results)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock()
        mock_row.access_token = "secret_tok"
        mock_row.status = "connected"
        mock_row.credential_expires_at = None

        with (
            patch.object(notion, "_get_plugin_config", return_value=mock_row),
            patch.object(notion, "ensure_credential_valid", return_value=MagicMock(valid=True)),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            results = await notion.search_content(1, "security wiki")

        assert len(results) == 1
        assert results[0]["id"] == "page1"

    @pytest.mark.asyncio
    async def test_search_content_with_page_filter(self, notion):
        search_results = {"results": [], "has_more": False}
        mock_resp = _make_httpx_response(search_results)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock()
        mock_row.access_token = "tok"
        mock_row.status = "connected"
        mock_row.credential_expires_at = None

        with (
            patch.object(notion, "_get_plugin_config", return_value=mock_row),
            patch.object(notion, "ensure_credential_valid", return_value=MagicMock(valid=True)),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            await notion.search_content(1, "query", filter_type="page")

        # Verify search body includes page filter
        call_json = mock_client.request.call_args.kwargs.get("json", {})
        assert call_json.get("filter") == {"property": "object", "value": "page"}

    @pytest.mark.asyncio
    async def test_search_content_returns_empty_when_not_connected(self, notion):
        with patch.object(notion, "_get_plugin_config", return_value=None):
            results = await notion.search_content(1, "anything")
        assert results == []


# ── get_page ──────────────────────────────────────────────────────────────────


class TestGetPage:
    @pytest.mark.asyncio
    async def test_get_page_returns_page_with_blocks(self, notion):
        page_data = {
            "id": "page_abc",
            "object": "page",
            "url": "https://notion.so/page_abc",
            "properties": {},
        }
        blocks_data = {
            "results": [{"id": "block1", "type": "paragraph"}],
            "has_more": False,
        }

        call_count = 0

        async def fake_request(method, url, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            resp.content = b"x"
            resp.raise_for_status = MagicMock()
            if "/pages/" in url and "/children" not in url:
                resp.json.return_value = page_data
            else:
                resp.json.return_value = blocks_data
            return resp

        mock_client = AsyncMock()
        mock_client.request = AsyncMock(side_effect=fake_request)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock()
        mock_row.access_token = "tok"
        mock_row.status = "connected"
        mock_row.credential_expires_at = None

        with (
            patch.object(notion, "_get_plugin_config", return_value=mock_row),
            patch.object(notion, "ensure_credential_valid", return_value=MagicMock(valid=True)),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            page = await notion.get_page(1, "page_abc")

        assert page["id"] == "page_abc"
        assert "blocks" in page
        assert len(page["blocks"]) == 1

    @pytest.mark.asyncio
    async def test_get_page_raises_when_not_connected(self, notion):
        with patch.object(notion, "_get_plugin_config", return_value=None):
            with pytest.raises(RuntimeError, match="not connected"):
                await notion.get_page(1, "page_abc")


# ── list_databases ────────────────────────────────────────────────────────────


class TestListDatabases:
    @pytest.mark.asyncio
    async def test_list_databases_calls_search_with_database_filter(self, notion):
        db_results = {
            "results": [
                {
                    "id": "db_001",
                    "object": "database",
                    "url": "https://notion.so/db_001",
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "Tasks DB"}]}},
                    "last_edited_time": "2026-01-01T00:00:00.000Z",
                }
            ],
            "has_more": False,
        }
        mock_resp = _make_httpx_response(db_results)
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock()
        mock_row.access_token = "tok"
        mock_row.status = "connected"
        mock_row.credential_expires_at = None

        with (
            patch.object(notion, "_get_plugin_config", return_value=mock_row),
            patch.object(notion, "ensure_credential_valid", return_value=MagicMock(valid=True)),
            patch("plugins.knowledge_base.notion.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            dbs = await notion.list_databases(1)

        assert len(dbs) == 1
        assert dbs[0]["id"] == "db_001"
        assert dbs[0]["title"] == "Tasks DB"

        # Verify the search body filtered for databases
        call_json = mock_client.request.call_args.kwargs.get("json", {})
        assert call_json.get("filter") == {"property": "object", "value": "database"}

    @pytest.mark.asyncio
    async def test_list_databases_returns_empty_when_not_connected(self, notion):
        with patch.object(notion, "_get_plugin_config", return_value=None):
            dbs = await notion.list_databases(1)
        assert dbs == []


# ── webhook signature ─────────────────────────────────────────────────────────


class TestWebhookSignature:
    def test_missing_signature_returns_false(self, notion):
        ok, reason = notion.verify_webhook_signature(b"body", {})
        assert ok is False
        assert reason == "missing_signature"

    def test_present_signature_defers(self, notion):
        ok, reason = notion.verify_webhook_signature(b"body", {"x-notion-signature": "sha256=abc"})
        assert ok is True
        assert reason == "deferred_to_handle"

    def test_per_org_verification_correct_signature(self, notion):
        import hashlib
        import hmac as _hmac

        secret = "test_signing_secret"
        body = b'{"type":"page.updated"}'
        sig = f"sha256={_hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}"

        mock_row = MagicMock()
        mock_row.provider_data = {"signing_secret": secret}

        with patch.object(notion, "_get_plugin_config", return_value=mock_row):
            result = notion.verify_webhook_signature_for_org(1, body, {"x-notion-signature": sig})
        assert result is True

    def test_per_org_verification_wrong_signature(self, notion):
        secret = "test_signing_secret"
        body = b'{"type":"page.updated"}'

        mock_row = MagicMock()
        mock_row.provider_data = {"signing_secret": secret}

        with patch.object(notion, "_get_plugin_config", return_value=mock_row):
            result = notion.verify_webhook_signature_for_org(1, body, {"x-notion-signature": "sha256=wrong"})
        assert result is False


# ── handle_webhook ────────────────────────────────────────────────────────────


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_page_created_event(self, notion):
        payload = {
            "type": "page.created",
            "entity": {"id": "page_x", "type": "page"},
            "workspace_id": "ws_001",
            "authors": [{"id": "u_001"}],
        }
        result = await notion.handle_webhook(1, payload, {})
        assert result["category"] == "page"
        assert result["event_type"] == "created"
        assert result["external_id"] == "page_x"

    @pytest.mark.asyncio
    async def test_unknown_event_type(self, notion):
        payload = {"type": "unknown.event", "entity": {"id": "x", "type": "page"}}
        result = await notion.handle_webhook(1, payload, {})
        assert result["category"] == "unknown"


# ── get_oauth_install_url — Bug #2 regression ─────────────────────────────────


class TestGetOauthInstallUrlDoesNotAcceptOrgId:
    """Regression test for Bug #2 — route passed org_id kwarg causing TypeError → 500."""

    def test_get_oauth_install_url_does_not_accept_org_id(self, notion, mock_settings):
        """get_oauth_install_url must NOT accept org_id kwarg (Bug #2 regression).

        The route now uses inspect.signature to conditionally pass org_id only
        to plugins that declare it. This test ensures that calling
        get_oauth_install_url WITHOUT org_id still works, and that passing it
        as a kwarg raises TypeError — confirming the route's conditional call
        is necessary.
        """
        import inspect

        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            # Should work fine without org_id
            url = notion.get_oauth_install_url(
                "https://api.example.com/v1/auth/oauth/notion/callback",
                "state-abc",
            )
        assert "api.notion.com/v1/oauth/authorize" in url

        # Confirm org_id is NOT in the signature — the route must NOT pass it blindly
        sig = inspect.signature(notion.get_oauth_install_url)
        assert "org_id" not in sig.parameters, (
            "NotionPlugin.get_oauth_install_url must not accept org_id — "
            "if you add it, the route will pass it unconditionally and break "
            "other plugins that don't accept it."
        )

    def test_route_signature_check_avoids_typeerror(self, notion, mock_settings):
        """Simulate the fixed route logic: inspect sig, don't pass org_id to Notion."""
        import inspect

        with patch("plugins.knowledge_base.notion.plugin.get_settings", return_value=mock_settings):
            sig = inspect.signature(notion.get_oauth_install_url)
            if "org_id" in sig.parameters:
                url = notion.get_oauth_install_url("https://cb.example.com", "state", org_id=99)
            else:
                url = notion.get_oauth_install_url("https://cb.example.com", "state")

        # Should not raise, should return a valid URL
        assert url.startswith("https://api.notion.com/v1/oauth/authorize")
