"""Tests for GitHub on-prem PAT flow."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

PLUGIN_ID = "github"


def _make_plugin():
    from plugins.registry import PluginRegistry

    return PluginRegistry.get(PLUGIN_ID)


def _mock_settings(*, is_on_prem: bool):
    m = MagicMock()
    m.is_on_prem = is_on_prem
    m.DEPLOYMENT_MODE = "on_prem" if is_on_prem else "cloud"
    m.BACKEND_URL = "https://api.example.com"
    return m


class TestGitHubOnPremPAT:
    def test_connect_requires_pat_in_on_prem(self):
        """connect() raises when no PAT provided in on-prem mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=True),
        ):
            with pytest.raises((ValueError, KeyError, Exception)):
                asyncio.get_event_loop().run_until_complete(plugin.connect(org_id=1, config={}))

    def test_connect_pat_makes_github_api_call(self):
        """connect() with PAT calls GitHub /user endpoint."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"login": "octocat", "id": 123}

        with (
            patch(
                "core.config.get_settings",
                return_value=_mock_settings(is_on_prem=True),
            ),
            patch("requests.get", return_value=mock_resp),
            patch.object(plugin, "_save_secret_config", return_value=None),
        ):
            result = asyncio.get_event_loop().run_until_complete(
                plugin.connect(org_id=1, config={"pat": "ghp_testtoken"})
            )
        assert result["status"] == "connected"
        assert result.get("deployment_mode") == "on_prem"

    def test_setup_assets_returns_webhook_url_on_prem(self):
        """get_setup_assets returns a webhook_url in on-prem mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=True),
        ):
            result = asyncio.get_event_loop().run_until_complete(plugin.get_setup_assets(org_id=1, params={}))
        assert "webhook_url" in result
        assert "1" in result["webhook_url"]
        assert "api.example.com" in result["webhook_url"]

    def test_setup_assets_empty_in_cloud(self):
        """get_setup_assets returns {} in cloud mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=False),
        ):
            result = asyncio.get_event_loop().run_until_complete(plugin.get_setup_assets(org_id=1, params={}))
        assert result == {}

    def test_meta_shows_on_prem_form_flow(self):
        """meta.connect_flow should be the form flow in on-prem mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        manifest = getattr(plugin, "_manifest", None)
        if not manifest or not getattr(manifest, "connect_flows", None):
            pytest.skip("GitHub manifest has no connect_flows")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=True),
        ):
            meta = plugin.meta

        assert meta["connect_flow"]["type"] == "form"
        assert meta.get("deployment_mode") == "on_prem"

    def test_meta_shows_app_install_in_cloud(self):
        """meta.connect_flow should be app_install in cloud mode."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        manifest = getattr(plugin, "_manifest", None)
        if not manifest or not getattr(manifest, "connect_flows", None):
            pytest.skip("GitHub manifest has no connect_flows")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=False),
        ):
            meta = plugin.meta

        assert meta["connect_flow"]["type"] == "app_install"
        assert meta.get("deployment_mode") == "cloud"

    def test_meta_includes_deployment_mode(self):
        """meta always includes a deployment_mode key."""
        plugin = _make_plugin()
        if plugin is None:
            pytest.skip("GitHub plugin not registered")

        with patch(
            "core.config.get_settings",
            return_value=_mock_settings(is_on_prem=False),
        ):
            meta = plugin.meta

        assert "deployment_mode" in meta
