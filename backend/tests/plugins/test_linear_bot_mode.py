"""Tests for Linear app-only bot integration (Phases 1–2).

All Linear connections use actor=app. No user OAuth path exists.
Webhooks are registered at the OAuth app level in Linear settings — connect()
never calls webhookCreate. HMAC uses LINEAR_WEBHOOK_SECRET (global env).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ─── Constants ────────────────────────────────────────────────────────────────

FAKE_ACCESS = "lin_api_testtoken"
FAKE_REFRESH = "lin_refresh_testtoken"
FAKE_WORKSPACE_ID = "ws-123"
FAKE_APP_USER_ID = "user-app-456"
FAKE_WORKSPACE_NAME = "Acme Corp"


# ─── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture
def linear_plugin():
    from plugins.ticket_orchestration.linear.plugin import LinearPlugin

    return LinearPlugin()


# ─── Test 1: get_oauth_install_url always has actor=app and no admin scope ────


@pytest.mark.asyncio
async def test_oauth_url_always_actor_app(linear_plugin):
    with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
        mock_settings.return_value.LINEAR_CLIENT_ID = "test-client-id"
        url = linear_plugin.get_oauth_install_url("https://example.com/callback", "state123")

    assert "actor=app" in url
    # admin scope must not be present
    assert "admin" not in url
    # Required app scopes must be present
    assert "app%3Aassignable" in url or "app:assignable" in url


# ─── Test 2: exchange_oauth_code persists refresh token ───────────────────────


@pytest.mark.asyncio
async def test_exchange_oauth_code_stores_refresh_token(linear_plugin):
    with patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient") as mock_client:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "access_token": FAKE_ACCESS,
            "refresh_token": FAKE_REFRESH,
            "expires_in": 86400,
            "scope": "read,write,issues:create,app:assignable,app:mentionable",
            "token_type": "Bearer",
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client.return_value.__aenter__ = AsyncMock(return_value=mock_client.return_value)
        mock_client.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value.post = AsyncMock(return_value=mock_resp)

        with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
            mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
            mock_settings.return_value.LINEAR_CLIENT_SECRET = "csecret"
            result = await linear_plugin.exchange_oauth_code("auth_code_xyz", "https://example.com/callback")

    assert result["access_token"] == FAKE_ACCESS
    assert result["refresh_token"] == FAKE_REFRESH
    assert result["expires_in"] == 86400


# ─── Test 3: connect() never calls webhookCreate and stores app metadata ──────


@pytest.mark.asyncio
async def test_connect_no_webhook_create_stores_app_metadata(linear_plugin):
    mock_viewer = {
        "id": FAKE_APP_USER_ID,
        "organization": {
            "id": FAKE_WORKSPACE_ID,
            "name": FAKE_WORKSPACE_NAME,
            "urlKey": "acme",
        },
    }

    captured_provider_data = {}

    def fake_persist(
        org_id, *, access_token, refresh_token, integration_identifier, config, provider_data, connected_by
    ):
        captured_provider_data.update(provider_data)
        return {"status": "connected"}

    with (
        patch.object(linear_plugin, "persist_connection", side_effect=fake_persist),
        patch.object(linear_plugin, "update_credential_status", return_value=None),
        patch(
            "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
            new_callable=AsyncMock,
            return_value=mock_viewer,
        ),
        patch(
            "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
            new_callable=AsyncMock,
            return_value=[{"id": "team-1", "name": "Eng", "key": "ENG"}],
        ),
        patch(
            "plugins.ticket_orchestration.linear.plugin._LinearApiClient.create_webhook",
            new_callable=AsyncMock,
        ) as mock_create_webhook,
        patch(
            "plugins.ticket_orchestration.linear.plugin.get_settings",
        ) as mock_settings,
    ):
        mock_settings.return_value.LINEAR_WEBHOOK_SECRET = "test-secret"
        mock_settings.return_value.LINEAR_OAUTH_CALLBACK_URL = "https://example.com/cb"

        await linear_plugin.connect(
            org_id=42,
            config={
                "access_token": FAKE_ACCESS,
                "refresh_token": FAKE_REFRESH,
                "expires_in": 86400,
            },
        )

    # Webhook must NOT be created
    mock_create_webhook.assert_not_called()

    # App-mode metadata must be stored
    assert captured_provider_data["auth_mode"] == "app"
    assert captured_provider_data["webhook_mode"] == "oauth_app"
    assert captured_provider_data["workspace_id"] == FAKE_WORKSPACE_ID
    assert captured_provider_data["app_user_id"] == FAKE_APP_USER_ID
    # No human PII
    assert "connected_user" not in captured_provider_data


# ─── Test 4: refresh_credential calls Linear token endpoint and rotates tokens ─


@pytest.mark.asyncio
async def test_refresh_credential_rotates_tokens(linear_plugin):
    new_access = "lin_api_new_access"
    new_refresh = "lin_refresh_new"

    with (
        patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient") as mock_client,
        patch(
            "plugins.ticket_orchestration.linear.plugin.get_db_session",
        ) as mock_db,
        patch("plugins.ticket_orchestration.linear.plugin.PluginConfigRepository") as mock_repo_cls,
        patch(
            "plugins.ticket_orchestration.linear.plugin.get_settings",
        ) as mock_settings,
    ):
        mock_settings.return_value.LINEAR_CLIENT_ID = "cid"
        mock_settings.return_value.LINEAR_CLIENT_SECRET = "csec"

        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "expires_in": 86400,
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client.return_value.__aenter__ = AsyncMock(return_value=mock_client.return_value)
        mock_client.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_client.return_value.post = AsyncMock(return_value=mock_resp)

        # DB session context manager mock
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_row = MagicMock()
        mock_row.access_token = FAKE_ACCESS
        mock_row.refresh_token = FAKE_REFRESH
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.get_for_org.return_value = mock_row

        result = await linear_plugin.refresh_credential(42, {"refresh_token": FAKE_REFRESH})

    assert result["access_token"] == new_access
    assert result["refresh_token"] == new_refresh
    # Token POST must use refresh_token grant
    post_call = mock_client.return_value.post.call_args
    assert post_call[1]["data"]["grant_type"] == "refresh_token"
    assert post_call[1]["data"]["refresh_token"] == FAKE_REFRESH


# ─── Test 5: health_check returns reconnect_required for legacy user-mode rows ─


@pytest.mark.asyncio
async def test_health_check_rejects_legacy_user_mode(linear_plugin):
    mock_row = MagicMock()
    mock_row.status = "connected"
    mock_row.provider_data = {"auth_mode": "user"}  # legacy row

    with patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row):
        result = await linear_plugin.health_check(org_id=1)

    assert result["healthy"] is False
    assert result["reason"] == "reconnect_required"


# ─── Test 6: verify_webhook_signature HMAC check ──────────────────────────────


def test_verify_webhook_signature_valid(linear_plugin):
    secret = "test-signing-secret"
    body = b'{"type":"Issue","action":"create"}'
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
        mock_settings.return_value.LINEAR_WEBHOOK_SECRET = secret
        valid, reason = linear_plugin.verify_webhook_signature(body, {"linear-signature": sig})

    assert valid is True
    assert reason == "ok"


def test_verify_webhook_signature_invalid(linear_plugin):
    secret = "test-signing-secret"
    body = b'{"type":"Issue","action":"create"}'

    with patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings:
        mock_settings.return_value.LINEAR_WEBHOOK_SECRET = secret
        valid, reason = linear_plugin.verify_webhook_signature(body, {"linear-signature": "badsig"})

    assert valid is False
    assert reason == "invalid_signature"


def test_verify_webhook_signature_missing_header(linear_plugin):
    valid, reason = linear_plugin.verify_webhook_signature(b"body", {})
    assert valid is False
    assert reason == "missing_signature"


# ─── Test 7: resolve_org_id maps organizationId to org ───────────────────────


def test_resolve_org_id_finds_matching_workspace(linear_plugin):
    mock_row = MagicMock()
    mock_row.org_id = 99
    mock_row.provider_data = {"workspace_id": FAKE_WORKSPACE_ID}

    with (
        patch("plugins.ticket_orchestration.linear.plugin.get_db_session") as mock_db,
        patch("plugins.ticket_orchestration.linear.plugin.PluginConfigRepository") as mock_repo_cls,
    ):
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.list_connected.return_value = [mock_row]

        result = linear_plugin.resolve_org_id({"organizationId": FAKE_WORKSPACE_ID}, {})

    assert result == 99


def test_resolve_org_id_returns_none_when_not_found(linear_plugin):
    with (
        patch("plugins.ticket_orchestration.linear.plugin.get_db_session") as mock_db,
        patch("plugins.ticket_orchestration.linear.plugin.PluginConfigRepository") as mock_repo_cls,
    ):
        mock_session = MagicMock()
        mock_db.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        mock_repo = MagicMock()
        mock_repo_cls.return_value = mock_repo
        mock_repo.list_connected.return_value = []

        result = linear_plugin.resolve_org_id({"organizationId": "no-match"}, {})

    assert result is None


def test_resolve_org_id_returns_none_when_no_organization_id(linear_plugin):
    """Payloads without organizationId must return None immediately."""
    result = linear_plugin.resolve_org_id({}, {})
    assert result is None


# ─── Test 8: handle_webhook for AgentSessionEvent.created ─────────────────────


@pytest.mark.asyncio
async def test_handle_webhook_agent_session_created(linear_plugin):
    payload = {
        "type": "AgentSessionEvent",
        "action": "created",
        "organizationId": FAKE_WORKSPACE_ID,
        "agentSession": {
            "id": "session-abc",
            "issue": {"id": "issue-1", "identifier": "ENG-42"},
        },
        "agentActivity": {"id": "activity-1"},
        "webhookTimestamp": int(time.time() * 1000),
    }

    result = await linear_plugin.handle_webhook(org_id=1, payload=payload, headers={})

    assert result["category"] == "agent_session"
    assert result["event_type"] == "created"
    assert result["metadata"]["agent_session_id"] == "session-abc"
    assert result["metadata"]["issue_identifier"] == "ENG-42"


# ─── Test 9: handle_webhook for OAuthApp.revoked disconnects org ──────────────


@pytest.mark.asyncio
async def test_handle_webhook_oauth_revoked_disconnects_org(linear_plugin):
    payload = {
        "type": "OAuthApp",
        "action": "revoked",
        "organizationId": FAKE_WORKSPACE_ID,
        "webhookTimestamp": int(time.time() * 1000),
    }

    with patch.object(linear_plugin, "persist_disconnection") as mock_disconnect:
        result = await linear_plugin.handle_webhook(org_id=5, payload=payload, headers={})

    assert result.get("_skip_persist") is True
    assert result.get("status") == "oauth_revoked"
    mock_disconnect.assert_called_once_with(5)


# ─── Test 10: Stale timestamp is rejected ─────────────────────────────────────


@pytest.mark.asyncio
async def test_handle_webhook_rejects_stale_timestamp(linear_plugin):
    old_ts = int((time.time() - 120) * 1000)  # 2 minutes ago — exceeds 60-second window
    payload = {
        "type": "Issue",
        "action": "create",
        "webhookTimestamp": old_ts,
    }

    result = await linear_plugin.handle_webhook(org_id=1, payload=payload, headers={})

    assert result.get("_skip_persist") is True
    assert result.get("status") == "rejected_stale_timestamp"


# ─── Test 11: Manifest has admin_required and no admin scope ──────────────────


def test_manifest_admin_required_and_no_admin_scope(linear_plugin):
    manifest = getattr(linear_plugin, "_manifest", None)
    if manifest is None:
        pytest.skip("Manifest not loaded in test environment")

    assert manifest.admin_required is True

    scopes = [s.scope for s in (manifest.scopes_display or [])]
    assert "admin" not in scopes
    assert any("app" in s for s in scopes), f"Expected at least one app:* scope, got: {scopes}"


def test_manifest_oauth_connect_flow_has_admin_warning(linear_plugin):
    manifest = getattr(linear_plugin, "_manifest", None)
    if manifest is None:
        pytest.skip("Manifest not loaded in test environment")

    flow = manifest.connect_flow
    assert flow["type"] == "oauth"
    admin_warning = flow.get("admin_warning")
    assert admin_warning is not None, "connect_flow must have admin_warning"
    assert admin_warning["title"], "admin_warning.title must be non-empty"
    assert admin_warning["message"], "admin_warning.message must be non-empty"


# ─── API Key Mode Tests ────────────────────────────────────────────────────────


class TestApiKeyConnect:
    """API Key connection mode — on-prem path."""

    @pytest.mark.asyncio
    async def test_connect_api_key_stores_correct_metadata(self, linear_plugin):
        mock_viewer = {
            "id": "user-api-789",
            "name": "Service Account",
            "organization": {
                "id": FAKE_WORKSPACE_ID,
                "name": FAKE_WORKSPACE_NAME,
                "urlKey": "acme",
            },
        }

        captured_provider_data = {}

        def fake_persist(
            org_id, *, access_token, refresh_token, integration_identifier, config, provider_data, connected_by
        ):
            captured_provider_data.update(provider_data)
            return {"status": "connected"}

        with (
            patch.object(linear_plugin, "persist_connection", side_effect=fake_persist),
            patch.object(linear_plugin, "update_credential_status", return_value=None),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=[{"id": "team-1", "name": "Eng", "key": "ENG"}],
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.create_webhook",
                new_callable=AsyncMock,
            ) as mock_create_webhook,
        ):
            result = await linear_plugin.connect(org_id=10, config={"api_key": "lin_api_test"})

        assert captured_provider_data["auth_mode"] == "api_key"
        assert captured_provider_data["webhook_mode"] == "manual"
        assert captured_provider_data.get("webhook_secret", "") == ""
        assert result["auth_mode"] == "api_key"
        mock_create_webhook.assert_not_called()

    @pytest.mark.asyncio
    async def test_connect_api_key_stores_webhook_secret(self, linear_plugin):
        mock_viewer = {
            "id": "user-api-789",
            "name": "Service Account",
            "organization": {
                "id": FAKE_WORKSPACE_ID,
                "name": FAKE_WORKSPACE_NAME,
                "urlKey": "acme",
            },
        }

        captured_provider_data = {}

        def fake_persist(
            org_id, *, access_token, refresh_token, integration_identifier, config, provider_data, connected_by
        ):
            captured_provider_data.update(provider_data)
            return {"status": "connected"}

        with (
            patch.object(linear_plugin, "persist_connection", side_effect=fake_persist),
            patch.object(linear_plugin, "update_credential_status", return_value=None),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=[],
            ),
        ):
            await linear_plugin.connect(
                org_id=10,
                config={"api_key": "lin_api_test", "webhook_secret": "whsec_abc"},
            )

        assert captured_provider_data["webhook_secret"] == "whsec_abc"

    @pytest.mark.asyncio
    async def test_connect_api_key_invalid_key_raises(self, linear_plugin):
        import httpx as _httpx

        with patch(
            "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
            new_callable=AsyncMock,
            side_effect=_httpx.HTTPStatusError("HTTP 401", request=MagicMock(), response=MagicMock()),
        ):
            with pytest.raises(ValueError, match="authenticate"):
                await linear_plugin.connect(org_id=10, config={"api_key": "lin_api_bad"})

    @pytest.mark.asyncio
    async def test_connect_api_key_no_pii_in_provider_data(self, linear_plugin):
        mock_viewer = {
            "id": "user-api-789",
            "name": "Service Account",
            "organization": {
                "id": FAKE_WORKSPACE_ID,
                "name": FAKE_WORKSPACE_NAME,
                "urlKey": "acme",
            },
        }

        captured_provider_data = {}

        def fake_persist(
            org_id, *, access_token, refresh_token, integration_identifier, config, provider_data, connected_by
        ):
            captured_provider_data.update(provider_data)
            return {"status": "connected"}

        with (
            patch.object(linear_plugin, "persist_connection", side_effect=fake_persist),
            patch.object(linear_plugin, "update_credential_status", return_value=None),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.list_teams",
                new_callable=AsyncMock,
                return_value=[],
            ),
        ):
            await linear_plugin.connect(org_id=10, config={"api_key": "lin_api_test"})

        assert "app_user_id" not in captured_provider_data
        assert "connected_user" not in captured_provider_data


class TestApiKeyHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_api_key_healthy(self, linear_plugin):
        mock_row = MagicMock()
        mock_row.status = "connected"
        mock_row.access_token = "lin_api_test"
        mock_row.provider_data = {
            "auth_mode": "api_key",
            "webhook_mode": "manual",
            "webhook_secret": "s3cr3t",
        }

        mock_viewer = {
            "id": "user-api-789",
            "name": "Service Account",
            "organization": {"id": FAKE_WORKSPACE_ID, "name": FAKE_WORKSPACE_NAME},
        }

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
        ):
            result = await linear_plugin.health_check(org_id=1)

        assert result["healthy"] is True
        assert result["auth_mode"] == "api_key"
        assert result["webhook_mode"] == "manual"
        assert result["webhook_secret_configured"] is True

    @pytest.mark.asyncio
    async def test_health_check_api_key_no_webhook_secret(self, linear_plugin):
        mock_row = MagicMock()
        mock_row.status = "connected"
        mock_row.access_token = "lin_api_test"
        mock_row.provider_data = {
            "auth_mode": "api_key",
            "webhook_mode": "manual",
            "webhook_secret": "",
        }

        mock_viewer = {
            "id": "user-api-789",
            "name": "Service Account",
            "organization": {"id": FAKE_WORKSPACE_ID, "name": FAKE_WORKSPACE_NAME},
        }

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient.get_viewer",
                new_callable=AsyncMock,
                return_value=mock_viewer,
            ),
        ):
            result = await linear_plugin.health_check(org_id=1)

        assert result["webhook_secret_configured"] is False


class TestApiKeyDisconnect:
    @pytest.mark.asyncio
    async def test_disconnect_api_key_skips_token_revocation(self, linear_plugin):
        mock_row = MagicMock()
        mock_row.access_token = FAKE_ACCESS
        mock_row.provider_data = {"auth_mode": "api_key"}

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch(
                "plugins.ticket_orchestration.linear.plugin._revoke_token",
                new_callable=AsyncMock,
            ) as mock_revoke,
            patch.object(linear_plugin, "persist_disconnection") as mock_persist_disc,
        ):
            await linear_plugin.disconnect(org_id=1)

        mock_revoke.assert_not_called()
        mock_persist_disc.assert_called_once_with(1)


class TestApiKeyRefresh:
    @pytest.mark.asyncio
    async def test_refresh_credential_skips_for_api_key(self, linear_plugin):
        mock_row = MagicMock()
        mock_row.provider_data = {"auth_mode": "api_key"}

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch("plugins.ticket_orchestration.linear.plugin.httpx.AsyncClient") as mock_http_client,
        ):
            result = await linear_plugin.refresh_credential(org_id=1, current={})

        assert result is None
        mock_http_client.assert_not_called()


class TestApiKeyWebhookVerification:
    def test_verify_webhook_signature_for_org_api_key_mode(self, linear_plugin):
        secret = "per-org-secret"
        body = b'{"type":"Issue","action":"create"}'
        import hashlib
        import hmac as hmac_lib

        sig = hmac_lib.new(secret.encode(), body, hashlib.sha256).hexdigest()

        mock_row = MagicMock()
        mock_row.provider_data = {
            "auth_mode": "api_key",
            "webhook_secret": secret,
        }

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = ""
            result = linear_plugin.verify_webhook_signature_for_org(1, body, {"linear-signature": sig})
        assert result is True

    def test_verify_webhook_signature_for_org_api_key_wrong_sig(self, linear_plugin):
        secret = "per-org-secret"
        body = b'{"type":"Issue","action":"create"}'

        mock_row = MagicMock()
        mock_row.provider_data = {
            "auth_mode": "api_key",
            "webhook_secret": secret,
        }

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = ""
            result = linear_plugin.verify_webhook_signature_for_org(1, body, {"linear-signature": "wrong-sig"})
        assert result is False

    def test_verify_webhook_signature_for_org_api_key_no_secret(self, linear_plugin):
        body = b'{"type":"Issue","action":"create"}'

        mock_row = MagicMock()
        mock_row.provider_data = {
            "auth_mode": "api_key",
            "webhook_secret": "",
        }

        with (
            patch.object(linear_plugin, "_get_plugin_config", return_value=mock_row),
            patch("plugins.ticket_orchestration.linear.plugin.get_settings") as mock_settings,
        ):
            mock_settings.return_value.LINEAR_WEBHOOK_SECRET = ""
            result = linear_plugin.verify_webhook_signature_for_org(1, body, {})
        assert result is True


class TestManifestDeploymentPicker:
    def test_manifest_has_deployment_picker_with_two_options(self, linear_plugin):
        manifest = linear_plugin._manifest
        if manifest is None:
            pytest.skip("Manifest not loaded in test environment")

        flow = manifest.connect_flow
        assert flow["type"] == "deployment_picker"
        keys = [o["key"] for o in flow["options"]]
        assert "app" in keys
        assert "api_key" in keys

    def test_manifest_api_key_option_has_form_flow(self, linear_plugin):
        manifest = linear_plugin._manifest
        if manifest is None:
            pytest.skip("Manifest not loaded in test environment")

        flow = manifest.connect_flow
        api_key_option = next(o for o in flow["options"] if o["key"] == "api_key")
        assert api_key_option["flow"]["type"] == "form"
        field_keys = [f["key"] for f in api_key_option["flow"]["fields"]]
        assert "api_key" in field_keys
        assert "webhook_secret" in field_keys

    def test_manifest_oauth_app_option_has_admin_warning(self, linear_plugin):
        manifest = linear_plugin._manifest
        if manifest is None:
            pytest.skip("Manifest not loaded in test environment")

        flow = manifest.connect_flow
        app_option = next(o for o in flow["options"] if o["key"] == "app")
        assert app_option["flow"]["type"] == "oauth"
        assert "admin_warning" in app_option["flow"]
        assert app_option["flow"]["admin_warning"]["title"]
