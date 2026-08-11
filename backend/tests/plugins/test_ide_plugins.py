"""Tests for IDE plugins (Cursor and Claude Code)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ide.claude_code.plugin import DEFAULT_CLAUDE_HOOKS, ClaudeCodePlugin
from plugins.ide.cursor.plugin import DEFAULT_CURSOR_HOOKS, CursorPlugin


@pytest.fixture
def cursor():
    return CursorPlugin()


@pytest.fixture
def claude():
    return ClaudeCodePlugin()


class TestCursorMetadata:
    def test_plugin_id(self, cursor):
        assert cursor.plugin_id == "cursor"

    def test_category(self, cursor):
        assert cursor.category == PluginCategory.IDE

    def test_capabilities(self, cursor):
        expected = {
            PluginCapability.SEND_INSTRUCTIONS,
            PluginCapability.RECEIVE_INSTRUCTIONS,
            PluginCapability.RECEIVE_EVENTS,
        }
        assert cursor.capabilities == expected

    def test_credential_type(self, cursor):
        assert cursor.credential_policy.credential_type == CredentialType.API_KEY

    def test_supports_refresh(self, cursor):
        assert cursor.credential_policy.supports_refresh is True


class TestCursorHookConfig:
    def test_returns_default_hooks(self, cursor):
        config = cursor.get_default_hook_config()
        assert config == DEFAULT_CURSOR_HOOKS

    def test_returns_copy(self, cursor):
        c1 = cursor.get_default_hook_config()
        c2 = cursor.get_default_hook_config()
        assert c1 is not c2

    def test_expected_events(self, cursor):
        config = cursor.get_default_hook_config()
        for event in ("beforeShellExecution", "afterFileEdit", "stop"):
            assert config[event] is True

    def test_token_expiry(self, cursor):
        assert cursor.get_token_expiry_minutes() == 43200.0


class TestClaudeCodeMetadata:
    def test_plugin_id(self, claude):
        assert claude.plugin_id == "claude_code"

    def test_category(self, claude):
        assert claude.category == PluginCategory.IDE

    def test_capabilities(self, claude):
        expected = {
            PluginCapability.SEND_INSTRUCTIONS,
            PluginCapability.RECEIVE_INSTRUCTIONS,
            PluginCapability.RECEIVE_EVENTS,
        }
        assert claude.capabilities == expected

    def test_no_refresh(self, claude):
        assert claude.credential_policy.supports_refresh is False

    def test_long_ttl(self, claude):
        assert claude.credential_policy.ttl_seconds == 2_592_000


class TestClaudeCodeHookConfig:
    def test_returns_default_hooks(self, claude):
        config = claude.get_default_hook_config()
        assert config == DEFAULT_CLAUDE_HOOKS

    def test_returns_copy(self, claude):
        c1 = claude.get_default_hook_config()
        c2 = claude.get_default_hook_config()
        assert c1 is not c2

    def test_expected_events(self, claude):
        config = claude.get_default_hook_config()
        for event in ("PreToolUse", "PostToolUse", "Stop", "SessionStart"):
            assert config[event] is True

    def test_token_expiry(self, claude):
        assert claude.get_token_expiry_minutes() == 43200.0


class TestLifecycle:
    @pytest.mark.asyncio
    async def test_cursor_connect(self, cursor):
        from unittest.mock import MagicMock

        cursor.persist_connection = MagicMock(return_value={})
        result = await cursor.connect(1, {})
        assert result["status"] == "connected"
        assert result["plugin_id"] == "cursor"

    @pytest.mark.asyncio
    async def test_claude_health_check(self, claude):
        from unittest.mock import MagicMock

        claude.get_connection_status = MagicMock(return_value={"connected": True})
        result = await claude.health_check(1)
        assert result == {"healthy": True, "plugin_id": "claude_code"}
