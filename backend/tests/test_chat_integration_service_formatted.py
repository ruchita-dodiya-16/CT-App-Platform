"""Tests for ChatIntegrationService formatted messaging methods.

Covers:
- send_formatted / notify_formatted delegation
- notify_pr_event, notify_security_alert, notify_deployment, notify_simple
- Correct ChatMessage construction from kwargs
- No-integration-configured fallback
- BaseChatPlugin.send_formatted / notify_formatted convenience methods
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.chat.base_chat import (
    ChatMessage,
    ChatMessageType,
    DeploymentMessage,
    PREventMessage,
    SecurityAlertMessage,
)
from services.chat_integration_service import ChatIntegrationService


def _make_mock_plugin():
    """Build a mock chat plugin with format_message and transport mocks."""
    plugin = MagicMock()
    plugin.format_message.return_value = {
        "text": "formatted fallback",
        "blocks": [{"type": "header", "text": {"type": "plain_text", "text": "Mock"}}],
    }
    plugin.send_message = AsyncMock(return_value={"ok": True, "ts": "123.456"})
    plugin.send_notification = AsyncMock(return_value={"ok": True, "ts": "789.012"})
    plugin.send_formatted = AsyncMock(return_value={"ok": True, "ts": "111.222"})
    plugin.notify_formatted = AsyncMock(return_value={"ok": True, "ts": "333.444"})
    return plugin


def _patch_get_chat_plugin(plugin):
    return patch.object(ChatIntegrationService, "get_chat_plugin", return_value=plugin)


# ── send_formatted ────────────────────────────────────────────────────


class TestSendFormatted:
    @pytest.mark.asyncio
    async def test_delegates_to_plugin_send_formatted(self):
        plugin = _make_mock_plugin()
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Hello")
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.send_formatted(42, "#general", msg)
        assert result["ok"] is True
        plugin.send_formatted.assert_called_once_with(42, "#general", msg)

    @pytest.mark.asyncio
    async def test_no_plugin_returns_error(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.send_formatted(
                42,
                "#general",
                ChatMessage(kind=ChatMessageType.SIMPLE, title="X"),
            )
        assert result["ok"] is False
        assert "No chat integration" in result["error"]


# ── notify_formatted ─────────────────────────────────────────────────


class TestNotifyFormatted:
    @pytest.mark.asyncio
    async def test_delegates_to_plugin_notify_formatted(self):
        plugin = _make_mock_plugin()
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Alert")
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_formatted(42, msg)
        assert result["ok"] is True
        plugin.notify_formatted.assert_called_once_with(42, msg, channel=None)

    @pytest.mark.asyncio
    async def test_channel_override_passed(self):
        plugin = _make_mock_plugin()
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Alert")
        with _patch_get_chat_plugin(plugin):
            await ChatIntegrationService.notify_formatted(42, msg, channel="#ops")
        plugin.notify_formatted.assert_called_once_with(42, msg, channel="#ops")

    @pytest.mark.asyncio
    async def test_no_plugin_returns_error(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.notify_formatted(
                42,
                ChatMessage(kind=ChatMessageType.SIMPLE, title="X"),
            )
        assert result["ok"] is False


# ── notify_pr_event ──────────────────────────────────────────────────


class TestNotifyPREvent:
    @pytest.mark.asyncio
    async def test_builds_pr_message_and_sends(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_pr_event(
                42,
                title="Add auth",
                repo="acme/api",
                pr_number=123,
                pr_url="https://github.com/acme/api/pull/123",
                author="alice",
                status="opened",
                base_branch="main",
                head_branch="feature/auth",
                additions=50,
                deletions=10,
            )
        assert result["ok"] is True
        plugin.notify_formatted.assert_called_once()
        call_args = plugin.notify_formatted.call_args
        msg = call_args[0][1]
        assert isinstance(msg, PREventMessage)
        assert msg.title == "Add auth"
        assert msg.repo == "acme/api"
        assert msg.pr_number == 123
        assert msg.additions == 50

    @pytest.mark.asyncio
    async def test_pr_event_with_channel_override(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            await ChatIntegrationService.notify_pr_event(
                42,
                title="PR",
                channel="#pr-feed",
            )
        call_kwargs = plugin.notify_formatted.call_args[1]
        assert call_kwargs["channel"] == "#pr-feed"

    @pytest.mark.asyncio
    async def test_pr_event_no_plugin(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.notify_pr_event(42, title="PR")
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_pr_event_with_body_and_fields(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            await ChatIntegrationService.notify_pr_event(
                42,
                title="PR",
                body="Targets protected branch",
                fields={"CI": "passed"},
            )
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.body == "Targets protected branch"
        assert msg.fields == {"CI": "passed"}


# ── notify_security_alert ────────────────────────────────────────────


class TestNotifySecurityAlert:
    @pytest.mark.asyncio
    async def test_builds_alert_and_sends(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_security_alert(
                42,
                title="Secret detected",
                severity="critical",
                rule="no-secrets",
                repo="acme/api",
                user="bob",
                pr_number=99,
                verdict="blocked",
            )
        assert result["ok"] is True
        msg = plugin.notify_formatted.call_args[0][1]
        assert isinstance(msg, SecurityAlertMessage)
        assert msg.severity == "critical"
        assert msg.rule == "no-secrets"
        assert msg.verdict == "blocked"

    @pytest.mark.asyncio
    async def test_alert_no_plugin(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.notify_security_alert(
                42,
                title="Alert",
            )
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_alert_with_urls(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            await ChatIntegrationService.notify_security_alert(
                42,
                title="Alert",
                pr_url="https://github.com/pr/1",
                trace_url="https://app.example.com/trace/1",
            )
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.pr_url == "https://github.com/pr/1"
        assert msg.trace_url == "https://app.example.com/trace/1"


# ── notify_deployment ────────────────────────────────────────────────


class TestNotifyDeployment:
    @pytest.mark.asyncio
    async def test_builds_deployment_and_sends(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_deployment(
                42,
                title="backend v2.4",
                environment="production",
                version="v2.4.0",
                status="success",
                duration="3m 42s",
                deploy_url="https://deploy.example.com/789",
            )
        assert result["ok"] is True
        msg = plugin.notify_formatted.call_args[0][1]
        assert isinstance(msg, DeploymentMessage)
        assert msg.environment == "production"
        assert msg.version == "v2.4.0"
        assert msg.duration == "3m 42s"

    @pytest.mark.asyncio
    async def test_deployment_no_plugin(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.notify_deployment(
                42,
                title="Deploy",
            )
        assert result["ok"] is False


# ── notify_simple ────────────────────────────────────────────────────


class TestNotifySimple:
    @pytest.mark.asyncio
    async def test_builds_simple_and_sends(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_simple(
                42,
                title="Weekly Summary",
                body="Everything is fine",
                fields={"PRs": "12"},
                actions=[{"label": "View", "url": "https://example.com"}],
                footer="CognitivTrust",
            )
        assert result["ok"] is True
        msg = plugin.notify_formatted.call_args[0][1]
        assert isinstance(msg, ChatMessage)
        assert msg.kind == ChatMessageType.SIMPLE
        assert msg.title == "Weekly Summary"
        assert msg.body == "Everything is fine"
        assert msg.fields == {"PRs": "12"}
        assert msg.footer == "CognitivTrust"

    @pytest.mark.asyncio
    async def test_simple_no_plugin(self):
        with _patch_get_chat_plugin(None):
            result = await ChatIntegrationService.notify_simple(42, title="Hi")
        assert result["ok"] is False

    @pytest.mark.asyncio
    async def test_simple_minimal(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.notify_simple(42, title="Ping")
        assert result["ok"] is True
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.title == "Ping"
        assert msg.body == ""
        assert msg.fields == {}


# ── BaseChatPlugin send_formatted / notify_formatted ─────────────────


class TestBaseChatPluginConvenience:
    """Test the concrete convenience methods on BaseChatPlugin via the Slack impl."""

    @pytest.mark.asyncio
    async def test_send_formatted_calls_format_then_send(self):
        from plugins.chat.slack.plugin import SlackPlugin

        plugin = SlackPlugin()
        plugin.send_message = AsyncMock(return_value={"ok": True})

        msg = PREventMessage(
            title="PR test",
            repo="acme/api",
            pr_number=1,
            status="opened",
        )
        result = await plugin.send_formatted(42, "#test", msg)
        assert result["ok"] is True

        call_kwargs = plugin.send_message.call_args
        assert call_kwargs[0][0] == 42
        assert call_kwargs[0][1] == "#test"
        assert "PR" in call_kwargs[0][2] or "PR" in str(call_kwargs)
        assert call_kwargs[1].get("blocks") is not None

    @pytest.mark.asyncio
    async def test_notify_formatted_calls_format_then_notify(self):
        from plugins.chat.slack.plugin import SlackPlugin

        plugin = SlackPlugin()
        plugin.send_notification = AsyncMock(return_value={"ok": True})

        msg = SecurityAlertMessage(
            title="Alert test",
            severity="high",
        )
        result = await plugin.notify_formatted(42, msg, channel="#alerts")
        assert result["ok"] is True

        call_kwargs = plugin.send_notification.call_args
        assert call_kwargs[0][0] == 42
        assert call_kwargs[1].get("channel") == "#alerts"
        assert call_kwargs[1].get("blocks") is not None

    @pytest.mark.asyncio
    async def test_send_formatted_passes_thread_ts(self):
        from plugins.chat.slack.plugin import SlackPlugin

        plugin = SlackPlugin()
        plugin.send_message = AsyncMock(return_value={"ok": True})

        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Threaded",
            thread_ts="1234567890.123456",
        )
        await plugin.send_formatted(42, "#ch", msg)
        assert plugin.send_message.call_args[1]["thread_ts"] == "1234567890.123456"


# ── Raw messaging (unchanged behavior) ──────────────────────────────


class TestRawMessagingUnchanged:
    @pytest.mark.asyncio
    async def test_send_message_still_works(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.send_message(
                42,
                "#general",
                "hello",
            )
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_send_notification_still_works(self):
        plugin = _make_mock_plugin()
        with _patch_get_chat_plugin(plugin):
            result = await ChatIntegrationService.send_notification(
                42,
                "alert text",
            )
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_list_channels_still_works(self):
        plugin = MagicMock()
        plugin.list_channels = AsyncMock(return_value=[{"id": "C1", "name": "general"}])
        with _patch_get_chat_plugin(plugin):
            channels = await ChatIntegrationService.list_channels(42)
        assert len(channels) == 1
        assert channels[0]["name"] == "general"
