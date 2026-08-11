"""Tests for ChatIntegrationService.notify_autofix_run.

Covers:
- Correct AutoFixRunMessage construction from kwargs
- Channel override passed through to notify_formatted
- No-integration-configured fallback
- Future-plugin compatibility: any plugin that handles AUTOFIX_RUN can receive it
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.chat.base_chat import AutoFixRunMessage, ChatMessageType
from services.chat_integration_service import ChatIntegrationService


def _make_mock_plugin():
    plugin = MagicMock()
    plugin.format_message.return_value = {
        "text": "autofix fallback",
        "blocks": [],
    }
    plugin.notify_formatted = AsyncMock(return_value={"ok": True, "ts": "111.222"})
    return plugin


def _patch_plugin(plugin):
    return patch.object(ChatIntegrationService, "get_chat_plugin", return_value=plugin)


# ── notify_autofix_run ────────────────────────────────────────────────────────


class TestNotifyAutofixRun:
    @pytest.mark.asyncio
    async def test_builds_autofix_run_message_and_sends(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            result = await ChatIntegrationService.notify_autofix_run(
                42,
                title="Project scan",
                project_id=7,
                total_findings=10,
                tier_1=4,
                tier_2=3,
                tier_3=3,
                pull_requests_opened=2,
                pull_request_urls=["https://github.com/org/repo/pull/1"],
                tier2_pending_count=1,
                body="10 findings processed.",
                change_items=[
                    {
                        "finding_id": "f1",
                        "title": "SQL injection",
                        "tier": "TIER_1",
                        "file": "app/db.py",
                        "pattern_id": "sql",
                        "diff_stats": "+3 / -1 lines",
                        "pr_url": "https://github.com/org/repo/pull/1",
                    }
                ],
            )
        assert result["ok"] is True
        plugin.notify_formatted.assert_called_once()
        msg = plugin.notify_formatted.call_args[0][1]
        assert isinstance(msg, AutoFixRunMessage)
        assert msg.kind == ChatMessageType.AUTOFIX_RUN
        assert msg.title == "Project scan"
        assert msg.project_id == 7
        assert msg.total_findings == 10
        assert msg.tier_1 == 4
        assert msg.tier_2 == 3
        assert msg.tier_3 == 3
        assert msg.pull_requests_opened == 2
        assert msg.pull_request_urls == ["https://github.com/org/repo/pull/1"]
        assert msg.tier2_pending_count == 1
        assert msg.body == "10 findings processed."
        assert len(msg.change_items) == 1

    @pytest.mark.asyncio
    async def test_channel_override_passed_through(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            await ChatIntegrationService.notify_autofix_run(
                42,
                title="Test",
                channel="#security",
            )
        call_kwargs = plugin.notify_formatted.call_args[1]
        assert call_kwargs["channel"] == "#security"

    @pytest.mark.asyncio
    async def test_no_plugin_returns_error(self):
        with _patch_plugin(None):
            result = await ChatIntegrationService.notify_autofix_run(
                42,
                title="Test",
            )
        assert result["ok"] is False
        assert "No chat integration" in result["error"]

    @pytest.mark.asyncio
    async def test_defaults_are_zero_and_empty(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            await ChatIntegrationService.notify_autofix_run(42, title="Minimal")
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.total_findings == 0
        assert msg.tier_1 == 0
        assert msg.tier_2 == 0
        assert msg.tier_3 == 0
        assert msg.pull_requests_opened == 0
        assert msg.pull_request_urls == []
        assert msg.change_items == []
        assert msg.tier2_pending_count == 0
        assert msg.body == ""

    @pytest.mark.asyncio
    async def test_pull_request_urls_none_becomes_empty_list(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            await ChatIntegrationService.notify_autofix_run(42, title="Test", pull_request_urls=None)
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.pull_request_urls == []

    @pytest.mark.asyncio
    async def test_change_items_none_becomes_empty_list(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            await ChatIntegrationService.notify_autofix_run(42, title="Test", change_items=None)
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.change_items == []

    @pytest.mark.asyncio
    async def test_accepts_rich_autofix_notification_fields_as_extra_fields(self):
        plugin = _make_mock_plugin()
        with _patch_plugin(plugin):
            await ChatIntegrationService.notify_autofix_run(
                42,
                title="Rich AutoFix",
                project_name="Brain Payment AutoFix E2E",
                status="completed",
                run_id="run-123",
                generated_at="2026-06-10 07:40 UTC",
                tier1_items=[{"finding_id": "f1"}],
                unexpected_future_field="kept",
            )
        msg = plugin.notify_formatted.call_args[0][1]
        assert msg.fields["Project"] == "Brain Payment AutoFix E2E"
        assert msg.fields["Status"] == "completed"
        assert msg.fields["Run ID"] == "run-123"
        assert msg.fields["Generated at"] == "2026-06-10 07:40 UTC"
        assert msg.fields["Unexpected Future Field"] == "kept"


# ── Future-plugin compatibility ───────────────────────────────────────────────


class MockFuturePlugin:
    """Minimal mock plugin that handles AUTOFIX_RUN — simulates a Teams or Discord plugin."""

    def format_message(self, msg):
        if msg.kind == ChatMessageType.AUTOFIX_RUN:
            return {
                "text": f"AutoFix completed: {msg.title}",
                "cards": [
                    {"type": "AdaptiveCard", "body": [{"type": "TextBlock", "text": f"{msg.total_findings} findings"}]}
                ],
            }
        return {"text": msg.title}

    async def notify_formatted(self, org_id, msg, *, channel=None):
        payload = self.format_message(msg)
        return {"ok": True, "payload": payload}


class TestFuturePluginCompatibility:
    @pytest.mark.asyncio
    async def test_future_plugin_receives_autofix_run_message(self):
        """Any plugin implementing format_message for AUTOFIX_RUN receives the structured payload."""
        future_plugin = MockFuturePlugin()
        with patch.object(ChatIntegrationService, "get_chat_plugin", return_value=future_plugin):
            result = await ChatIntegrationService.notify_autofix_run(
                99,
                title="Security scan",
                project_id=5,
                total_findings=3,
            )
        assert result["ok"] is True
        payload = result["payload"]
        assert "AutoFix completed: Security scan" in payload["text"]
        assert payload["cards"][0]["body"][0]["text"] == "3 findings"
