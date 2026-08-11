"""Tests for plugin registry."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import MagicMock, patch

import pytest

from plugins.base import BasePlugin
from plugins.categories import PluginCapability, PluginCategory
from plugins.registry import PluginRegistry


@pytest.fixture(autouse=True)
def clean_registry():
    PluginRegistry.clear()
    yield
    PluginRegistry.clear()


def _make_plugin(pid="test", category=PluginCategory.IDE, caps=None):
    p = MagicMock(spec=BasePlugin)
    p.plugin_id = pid
    p.category = category
    p.capabilities = caps or set()
    p.supports = lambda cap: cap in p.capabilities
    return p


class TestRegisterAndGet:
    def test_register_and_get(self):
        p = _make_plugin("myplugin")
        PluginRegistry.register(p)
        assert PluginRegistry.get("myplugin") is p

    def test_get_not_found(self):
        assert PluginRegistry.get("nonexistent") is None

    def test_overwrite_warning(self):
        p1 = _make_plugin("dup")
        p2 = _make_plugin("dup")
        PluginRegistry.register(p1)
        PluginRegistry.register(p2)
        assert PluginRegistry.get("dup") is p2


class TestListPlugins:
    def test_list_all(self):
        PluginRegistry.register(_make_plugin("a"))
        PluginRegistry.register(_make_plugin("b"))
        assert len(PluginRegistry.list_all()) == 2

    def test_list_by_category(self):
        PluginRegistry.register(_make_plugin("gh", PluginCategory.VERSION_CONTROL))
        PluginRegistry.register(_make_plugin("cur", PluginCategory.IDE))
        vcs = PluginRegistry.list_by_category(PluginCategory.VERSION_CONTROL)
        assert len(vcs) == 1
        assert vcs[0].plugin_id == "gh"

    def test_list_with_capability(self):
        p = _make_plugin("a", caps={PluginCapability.WEBHOOKS})
        PluginRegistry.register(p)
        PluginRegistry.register(_make_plugin("b", caps=set()))
        result = PluginRegistry.list_with_capability(PluginCapability.WEBHOOKS)
        assert len(result) == 1
        assert result[0].plugin_id == "a"


class TestDiscoverAndRegister:
    @patch("plugins.registry.importlib.import_module")
    @patch("plugins.registry.pkgutil.iter_modules")
    def test_discover_registers_plugins(self, mock_iter, mock_import):
        cat_info = MagicMock(ispkg=True)
        cat_info.name = "version_control"
        provider_info = MagicMock(ispkg=True)
        provider_info.name = "github"

        plugins_pkg = MagicMock()
        plugins_pkg.__path__ = ["/fake/plugins"]

        cat_mod = MagicMock()
        cat_mod.__path__ = ["/fake/plugins/version_control"]

        plugin_mod = MagicMock()
        fake_plugin = _make_plugin("github", PluginCategory.VERSION_CONTROL)
        plugin_mod.plugin = fake_plugin

        def import_side_effect(fqn):
            if fqn == "plugins":
                return plugins_pkg
            if fqn == "plugins.version_control":
                return cat_mod
            if fqn == "plugins.version_control.github.plugin":
                return plugin_mod
            raise ImportError(fqn)

        mock_import.side_effect = import_side_effect
        mock_iter.side_effect = [[cat_info], [provider_info]]

        PluginRegistry.discover_and_register()

        assert PluginRegistry.get("github") is fake_plugin
