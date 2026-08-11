"""Tests for the plugin base classes, categories, and registry."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from plugins.base import BasePlugin, CredentialPolicy, CredentialResult
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.registry import PluginRegistry


class DummyPlugin(BasePlugin):
    plugin_id = "dummy"
    display_name = "Dummy Plugin"
    category = PluginCategory.CHAT
    capabilities = {PluginCapability.SEND_NOTIFICATIONS, PluginCapability.WEBHOOKS}
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.API_KEY,
        supports_refresh=False,
    )

    async def connect(self, org_id, config):
        return {"status": "connected"}

    async def disconnect(self, org_id):
        pass

    async def health_check(self, org_id):
        return {"healthy": True}


class TestCredentialPolicy:
    def test_defaults(self):
        cp = CredentialPolicy(credential_type=CredentialType.OAUTH)
        assert cp.supports_refresh is False
        assert cp.ttl_seconds is None
        assert cp.refresh_threshold_pct == 0.15
        assert cp.validate_interval == 3600


class TestBasePlugin:
    def test_supports(self):
        p = DummyPlugin()
        assert p.supports(PluginCapability.SEND_NOTIFICATIONS)
        assert not p.supports(PluginCapability.FETCH_REPOS)

    def test_meta(self):
        p = DummyPlugin()
        m = p.meta
        assert m["id"] == "dummy"
        assert m["category"] == "chat"
        assert "send_notifications" in m["capabilities"]
        assert m["credential_type"] == "api_key"
        assert m["supports_refresh"] is False


class TestPluginRegistry:
    def setup_method(self):
        PluginRegistry.clear()

    def test_register_and_get(self):
        p = DummyPlugin()
        PluginRegistry.register(p)
        assert PluginRegistry.get("dummy") is p

    def test_list_all(self):
        p = DummyPlugin()
        PluginRegistry.register(p)
        assert len(PluginRegistry.list_all()) == 1

    def test_list_by_category(self):
        p = DummyPlugin()
        PluginRegistry.register(p)
        assert len(PluginRegistry.list_by_category(PluginCategory.CHAT)) == 1
        assert len(PluginRegistry.list_by_category(PluginCategory.IDE)) == 0

    def test_list_with_capability(self):
        p = DummyPlugin()
        PluginRegistry.register(p)
        assert len(PluginRegistry.list_with_capability(PluginCapability.SEND_NOTIFICATIONS)) == 1
        assert len(PluginRegistry.list_with_capability(PluginCapability.CLONE_REPO)) == 0

    def test_clear(self):
        PluginRegistry.register(DummyPlugin())
        PluginRegistry.clear()
        assert PluginRegistry.list_all() == []

    def test_discover_and_register(self):
        PluginRegistry.discover_and_register()
        all_plugins = PluginRegistry.list_all()
        ids = {p.plugin_id for p in all_plugins}
        assert "github" in ids
        assert "azure_devops" in ids
        assert "cursor" in ids
        assert "claude_code" in ids
        assert "slack" in ids
        assert "jira" in ids


class TestCredentialResult:
    def test_valid(self):
        cr = CredentialResult(valid=True, access_token="tok123")
        assert cr.valid
        assert cr.access_token == "tok123"

    def test_error(self):
        cr = CredentialResult(valid=False, error="expired")
        assert not cr.valid
        assert cr.error == "expired"
