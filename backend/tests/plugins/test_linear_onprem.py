"""Tests for Linear on-prem API key flow."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

PLUGIN_ID = "linear"


def _make_plugin():
    from plugins.registry import PluginRegistry

    return PluginRegistry.get(PLUGIN_ID)


def _mock_settings(*, is_on_prem: bool):
    m = MagicMock()
    m.is_on_prem = is_on_prem
    m.DEPLOYMENT_MODE = "on_prem" if is_on_prem else "cloud"
    m.BACKEND_URL = "https://api.example.com"
    return m


class TestLinearOnPrem:
    def test_connect_requires_api_key_in_on_prem(self):
        """On-prem mode raises when api_key is missing from config."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=True),
        ):
            with pytest.raises((KeyError, ValueError, Exception)):
                asyncio.get_event_loop().run_until_complete(plugin.connect(org_id=1, config={}))

    def test_connect_api_key_mode_calls_viewer(self):
        """On-prem connect() validates the api_key via the GraphQL viewer query."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        mock_viewer = {
            "id": "user-1",
            "name": "Test Bot",
            "email": "bot@example.com",
            "organization": {
                "id": "org-1",
                "name": "ACME",
                "urlKey": "acme",
            },
        }

        mock_api = MagicMock()
        mock_api.get_viewer = AsyncMock(return_value=mock_viewer)
        mock_api.list_teams = AsyncMock(return_value=[{"id": "team-1", "name": "Engineering"}])

        with (
            patch(
                "core.config.get_settings",
                return_value=_mock_settings(is_on_prem=True),
            ),
            patch(
                "plugins.ticket_orchestration.linear.plugin._LinearApiClient",
                return_value=mock_api,
            ),
            patch.object(plugin, "persist_connection", return_value={}),
            patch.object(plugin, "_save_secret_config", return_value=None),
        ):
            result = asyncio.get_event_loop().run_until_complete(
                plugin.connect(org_id=1, config={"api_key": "lin_api_testkey"})
            )
        assert result.get("status") == "connected"
        assert result.get("auth_mode") == "api_key"

    def test_connect_uses_oauth_in_cloud_mode(self):
        """Cloud mode routes to OAuth connect, not api_key."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        with (
            patch(
                "core.config.get_settings",
                return_value=_mock_settings(is_on_prem=False),
            ),
            patch.object(
                plugin,
                "_connect_oauth_app",
                new=AsyncMock(return_value={"status": "connected", "auth_mode": "oauth"}),
            ) as mock_oauth,
            patch.object(plugin, "_connect_api_key", new=AsyncMock()) as mock_api_key,
        ):
            result = asyncio.get_event_loop().run_until_complete(
                plugin.connect(org_id=1, config={"access_token": "tok"})
            )

        mock_oauth.assert_called_once()
        mock_api_key.assert_not_called()
        assert result.get("auth_mode") == "oauth"

    def test_setup_assets_on_prem_returns_webhook_and_api_key_url(self):
        """get_setup_assets returns webhook_url and create_api_key_url."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=True),
        ):
            result = asyncio.get_event_loop().run_until_complete(plugin.get_setup_assets(org_id=1, params={}))
        assert "webhook_url" in result
        assert "create_api_key_url" in result
        assert "linear.app" in result["create_api_key_url"]

    def test_setup_assets_empty_in_cloud(self):
        """get_setup_assets returns {} in cloud mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=False),
        ):
            result = asyncio.get_event_loop().run_until_complete(plugin.get_setup_assets(org_id=1, params={}))
        assert result == {}

    def test_meta_includes_deployment_mode(self):
        """Linear plugin meta always includes deployment_mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("Linear plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=False),
        ):
            meta = plugin.meta

        assert "deployment_mode" in meta
        assert meta["deployment_mode"] == "cloud"
