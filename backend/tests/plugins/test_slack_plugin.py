"""Tests for Slack plugin."""

import os
import sys
from contextlib import contextmanager

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.chat.base_chat import AutoFixRunMessage, ChatMessageType
from plugins.chat.slack.plugin import SlackPlugin


@pytest.fixture
def slack():
    return SlackPlugin()


class TestMetadata:
    def test_plugin_id(self, slack):
        assert slack.plugin_id == "slack"

    def test_category(self, slack):
        assert slack.category == PluginCategory.CHAT

    def test_capabilities(self, slack):
        expected = {
            PluginCapability.OAUTH,
            PluginCapability.WEBHOOKS,
            PluginCapability.SEND_NOTIFICATIONS,
            PluginCapability.RECEIVE_EVENTS,
            PluginCapability.READ_CONVERSATIONS,
        }
        assert slack.capabilities == expected

    def test_credential_type(self, slack):
        assert slack.credential_policy.credential_type == CredentialType.BOT_TOKEN


class TestValidateCredential:
    @pytest.mark.asyncio
    async def test_valid_token(self, slack):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": True, "user": "bot"}
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.chat.slack.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await slack.validate_credential(1, "xoxb-valid")
        assert result is True

    @pytest.mark.asyncio
    async def test_invalid_token(self, slack):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": False, "error": "invalid_auth"}
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.chat.slack.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await slack.validate_credential(1, "xoxb-bad")
        assert result is False

    @pytest.mark.asyncio
    async def test_exception_returns_false(self, slack):
        with patch("plugins.chat.slack.plugin.httpx.AsyncClient", side_effect=Exception("conn")):
            result = await slack.validate_credential(1, "tok")
        assert result is False


class TestSendMessage:
    @pytest.mark.asyncio
    async def test_with_bot_token(self, slack):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": True, "ts": "123"}
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.chat.slack.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await slack.send_message(1, "#general", "Hello", bot_token="xoxb-tok")
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_with_webhook_url(self, slack):
        mock_resp = MagicMock(status_code=200)
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with (
            patch("plugins.chat.slack.plugin.httpx.AsyncClient", return_value=mock_client),
            patch.object(slack, "get_stored_token", return_value=None),
            patch("plugins.chat.slack.plugin._get_dev_token", return_value=None),
        ):
            result = await slack.send_message(1, "#gen", "Hi", webhook_url="https://hooks.slack.com/x")
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_no_credentials(self, slack):
        with (
            patch.object(slack, "get_stored_token", return_value=None),
            patch("plugins.chat.slack.plugin._get_dev_token", return_value=None),
        ):
            result = await slack.send_message(1, "#gen", "Hi")
        assert result["ok"] is False
        assert "No bot_token" in result["error"]


class TestHandleWebhook:
    @pytest.mark.asyncio
    async def test_url_verification(self, slack):
        payload = {"type": "url_verification", "challenge": "abc123"}
        result = await slack.handle_webhook(1, payload, {})
        assert result["challenge"] == "abc123"
        assert result["_skip_persist"] is True

    @pytest.mark.asyncio
    async def test_event_processing(self, slack):
        payload = {"event": {"type": "message", "text": "hello"}}
        result = await slack.handle_webhook(1, payload, {})
        assert result["status"] == "processed"
        assert result["event_type"] == "message"
        assert "_skip_persist" not in result


class TestNotificationChannelResolution:
    """UI-configured channel must override SLACK_DEV_CHANNEL."""

    def test_db_notification_channel_wins_over_env(self, slack):
        mock_row = MagicMock()
        mock_row.config = {"notification_channel": "C_FROM_UI_AUTOFIX"}

        repo_inst = MagicMock()
        repo_inst.get_for_org.return_value = mock_row

        @contextmanager
        def fake_get_db_session():
            yield MagicMock()

        with (
            patch("database.db.get_db_session", fake_get_db_session),
            patch(
                "database.repositories.plugin_repo.PluginConfigRepository",
                return_value=repo_inst,
            ),
            patch(
                "plugins.chat.slack.plugin._dev_channel",
                return_value="C_FROM_ENV_ONLY",
            ),
        ):
            ch = slack._get_notification_channel(42)
        assert ch == "C_FROM_UI_AUTOFIX"

    def test_env_fallback_when_db_has_no_channel(self, slack):
        repo_inst = MagicMock()
        repo_inst.get_for_org.return_value = MagicMock(config={})

        @contextmanager
        def fake_get_db_session():
            yield MagicMock()

        with (
            patch("database.db.get_db_session", fake_get_db_session),
            patch(
                "database.repositories.plugin_repo.PluginConfigRepository",
                return_value=repo_inst,
            ),
            patch("plugins.chat.slack.plugin._dev_channel", return_value="C_ENV_FALLBACK"),
        ):
            ch = slack._get_notification_channel(1)
        assert ch == "C_ENV_FALLBACK"


