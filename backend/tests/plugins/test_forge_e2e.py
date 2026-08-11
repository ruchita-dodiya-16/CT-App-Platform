"""E2E lifecycle test: Forge install → link → create ticket → disconnect.

Tests the complete Forge connection flow from a Forge app installation
lifecycle event through to creating a Jira ticket as the bot user.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.fixtures.forge_payloads import (
    FAKE_API_BASE_URL,
    FAKE_INSTALLATION_ID,
    FAKE_SIGNING_SECRET,
    FAKE_SYSTEM_TOKEN,
    make_forge_headers,
    make_jira_issue_created_payload,
    make_lifecycle_installed_payload,
)

FAKE_ORG_ID = 99


@pytest.fixture
def plugin():
    with patch("plugins.platform.atlassian_forge.fit_verifier.get_settings") as m:
        m.return_value.FORGE_REMOTE_SIGNING_SECRET = FAKE_SIGNING_SECRET
        m.return_value.FORGE_APP_ID = "ari:cloud:ecosystem::app/test"
        from plugins.platform.atlassian_forge.plugin import AtlassianForgePlugin

        p = AtlassianForgePlugin()
    return p


@pytest.mark.asyncio
async def test_full_lifecycle_forge_mode(plugin):
    """
    1. Forge app installed on customer site → lifecycle event received
    2. Admin links installation to org via connect()
    3. Jira issue event arrives → routed to internal plugin
    4. Disconnect clears everything
    """

    # Step 1: Receive lifecycle installed event
    lifecycle_payload = make_lifecycle_installed_payload()
    with patch.object(plugin, "_store_pending_installation") as mock_store:
        result = await plugin._handle_lifecycle(lifecycle_payload, {})

    assert result["status"] == "pending_link"
    mock_store.assert_called_once_with(
        installation_id=FAKE_INSTALLATION_ID,
        api_base_url=FAKE_API_BASE_URL,
        payload=lifecycle_payload,
    )

    # Step 2: Admin links installation to org
    mock_repo = MagicMock()
    mock_row2 = MagicMock()
    mock_row2.forge_installation_id = None
    mock_repo.get_for_org.return_value = mock_row2
    mock_session = MagicMock()
    mock_session.__enter__ = MagicMock(return_value=mock_session)
    mock_session.__exit__ = MagicMock(return_value=False)

    with (
        patch.object(plugin, "persist_connection") as mock_persist,
        patch.object(plugin, "_sync_internal_plugins") as mock_sync,
        patch("plugins.platform.atlassian_forge.plugin.get_db_session", return_value=mock_session),
        patch("plugins.platform.atlassian_forge.plugin.PluginConfigRepository", return_value=mock_repo),
    ):
        connect_result = await plugin.connect(
            FAKE_ORG_ID,
            {
                "deployment_type": "cloud_forge",
                "installation_id": FAKE_INSTALLATION_ID,
                "api_base_url": FAKE_API_BASE_URL,
            },
        )

    assert connect_result["status"] == "connected"
    mock_persist.assert_called_once()
    mock_sync.assert_called_once()

    # Step 3: Jira issue event arrives
    plugin._token_manager.store_token(FAKE_INSTALLATION_ID, FAKE_SYSTEM_TOKEN)
    issue_payload = make_jira_issue_created_payload()
    headers = make_forge_headers("jira:issueCreated")

    mock_internal = MagicMock()
    mock_internal.process_normalized_event = AsyncMock(return_value={"action": "issue_created", "key": "SEC-42"})
    from plugins.registry import PluginRegistry as _RealReg

    with patch.object(_RealReg, "get", return_value=mock_internal):
        event_result = await plugin.handle_webhook(FAKE_ORG_ID, issue_payload, headers)

    assert event_result["status"] == "processed"
    assert event_result["source"] == "atlassian_forge_jira"
    mock_internal.process_normalized_event.assert_called_once()

    # Step 4: Disconnect
    mock_row = MagicMock()
    mock_row.forge_installation_id = FAKE_INSTALLATION_ID
    mock_repo2 = MagicMock()
    mock_session2 = MagicMock()
    mock_session2.__enter__ = MagicMock(return_value=mock_session2)
    mock_session2.__exit__ = MagicMock(return_value=False)

    with (
        patch.object(plugin, "_get_plugin_config", return_value=mock_row),
        patch.object(plugin, "persist_disconnection"),
        patch("plugins.platform.atlassian_forge.plugin.get_db_session", return_value=mock_session2),
        patch("plugins.platform.atlassian_forge.plugin.PluginConfigRepository", return_value=mock_repo2),
    ):
        await plugin.disconnect(FAKE_ORG_ID)

    # Token should be evicted from cache
    assert plugin._token_manager.get_token(FAKE_INSTALLATION_ID) is None


@pytest.mark.asyncio
async def test_oauth_mode_connect_requires_access_token(plugin):
    result = await plugin.connect(
        FAKE_ORG_ID,
        {"deployment_type": "cloud_oauth"},
    )
    assert result["status"] == "error"
    assert "access_token" in result["error"]


@pytest.mark.asyncio
async def test_data_center_pat_validation_failure(plugin):
    with patch("plugins.platform.atlassian_forge.plugin.httpx.AsyncClient") as mock_cls:
        import httpx

        mock_client = AsyncMock()
        mock_cls.return_value.__aenter__.return_value = mock_client
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_client.get.side_effect = httpx.HTTPStatusError("Unauthorized", request=MagicMock(), response=mock_resp)
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Unauthorized", request=MagicMock(), response=mock_resp
        )

        result = await plugin.connect(
            FAKE_ORG_ID,
            {
                "deployment_type": "data_center",
                "instance_url": "https://jira.example.com",
                "pat": "invalid-token",
            },
        )

    assert result["status"] == "error"
    assert "401" in result["error"]
