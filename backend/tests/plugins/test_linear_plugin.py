"""Tests for the Linear plugin — OAuth flow, connect, webhooks, tickets."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ticket_orchestration.linear.plugin import (
    LINEAR_AUTH_URL,
    LINEAR_SCOPES,
    LINEAR_TOKEN_URL,
    LinearPlugin,
)


@pytest.fixture
def linear():
    return LinearPlugin()


# ── Helpers ──────────────────────────────────────────────────────────────────


def _mock_http_client(response_data: dict, *, status_code: int = 200):
    """Return a context-manager mock AsyncClient whose post/get return response_data."""
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.json.return_value = response_data
    if status_code >= 400:
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            message=f"HTTP {status_code}",
            request=MagicMock(),
            response=mock_resp,
        )
    else:
        mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    return mock_client


# ── Metadata ─────────────────────────────────────────────────────────────────


class TestMetadata:
    def test_plugin_id(self, linear):
        assert linear.plugin_id == "linear"

    def test_category(self, linear):
        assert linear.category == PluginCategory.TICKET_ORCHESTRATION

    def test_capabilities(self, linear):
        expected = {
            PluginCapability.OAUTH,
            PluginCapability.WEBHOOKS,
            PluginCapability.FETCH_TICKETS,
            PluginCapability.CREATE_TICKETS,
            PluginCapability.UPDATE_TICKETS,
        }
        assert linear.capabilities == expected

    def test_credential_type(self, linear):
        assert linear.credential_policy.credential_type == CredentialType.OAUTH

    def test_supports_refresh_is_true(self, linear):
        """Linear tokens expire ~24h — refresh must be enabled."""
        assert linear.credential_policy.supports_refresh is True


# ── get_oauth_install_url ─────────────────────────────────────────────────────


class TestGetOauthInstallUrl:
    def test_url_structure(self, linear):
        with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
            mock_settings.return_value.LINEAR_CLIENT_ID = "test-client-id"
            url = linear.get_oauth_install_url(
                redirect_uri="https://api.example.com/v1/auth/oauth/linear/callback",
                state="random-state-token",
            )

        assert url.startswith(LINEAR_AUTH_URL)
        assert "client_id=test-client-id" in url
        assert "response_type=code" in url
        assert "state=random-state-token" in url
        assert "redirect_uri=" in url
        assert "actor=app" in url

    def test_all_required_scopes_present(self, linear):
        from urllib.parse import parse_qs, urlparse

        with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            url = linear.get_oauth_install_url(
                redirect_uri="https://example.com/callback",
                state="st",
            )
        qs = parse_qs(urlparse(url).query)
        scopes_in_url = qs.get("scope", [""])[0].split(",")
        for scope in LINEAR_SCOPES.split(","):
            assert scope in scopes_in_url, f"scope '{scope}' not found in {scopes_in_url}"
        # admin scope must never appear in app-mode OAuth URL
        assert "admin" not in scopes_in_url

    def test_linear_authorize_endpoint(self, linear):
        with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            url = linear.get_oauth_install_url("https://example.com/cb", "st")
        assert "linear.app/oauth/authorize" in url

    def test_actor_app_always_present(self, linear):
        with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            url = linear.get_oauth_install_url("https://example.com/cb", "st")
        assert "actor=app" in url


# ── exchange_oauth_code ───────────────────────────────────────────────────────


class TestExchangeOauthCode:
    @pytest.mark.asyncio
    async def test_success(self, linear):
        token_response = {
            "access_token": "lin_api_abc123",
            "refresh_token": "lin_refresh_abc",
            "expires_in": 86400,
            "scope": "read,write,issues:create,app:assignable,app:mentionable",
            "token_type": "Bearer",
        }
        mock_client = _mock_http_client(token_response)

        with (
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            mock_settings.return_value.LINEAR_CLIENT_SECRET = "csecret"
            result = await linear.exchange_oauth_code("auth-code-xyz", "https://example.com/cb")

        assert result["access_token"] == "lin_api_abc123"
        assert result["refresh_token"] == "lin_refresh_abc"
        assert result["expires_in"] == 86400
        assert result["token_type"] == "Bearer"
        assert "admin" not in result.get("scope", "")

    @pytest.mark.asyncio
    async def test_invalid_code_raises(self, linear):
        mock_client = _mock_http_client({}, status_code=400)

        with (
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            mock_settings.return_value.LINEAR_CLIENT_SECRET = "csecret"
            with pytest.raises(httpx.HTTPStatusError):
                await linear.exchange_oauth_code("bad-code", "https://example.com/cb")

    @pytest.mark.asyncio
    async def test_calls_linear_token_url(self, linear):
        token_response = {
            "access_token": "tok",
            "refresh_token": "ref",
            "expires_in": 86400,
            "scope": "read",
            "token_type": "Bearer",
        }
        mock_client = _mock_http_client(token_response)

        with (
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            mock_settings.return_value.LINEAR_CLIENT_SECRET = "csecret"
            await linear.exchange_oauth_code("code", "https://example.com/cb")

        call_args = mock_client.post.call_args
        assert "api.linear.app/oauth/token" in str(call_args)


# ── connect ───────────────────────────────────────────────────────────────────


class TestConnect:
    @pytest.mark.asyncio
    async def test_connect_stores_app_metadata(self, linear):
        """connect() stores app-mode metadata; no webhookCreate is called."""
        mock_viewer = {
            "id": "usr_app_456",
            "organization": {
                "id": "org_ws_123",
                "name": "Acme Corp",
                "urlKey": "acme",
            },
        }
        mock_teams = [{"id": "team_1", "name": "Backend", "key": "BACK"}]

        captured_provider_data = {}

        def fake_persist(
            org_id, *, access_token, refresh_token, integration_identifier, config, provider_data, connected_by
        ):
            captured_provider_data.update(provider_data)
            return {"status": "connected"}

        with (
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=mock_teams,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.create_webhook",
                new_callable=AsyncMock,
            ) as mock_create_webhook,
            patch.object(linear, "persist_connection", side_effect=fake_persist),
            patch.object(linear, "update_credential_status", return_value=None),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = "test-secret"
            mock_settings.return_value.LINEAR_OAUTH_CALLBACK_URL = "https://example.com/cb"
            result = await linear.connect(
                org_id=1,
                config={
                    "access_token": "lin_api_token_123",
                    "refresh_token": "lin_refresh_abc",
                    "expires_in": 86400,
                },
            )

        assert result["status"] == "connected"
        assert result["auth_mode"] == "app"
        # Webhook must NOT be created
        mock_create_webhook.assert_not_called()
        # App-mode metadata must be stored
        assert captured_provider_data["auth_mode"] == "app"
        assert captured_provider_data["webhook_mode"] == "oauth_app"
        assert captured_provider_data["workspace_id"] == "org_ws_123"
        assert captured_provider_data["app_user_id"] == "usr_app_456"
        # No per-user PII or per-org webhook secret
        assert "connected_user" not in captured_provider_data
        assert "webhook_secret" not in captured_provider_data
        assert "webhook_id" not in captured_provider_data

    @pytest.mark.asyncio
    async def test_connect_with_code_backward_compat(self, linear):
        """Backward-compat: config has code+redirect_uri → exchange internally."""
        mock_tokens = {
            "access_token": "lin_api_exchanged",
            "refresh_token": "lin_ref_xyz",
            "expires_in": 86400,
            "scope": "read,write,issues:create,app:assignable,app:mentionable",
        }
        mock_viewer = {
            "id": "usr_app_789",
            "organization": {"id": "org_ws_999", "name": "Acme Corp", "urlKey": "acme"},
        }
        mock_teams = [{"id": "team_1", "name": "Backend", "key": "BACK"}]

        with (
            patch(
                "plugins.ticket_orchestration.linear.plugin._exchange_code",
                new_callable=AsyncMock,
                return_value=mock_tokens,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=mock_teams,
            ),
            patch.object(linear, "persist_connection", return_value={"status": "connected"}),
            patch.object(linear, "update_credential_status", return_value=None),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            mock_settings.return_value.LINEAR_CLIENT_SECRET = "csecret"
            mock_settings.return_value.LINEAR_OAUTH_CALLBACK_URL = "https://example.com/cb"
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = "test-secret"
            result = await linear.connect(
                org_id=1,
                config={"code": "auth-code-xyz", "redirect_uri": "https://example.com/cb"},
            )

        assert result["status"] == "connected"
        assert result["auth_mode"] == "app"


# ── disconnect ────────────────────────────────────────────────────────────────


class TestDisconnect:
    @pytest.mark.asyncio
    async def test_disconnect_revokes_token_and_deletes_webhook(self, linear):
        mock_row = MagicMock()
        mock_row.provider_data = {"webhook_id": "wh_xyz", "webhook_secret": "secret"}
        mock_row.access_token = "lin_api_token"

        revoke_client = _mock_http_client({})
        delete_wh_client = _mock_http_client({"data": {"webhookDelete": {"success": True}}})

        call_idx = {"n": 0}
        clients = [delete_wh_client, revoke_client]

        def _client_factory(*args, **kwargs):
            c = clients[min(call_idx["n"], len(clients) - 1)]
            call_idx["n"] += 1
            return c

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", side_effect=_client_factory),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
            patch.object(linear, "persist_disconnection") as mock_persist_disc,
        ):
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            await linear.disconnect(org_id=1)

        mock_persist_disc.assert_called_once_with(1)

    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected(self, linear):
        """disconnect() should still call persist_disconnection even if no row."""
        with (
            patch.object(linear, "_get_plugin_config", return_value=None),
            patch.object(linear, "persist_disconnection") as mock_persist_disc,
        ):
            await linear.disconnect(org_id=99)

        mock_persist_disc.assert_called_once_with(99)

    @pytest.mark.asyncio
    async def test_revoke_failure_does_not_block_disconnect(self, linear):
        mock_row = MagicMock()
        mock_row.provider_data = {}
        mock_row.access_token = "lin_api_token"

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch(
                "plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient",
                side_effect=Exception("network error"),
            ),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings"),
            patch.object(linear, "persist_disconnection") as mock_persist_disc,
        ):
            await linear.disconnect(org_id=1)

        mock_persist_disc.assert_called_once_with(1)


# ── fetch_tickets (search_issues) ─────────────────────────────────────────────


class TestFetchTickets:
    @pytest.mark.asyncio
    async def test_search_issues_returns_list(self, linear):
        issues_resp = {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "id": "iss_1",
                            "identifier": "BACK-1",
                            "title": "Fix login bug",
                            "state": {"name": "In Progress"},
                            "priority": 2,
                            "assignee": None,
                            "team": {"id": "team_1", "key": "BACK"},
                            "createdAt": "2026-01-01T00:00:00.000Z",
                            "updatedAt": "2026-01-02T00:00:00.000Z",
                        }
                    ],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        }
        mock_row = MagicMock()
        mock_row.status = "connected"
        mock_row.access_token = "lin_api_tok"
        mock_client = _mock_http_client(issues_resp)

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch.object(linear, "ensure_credential_valid", new_callable=AsyncMock) as mock_ensure,
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            mock_ensure.return_value = MagicMock(valid=True, access_token="lin_api_tok")
            result = await linear.search_issues(org_id=1)

        assert len(result) == 1
        assert result[0]["identifier"] == "BACK-1"
        assert result[0]["title"] == "Fix login bug"

    @pytest.mark.asyncio
    async def test_search_issues_not_connected_returns_empty(self, linear):
        with patch.object(linear, "_get_plugin_config", return_value=None):
            result = await linear.search_issues(org_id=99)
        assert result == []

    @pytest.mark.asyncio
    async def test_search_issues_with_pagination(self, linear):
        page1 = {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "id": "iss_1",
                            "identifier": "A-1",
                            "title": "T1",
                            "state": {},
                            "priority": 0,
                            "assignee": None,
                            "team": {},
                            "createdAt": "",
                            "updatedAt": "",
                        }
                    ],
                    "pageInfo": {"hasNextPage": True, "endCursor": "cursor1"},
                }
            }
        }
        page2 = {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "id": "iss_2",
                            "identifier": "A-2",
                            "title": "T2",
                            "state": {},
                            "priority": 0,
                            "assignee": None,
                            "team": {},
                            "createdAt": "",
                            "updatedAt": "",
                        }
                    ],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }
            }
        }
        responses = [page1, page2]
        call_idx = {"n": 0}

        async def _post(*args, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = MagicMock()
            r.json.return_value = responses[call_idx["n"]]
            call_idx["n"] += 1
            return r

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=_post)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock(status="connected", access_token="tok")

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch.object(linear, "ensure_credential_valid", new_callable=AsyncMock) as mock_ensure,
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            mock_ensure.return_value = MagicMock(valid=True, access_token="tok")
            result = await linear.search_issues(org_id=1)

        assert len(result) == 2


# ── create_ticket ─────────────────────────────────────────────────────────────


class TestCreateTicket:
    @pytest.mark.asyncio
    async def test_create_ticket_success(self, linear):
        teams_resp = {"data": {"teams": {"nodes": [{"id": "team_1", "name": "Backend", "key": "BACK"}]}}}
        create_resp = {
            "data": {
                "issueCreate": {
                    "success": True,
                    "issue": {
                        "id": "iss_new",
                        "identifier": "BACK-42",
                        "title": "Security: SQL injection",
                        "url": "https://linear.app/acme/issue/BACK-42",
                    },
                }
            }
        }
        responses = [teams_resp, create_resp]
        call_idx = {"n": 0}

        async def _post(*args, **kwargs):
            r = MagicMock()
            r.status_code = 200
            r.raise_for_status = MagicMock()
            r.json.return_value = responses[call_idx["n"]]
            call_idx["n"] += 1
            return r

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=_post)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        mock_row = MagicMock(status="connected", access_token="tok")

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch.object(linear, "ensure_credential_valid", new_callable=AsyncMock) as mock_ensure,
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            mock_ensure.return_value = MagicMock(valid=True, access_token="tok")
            result = await linear.create_ticket(1, "BACK", "Security: SQL injection")

        assert result["identifier"] == "BACK-42"
        assert result["id"] == "iss_new"

    @pytest.mark.asyncio
    async def test_create_ticket_not_connected_raises(self, linear):
        with patch.object(linear, "_get_plugin_config", return_value=None):
            with pytest.raises(RuntimeError, match="not connected"):
                await linear.create_ticket(1, "BACK", "Title")

    @pytest.mark.asyncio
    async def test_create_ticket_unknown_team_raises(self, linear):
        teams_resp = {"data": {"teams": {"nodes": []}}}
        mock_client = _mock_http_client(teams_resp)
        mock_row = MagicMock(status="connected", access_token="tok")

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch.object(linear, "ensure_credential_valid", new_callable=AsyncMock) as mock_ensure,
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            mock_ensure.return_value = MagicMock(valid=True, access_token="tok")
            with pytest.raises(ValueError, match="not found"):
                await linear.create_ticket(1, "UNKNOWN", "Title")


# ── Webhook signature verification ────────────────────────────────────────────


class TestWebhookSignature:
    def test_verify_signature_for_org_success(self, linear):
        body = b'{"type":"Issue","action":"create"}'
        secret = "webhook-secret-abc"
        expected_sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

        mock_row = MagicMock()
        mock_row.provider_data = {"webhook_secret": secret}

        with patch.object(linear, "_get_plugin_config", return_value=mock_row):
            result = linear.verify_webhook_signature_for_org(
                org_id=1,
                body=body,
                headers={"linear-signature": expected_sig},
            )

        assert result is True

    def test_verify_signature_for_org_mismatch(self, linear):
        body = b'{"type":"Issue","action":"create"}'
        mock_row = MagicMock()
        mock_row.provider_data = {"webhook_secret": "correct-secret"}

        with patch.object(linear, "_get_plugin_config", return_value=mock_row):
            result = linear.verify_webhook_signature_for_org(
                org_id=1,
                body=body,
                headers={"linear-signature": "invalid-sig"},
            )

        assert result is False

    def test_verify_signature_no_org_returns_false(self, linear):
        with patch.object(linear, "_get_plugin_config", return_value=None):
            result = linear.verify_webhook_signature_for_org(1, b"body", {})
        assert result is False

    def test_verify_signature_no_secret_dev_mode_allows(self, linear):
        """If no webhook_secret is stored (dev mode), verification passes."""
        mock_row = MagicMock()
        mock_row.provider_data = {}

        with patch.object(linear, "_get_plugin_config", return_value=mock_row):
            result = linear.verify_webhook_signature_for_org(1, b"body", {})

        assert result is True

    def test_verify_webhook_signature_missing_header_returns_false(self, linear):
        ok, reason = linear.verify_webhook_signature(b"body", {})
        assert ok is False
        assert reason == "missing_signature"


# ── handle_webhook ────────────────────────────────────────────────────────────


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_issue_create_event(self, linear):
        payload = {
            "type": "Issue",
            "action": "create",
            "data": {
                "id": "iss_abc",
                "identifier": "BACK-1",
                "title": "Security finding",
                "team": {"id": "team_1"},
                "url": "https://linear.app/acme/issue/BACK-1",
            },
        }
        result = await linear.handle_webhook(1, payload, {})
        assert result["category"] == "ticket"
        assert result["event_type"] == "created"
        assert result["source"] == "linear"
        assert result["external_id"] == "iss_abc"
        assert result["metadata"]["identifier"] == "BACK-1"

    @pytest.mark.asyncio
    async def test_comment_update_event(self, linear):
        payload = {
            "type": "Comment",
            "action": "update",
            "data": {"id": "cmt_1"},
        }
        result = await linear.handle_webhook(1, payload, {})
        assert result["category"] == "comment"
        assert result["event_type"] == "updated"

    @pytest.mark.asyncio
    async def test_unknown_event_type(self, linear):
        payload = {"type": "UnknownType", "action": "foobar", "data": {"id": "x"}}
        result = await linear.handle_webhook(1, payload, {})
        assert result["category"] == "unknown"
        assert result["source"] == "linear"


# ── list_projects ─────────────────────────────────────────────────────────────


class TestListProjects:
    @pytest.mark.asyncio
    async def test_returns_teams_as_projects(self, linear):
        teams_resp = {
            "data": {
                "teams": {
                    "nodes": [
                        {"id": "t1", "name": "Backend", "key": "BACK"},
                        {"id": "t2", "name": "Security", "key": "SEC"},
                    ]
                }
            }
        }
        mock_row = MagicMock(status="connected", access_token="tok")
        mock_client = _mock_http_client(teams_resp)

        with (
            patch.object(linear, "_get_plugin_config", return_value=mock_row),
            patch.object(linear, "ensure_credential_valid", new_callable=AsyncMock) as mock_ensure,
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient", return_value=mock_client),
        ):
            mock_ensure.return_value = MagicMock(valid=True, access_token="tok")
            result = await linear.list_projects(1)

        assert len(result) == 2
        assert result[0]["key"] == "BACK"
        assert result[1]["key"] == "SEC"

    @pytest.mark.asyncio
    async def test_not_connected_returns_empty(self, linear):
        with patch.object(linear, "_get_plugin_config", return_value=None):
            result = await linear.list_projects(99)
        assert result == []


# ── _connect_oauth_app guard clause — Bug #3 regression ──────────────────────


class TestConnectOauthAppGuardClause:
    """Regression tests for Bug #3 — unguarded empty code caused 500."""

    @pytest.mark.asyncio
    async def test_empty_code_and_no_access_token_raises_400(self, linear):
        """When both access_token and code are absent, must raise HTTP 400 (Bug #3 fix)."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            await linear._connect_oauth_app(
                org_id=1,
                config={},  # no access_token, no code
            )

        assert exc_info.value.status_code == 400
        assert "access_token" in exc_info.value.detail or "code" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_empty_code_string_raises_400(self, linear):
        """Explicitly empty string for 'code' must also raise HTTP 400."""
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            await linear._connect_oauth_app(
                org_id=1,
                config={"code": "", "redirect_uri": "https://example.com/cb"},
            )

        assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_valid_code_proceeds_to_exchange(self, linear):
        """Valid 'code' must reach the token exchange (not raise 400)."""
        mock_tokens = {
            "access_token": "lin_tok_123",
            "token_type": "Bearer",
            "scope": "read,write",
        }
        mock_viewer = {"id": "usr_1", "organization": {"id": "org_1", "name": "Acme", "urlKey": "acme"}}
        mock_teams = [{"id": "t1", "name": "Backend", "key": "BACK"}]

        with (
            patch(
                "plugins.ticket_orchestration.linear.plugin._exchange_code",
                new_callable=AsyncMock,
                return_value=mock_tokens,
            ) as mock_exchange,
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=mock_teams,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.create_webhook",
                new_callable=AsyncMock,
            ),
            patch.object(linear, "persist_connection", return_value={"status": "connected"}),
            patch.object(linear, "update_credential_status", return_value=None),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = "test-secret"
            mock_settings.return_value.LINEAR_OAUTH_CALLBACK_URL = "https://example.com/cb"
            await linear._connect_oauth_app(
                org_id=1,
                config={
                    "code": "valid-auth-code",
                    "redirect_uri": "https://example.com/cb",
                },
            )

        mock_exchange.assert_called_once()
        call_args = mock_exchange.call_args
        assert call_args[0][0] == "valid-auth-code"

    @pytest.mark.asyncio
    async def test_access_token_skips_code_exchange(self, linear):
        """When access_token is provided directly, code exchange must be skipped."""
        mock_viewer = {"id": "usr_1", "organization": {"id": "org_1", "name": "Acme", "urlKey": "acme"}}
        mock_teams = [{"id": "t1", "name": "Backend", "key": "BACK"}]

        with (
            patch(
                "plugins.ticket_orchestration.linear.plugin._exchange_code",
                new_callable=AsyncMock,
            ) as mock_exchange,
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=mock_teams,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.create_webhook",
                new_callable=AsyncMock,
            ),
            patch.object(linear, "persist_connection", return_value={"status": "connected"}),
            patch.object(linear, "update_credential_status", return_value=None),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = "secret"
            mock_settings.return_value.LINEAR_OAUTH_CALLBACK_URL = "https://example.com/cb"
            await linear._connect_oauth_app(
                org_id=1,
                config={"access_token": "existing-token"},
            )

        mock_exchange.assert_not_called()