class TestFmtAutofixRun:
    """Unit tests for SlackPlugin._fmt_autofix_run Block Kit output."""

    def _make_msg(self, **kwargs) -> AutoFixRunMessage:
        defaults = dict(
            title="Security scan",
            project_id=7,
            total_findings=5,
            tier_1=2,
            tier_2=2,
            tier_3=1,
            pull_requests_opened=2,
        )
        defaults.update(kwargs)
        return AutoFixRunMessage(**defaults)

    def test_format_message_dispatches_to_autofix_run(self, slack):
        msg = self._make_msg()
        payload = slack.format_message(msg)
        assert isinstance(payload, dict)
        assert payload.get("text")
        assert isinstance(payload.get("blocks"), list)
        assert len(payload["blocks"]) > 0

    def test_header_contains_wrench_emoji_and_title(self, slack):
        msg = self._make_msg(title="My scan")
        payload = slack.format_message(msg)
        header = payload["blocks"][0]
        assert header["type"] == "header"
        header_text = header["text"]["text"]
        assert "\U0001f527" in header_text
        assert "My scan" in header_text

    def test_header_already_starts_with_autofix(self, slack):
        msg = self._make_msg(title="AutoFix: test run")
        payload = slack.format_message(msg)
        header_text = payload["blocks"][0]["text"]["text"]
        assert "AutoFix: test run" in header_text
        assert "AutoFix: AutoFix:" not in header_text

    def test_stats_section_contains_tier_counts(self, slack):
        msg = self._make_msg(tier_1=3, tier_2=1, tier_3=2)
        payload = slack.format_message(msg)
        all_text = " ".join(f.get("text", "") for block in payload["blocks"] for f in (block.get("fields") or []))
        assert "T1: 3" in all_text
        assert "T2: 1" in all_text
        assert "T3: 2" in all_text

    def test_stats_section_contains_prs_opened(self, slack):
        msg = self._make_msg(pull_requests_opened=4)
        payload = slack.format_message(msg)
        all_text = " ".join(f.get("text", "") for block in payload["blocks"] for f in (block.get("fields") or []))
        assert "4" in all_text

    def test_tier2_pending_shown_when_nonzero(self, slack):
        msg = self._make_msg(tier2_pending_count=3)
        payload = slack.format_message(msg)
        all_text = " ".join(f.get("text", "") for block in payload["blocks"] for f in (block.get("fields") or []))
        assert "3" in all_text
        assert "pending" in all_text.lower()

    def test_tier2_pending_omitted_when_zero(self, slack):
        msg = self._make_msg(tier2_pending_count=0)
        payload = slack.format_message(msg)
        all_text = " ".join(f.get("text", "") for block in payload["blocks"] for f in (block.get("fields") or []))
        assert "pending review" not in all_text

    def test_pr_buttons_present_when_urls_given(self, slack):
        msg = self._make_msg(
            pull_request_urls=[
                "https://github.com/org/repo/pull/1",
                "https://github.com/org/repo/pull/2",
            ]
        )
        payload = slack.format_message(msg)
        actions_blocks = [b for b in payload["blocks"] if b["type"] == "actions"]
        assert len(actions_blocks) == 1
        elements = actions_blocks[0]["elements"]
        assert len(elements) == 2
        assert elements[0].get("style") == "primary"
        assert elements[0]["url"] == "https://github.com/org/repo/pull/1"

    def test_max_5_pr_buttons(self, slack):
        msg = self._make_msg(pull_request_urls=[f"https://github.com/org/repo/pull/{i}" for i in range(8)])
        payload = slack.format_message(msg)
        actions_blocks = [b for b in payload["blocks"] if b["type"] == "actions"]
        assert len(actions_blocks[0]["elements"]) == 5

    def test_no_pr_buttons_when_urls_empty(self, slack):
        msg = self._make_msg(pull_request_urls=[])
        payload = slack.format_message(msg)
        actions_blocks = [b for b in payload["blocks"] if b["type"] == "actions"]
        assert len(actions_blocks) == 0

    def test_change_items_section_present_when_non_empty(self, slack):
        items = [
            {
                "finding_id": "f1",
                "title": "SQL injection",
                "tier": "TIER_1",
                "file": "app/db.py",
                "pattern_id": "sql",
                "diff_stats": "+2 / -0 lines",
                "pr_url": "",
            },
        ]
        msg = self._make_msg(change_items=items)
        payload = slack.format_message(msg)
        section_texts = [b["text"]["text"] for b in payload["blocks"] if b["type"] == "section" and b.get("text")]
        combined = " ".join(section_texts)
        assert "SQL injection" in combined
        assert "Changes" in combined

    def test_change_items_section_absent_when_empty(self, slack):
        msg = self._make_msg(change_items=[])
        payload = slack.format_message(msg)
        section_texts = [b["text"]["text"] for b in payload["blocks"] if b["type"] == "section" and b.get("text")]
        combined = " ".join(section_texts)
        assert "Changes" not in combined

    def test_footer_uses_custom_footer(self, slack):
        msg = self._make_msg(footer="My Team AutoFix")
        payload = slack.format_message(msg)
        context_blocks = [b for b in payload["blocks"] if b["type"] == "context"]
        assert len(context_blocks) == 1
        assert "My Team AutoFix" in context_blocks[0]["elements"][0]["text"]

    def test_footer_defaults_to_cognitivtrust_autofix(self, slack):
        msg = self._make_msg()
        payload = slack.format_message(msg)
        context_blocks = [b for b in payload["blocks"] if b["type"] == "context"]
        assert "CognitivTrust AutoFix" in context_blocks[0]["elements"][0]["text"]

    def test_fallback_text_contains_project_id(self, slack):
        msg = self._make_msg(project_id=99)
        payload = slack.format_message(msg)
        assert "99" in payload["text"]

    def test_body_section_present_when_non_empty(self, slack):
        msg = self._make_msg(body="Processed 5 findings; 2 PRs opened.")
        payload = slack.format_message(msg)
        section_texts = [b["text"]["text"] for b in payload["blocks"] if b["type"] == "section" and b.get("text")]
        assert any("Processed 5" in t for t in section_texts)

    def test_body_section_absent_when_empty(self, slack):
        msg = self._make_msg(body="")
        payload = slack.format_message(msg)
        section_texts = [
            b.get("text", {}).get("text", "") for b in payload["blocks"] if b["type"] == "section" and b.get("text")
        ]
        assert all("Processed" not in t for t in section_texts)
