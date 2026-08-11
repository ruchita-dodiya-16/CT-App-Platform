"""Tests for AtlassianForgeConfluencePlugin — page operations."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.fixtures.forge_payloads import (
    FAKE_CLOUD_ID,
    FAKE_INSTALLATION_ID,
    FAKE_SYSTEM_TOKEN,
)

FAKE_ORG_ID = 42


@pytest.fixture
def conf_plugin():
    from plugins.knowledge_base.atlassian_forge_confluence.plugin import AtlassianForgeConfluencePlugin

    return AtlassianForgeConfluencePlugin()


def _make_connected_row() -> MagicMock:
    row = MagicMock()
    row.status = "connected"
    row.access_token = None
    row.provider_data = {
        "auth_mode": "forge",
        "cloud_id": FAKE_CLOUD_ID,
        "forge_installation_id": FAKE_INSTALLATION_ID,
    }
    return row


@pytest.mark.asyncio
async def test_create_page(conf_plugin):
    mock_row = _make_connected_row()
    mock_token_mgr = MagicMock()
    mock_token_mgr.get_token.return_value = FAKE_SYSTEM_TOKEN

    with (
        patch.object(conf_plugin, "_get_plugin_config", return_value=mock_row),
        patch(
            "plugins.knowledge_base.atlassian_forge_confluence.client.get_forge_token_manager",
            return_value=mock_token_mgr,
        ),
        patch("plugins.knowledge_base.atlassian_forge_confluence.client.httpx.AsyncClient") as mock_client_cls,
    ):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "id": "123456",
            "title": "Test Page",
            "_links": {"webui": "/wiki/spaces/SEC/pages/123456"},
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client.post.return_value = mock_resp

        result = await conf_plugin.create_page(FAKE_ORG_ID, "SEC", "Test Page", "<p>Content</p>")

    assert result["status"] == "created"
    assert result["id"] == "123456"


@pytest.mark.asyncio
async def test_search_pages_returns_list(conf_plugin):
    mock_row = _make_connected_row()
    mock_token_mgr = MagicMock()
    mock_token_mgr.get_token.return_value = FAKE_SYSTEM_TOKEN

    with (
        patch.object(conf_plugin, "_get_plugin_config", return_value=mock_row),
        patch(
            "plugins.knowledge_base.atlassian_forge_confluence.client.get_forge_token_manager",
            return_value=mock_token_mgr,
        ),
        patch("plugins.knowledge_base.atlassian_forge_confluence.client.httpx.AsyncClient") as mock_client_cls,
    ):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "results": [{"id": "1", "title": "Security Runbook", "space": {"key": "SEC"}, "_links": {}}]
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client_cls.return_value.__aenter__.return_value = mock_client
        mock_client.get.return_value = mock_resp

        results = await conf_plugin.search_pages(FAKE_ORG_ID, "security", space_key="SEC")

    assert len(results) == 1
    assert results[0]["title"] == "Security Runbook"


@pytest.mark.asyncio
async def test_connect_is_noop(conf_plugin):
    result = await conf_plugin.connect(FAKE_ORG_ID, {})
    assert result["status"] == "managed_by_parent"


@pytest.mark.asyncio
async def test_disconnect_is_noop(conf_plugin):
    await conf_plugin.disconnect(FAKE_ORG_ID)


@pytest.mark.asyncio
async def test_health_check_not_connected(conf_plugin):
    with patch.object(conf_plugin, "_get_plugin_config", return_value=None):
        result = await conf_plugin.health_check(FAKE_ORG_ID)
    assert result["healthy"] is False


# ── Sentry noise-reduction: "no token" paths log at WARNING (CT-DEV-8R/8Q) ───


@pytest.mark.asyncio
async def test_list_spaces_no_token_returns_empty_and_warns(conf_plugin):
    """list_spaces must return [] and log at WARNING (not ERROR) when Confluence
    is not connected ('No token available' / 'not connected')."""
    with (
        patch.object(
            conf_plugin,
            "_get_client",
            side_effect=Exception("No token available for org_id=42"),
        ),
        patch("plugins.knowledge_base.atlassian_forge_confluence.plugin.logger") as mock_log,
    ):
        result = await conf_plugin.list_spaces(FAKE_ORG_ID)

    assert result == []
    mock_log.warning.assert_called_once()
    mock_log.error.assert_not_called()


@pytest.mark.asyncio
async def test_list_spaces_unexpected_error_logs_at_error(conf_plugin):
    """Unexpected errors in list_spaces must still log at ERROR."""
    with (
        patch.object(
            conf_plugin,
            "_get_client",
            side_effect=Exception("unexpected network failure"),
        ),
        patch("plugins.knowledge_base.atlassian_forge_confluence.plugin.logger") as mock_log,
    ):
        result = await conf_plugin.list_spaces(FAKE_ORG_ID)

    assert result == []
    mock_log.error.assert_called_once()
    mock_log.warning.assert_not_called()


@pytest.mark.asyncio
async def test_search_pages_no_token_returns_empty_and_warns(conf_plugin):
    """search_pages must return [] and log at WARNING when Confluence is not
    connected (CT-DEV-8Q)."""
    with (
        patch.object(
            conf_plugin,
            "_get_client",
            side_effect=Exception("Plugin not connected for org_id=42"),
        ),
        patch("plugins.knowledge_base.atlassian_forge_confluence.plugin.logger") as mock_log,
    ):
        result = await conf_plugin.search_pages(FAKE_ORG_ID, "query")

    assert result == []
    mock_log.warning.assert_called_once()
    mock_log.error.assert_not_called()
