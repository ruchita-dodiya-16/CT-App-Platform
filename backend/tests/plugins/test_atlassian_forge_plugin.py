"""Tests for AtlassianForgePlugin — connect, disconnect, webhook routing, internal sync."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.fixtures.forge_payloads import (
    FAKE_INSTALLATION_ID,
    FAKE_SIGNING_SECRET,
    FAKE_SYSTEM_TOKEN,
    make_forge_headers,
    make_heartbeat_payload,
    make_jira_issue_created_payload,
    make_lifecycle_installed_payload,
    make_lifecycle_uninstalled_payload,
)

FAKE_ORG_ID = 42
FAKE_PAT = "test-personal-access-token"
FAKE_INSTANCE_URL = "https://jira.testcompany.com"


@pytest.fixture
def plugin():
    with patch("plugins.platform.atlassian_forge.fit_verifier.get_settings") as m:
        m.return_value.FORGE_REMOTE_SIGNING_SECRET = FAKE_SIGNING_SECRET
        m.return_value.FORGE_APP_ID = "ari:cloud:ecosystem::app/test"
        from plugins.platform.atlassian_forge.plugin import AtlassianForgePlugin

        p = AtlassianForgePlugin()
    return p


# ── Test: connect cloud_forge mode ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_connect_cloud_forge_requires_installation_id(plugin):
    result = await plugin.connect(FAKE_ORG_ID, {"deployment_type": "cloud_forge"})
    assert result["status"] == "error"
    assert "installation_id" in result["error"]


@pytest.mark.asyncio
async def test_connect_cloud_forge_success(plugin):
    mock_repo = MagicMock()
    mock_row = MagicMock()
    mock_row.forge_installation_id = None
    mock_repo.get_for_org.return_value = mock_row
    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)

    with (
        patch.object(plugin, "persist_connection") as mock_persist,
        patch.object(plugin, "_sync_internal_plugins") as mock_sync,
        patch("plugins.platform.atlassian_forge.plugin.get_db_session", return_value=mock_session),
        patch("plugins.platform.atlassian_forge.plugin.PluginConfigRepository", return_value=mock_repo),
    ):
        result = await plugin.connect(
            FAKE_ORG_ID,
            {
                "deployment_type": "cloud_forge",
                "installation_id": FAKE_INSTALLATION_ID,
                "api_base_url": "https://api.atlassian.com/ex/jira/cloud-123",
            },
        )
    assert result["status"] == "connected"
    assert result["deployment_type"] == "cloud_forge"
    mock_persist.assert_called_once()
    mock_sync.assert_called_once()


# ── Test: connect data_center mode ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_connect_data_center_missing_instance_url(plugin):
    result = await plugin.connect(
        FAKE_ORG_ID,
        {"deployment_type": "data_center", "pat": FAKE_PAT},
    )
    assert result["status"] == "error"
    assert "instance_url" in result["error"]


@pytest.mark.asyncio
async def test_connect_data_center_success(plugin):
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"displayName": "Service Bot", "name": "svcbot"}
    mock_resp.raise_for_status = MagicMock()

    with (
        patch("plugins.platform.atlassian_forge.plugin.httpx.AsyncClient") as mock_client_cls,
        patch.object(plugin, "persist_connection"),
        patch.object(plugin, "_sync_internal_plugins"),
    ):
        mock_client = AsyncMock()
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client.get.return_value = mock_resp

        result = await plugin.connect(
            FAKE_ORG_ID,
            {
                "deployment_type": "data_center",
                "instance_url": FAKE_INSTANCE_URL,
                "pat": FAKE_PAT,
            },
        )

    assert result["status"] == "connected"
    assert result["deployment_type"] == "data_center"
    assert result["instance_url"] == FAKE_INSTANCE_URL


# ── Test: unknown deployment_type ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_connect_unknown_deployment_type(plugin):
    result = await plugin.connect(FAKE_ORG_ID, {"deployment_type": "invalid_mode"})
    assert result["status"] == "error"
    assert "Unknown deployment_type" in result["error"]


# ── Test: get_app_install_url ─────────────────────────────────────────────────


def test_get_app_install_url_requires_env(plugin):
    with patch("plugins.platform.atlassian_forge.plugin.get_settings") as m:
        m.return_value.FORGE_INSTALL_URL = ""
        with pytest.raises(ValueError, match="FORGE_INSTALL_URL"):
            plugin.get_app_install_url()


def test_get_app_install_url_returns_configured_url(plugin):
    with patch("plugins.platform.atlassian_forge.plugin.get_settings") as m:
        m.return_value.FORGE_INSTALL_URL = "https://marketplace.atlassian.com/apps/test"
        url = plugin.get_app_install_url()
    assert url == "https://marketplace.atlassian.com/apps/test"


# ── Test: lifecycle webhook — installed ───────────────────────────────────────


@pytest.mark.asyncio
async def test_handle_lifecycle_installed_stores_pending(plugin):
    payload = make_lifecycle_installed_payload()
    with patch.object(plugin, "_store_pending_installation") as mock_store:
        result = await plugin._handle_lifecycle(payload, {})
    assert result["status"] == "pending_link"
    assert result["_skip_persist"] is True
    mock_store.assert_called_once()


@pytest.mark.asyncio
async def test_handle_lifecycle_uninstalled_disconnects(plugin):
    payload = make_lifecycle_uninstalled_payload()
    mock_row = MagicMock()
    mock_row.org_id = FAKE_ORG_ID

    mock_repo = MagicMock()
    mock_repo.get_by_forge_installation.return_value = mock_row
    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)

    with (
        patch("plugins.platform.atlassian_forge.plugin.get_db_session", return_value=mock_session),
        patch("plugins.platform.atlassian_forge.plugin.PluginConfigRepository", return_value=mock_repo),
        patch.object(plugin, "disconnect", new=AsyncMock()) as mock_disconnect,
    ):
        result = await plugin._handle_lifecycle(payload, {})

    assert result["status"] == "uninstalled"
    mock_disconnect.assert_called_once_with(FAKE_ORG_ID)


# ── Test: heartbeat ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_handle_heartbeat_refreshes_token(plugin):
    import jwt

    fake_claims = {
        "iss": "ari:cloud:ecosystem",
        "exp": 9999999999,
        "ari": FAKE_INSTALLATION_ID,
    }
    fit_token = jwt.encode(fake_claims, "any-secret", algorithm="HS256")
    headers = make_forge_headers("heartbeat", fit_token=fit_token)

    result = await plugin._handle_heartbeat(make_heartbeat_payload(), headers)
    assert result["status"] == "heartbeat_ok"
    assert result["_skip_persist"] is True


# ── Test: product event routing ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_handle_webhook_product_event_routes_to_internal(plugin):
    payload = make_jira_issue_created_payload()
    headers = make_forge_headers("jira:issueCreated")

    mock_internal = MagicMock()
    mock_internal.process_normalized_event = AsyncMock(return_value={})

    from plugins.registry import PluginRegistry as _RealReg

    with patch.object(_RealReg, "get", return_value=mock_internal):
        result = await plugin.handle_webhook(FAKE_ORG_ID, payload, headers)

    assert result["status"] == "processed"
    assert result["source"] == "atlassian_forge_jira"
    mock_internal.process_normalized_event.assert_called_once()


@pytest.mark.asyncio
async def test_handle_webhook_no_org_id_for_product_event(plugin):
    payload = make_jira_issue_created_payload()
    headers = make_forge_headers("jira:issueCreated")
    result = await plugin.handle_webhook(None, payload, headers)
    assert result["status"] == "no_org_id"


# ── Test: disconnect clears token cache ──────────────────────────────────────


@pytest.mark.asyncio
async def test_disconnect_evicts_token(plugin):
    plugin._token_manager.store_token(FAKE_INSTALLATION_ID, FAKE_SYSTEM_TOKEN)
    assert plugin._token_manager.get_token(FAKE_INSTALLATION_ID) is not None

    mock_row = MagicMock()
    mock_row.forge_installation_id = FAKE_INSTALLATION_ID

    mock_repo = MagicMock()
    mock_repo.mark_disconnected.return_value = True
    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)

    with (
        patch.object(plugin, "_get_plugin_config", return_value=mock_row),
        patch.object(plugin, "persist_disconnection"),
        patch("plugins.platform.atlassian_forge.plugin.get_db_session", return_value=mock_session),
        patch("plugins.platform.atlassian_forge.plugin.PluginConfigRepository", return_value=mock_repo),
    ):
        await plugin.disconnect(FAKE_ORG_ID)

    assert plugin._token_manager.get_token(FAKE_INSTALLATION_ID) is None
