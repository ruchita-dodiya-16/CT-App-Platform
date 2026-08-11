"""Tests for Slack and Jira plugins."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from plugins.ticket_orchestration.jira.plugin import JiraPlugin

from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.chat.slack.plugin import SlackPlugin


class TestSlackPlugin:
    def test_meta(self):
        p = SlackPlugin()
        assert p.plugin_id == "slack"
        assert p.category == PluginCategory.CHAT
        assert p.supports(PluginCapability.SEND_NOTIFICATIONS)
        assert p.credential_policy.credential_type == CredentialType.BOT_TOKEN

    @pytest.mark.asyncio
    async def test_webhook_url_verification(self):
        p = SlackPlugin()
        result = await p.handle_webhook(
            1,
            {"type": "url_verification", "challenge": "abc123"},
            {},
        )
        assert result["challenge"] == "abc123"

    @pytest.mark.asyncio
    async def test_webhook_event(self):
        p = SlackPlugin()
        result = await p.handle_webhook(
            1,
            {"event": {"type": "message", "text": "hello"}},
            {},
        )
        assert result["event_type"] == "message"

    @pytest.mark.asyncio
    async def test_send_no_creds(self):
        p = SlackPlugin()
        with patch.object(p, "get_stored_token", return_value=None):
            result = await p.send_message(1, "general", "test")
        assert result.get("ok") is False


class TestJiraPlugin:
    def test_meta(self):
        p = JiraPlugin()
        assert p.plugin_id == "jira"
        assert p.category == PluginCategory.TICKET_ORCHESTRATION
        assert p.supports(PluginCapability.CREATE_TICKETS)

    @pytest.mark.asyncio
    async def test_create_ticket_raises_when_not_connected(self):
        """create_ticket is implemented and raises RuntimeError when plugin not connected."""
        p = JiraPlugin()
        with patch.object(p, "_get_plugin_config", return_value=None):
            with pytest.raises(RuntimeError, match="Jira not connected"):
                await p.create_ticket(1, "PROJ", "Fix bug")

    @pytest.mark.asyncio
    async def test_connect_cloud_with_access_token(self):
        """connect() accepts pre-exchanged access_token and calls persist_connection."""
        p = JiraPlugin()
        mock_resources = [{"id": "cloud-123", "name": "My Site", "url": "https://mysite.atlassian.net"}]
        mock_myself = {"accountId": "acc1", "displayName": "Admin", "emailAddress": "admin@example.com"}
        mock_wh_resp = {"webhookRegistrationResult": []}

        with (
            patch(
                "plugins.ticket_orchestration.jira.plugin._get_accessible_resources",
                new=AsyncMock(return_value=mock_resources),
            ),
            patch.object(
                p,
                "persist_connection",
                return_value={"id": 1, "plugin_id": "jira", "status": "connected", "integration_identifier": "My Site"},
            ),
            patch("plugins.ticket_orchestration.jira.plugin._JiraApiClient") as MockClient,
        ):
            mock_api = AsyncMock()
            mock_api.get_myself = AsyncMock(return_value=mock_myself)
            mock_api.register_cloud_webhook = AsyncMock(return_value=mock_wh_resp)
            MockClient.return_value = mock_api

            result = await p.connect(
                1,
                {
                    "deployment_type": "cloud",
                    "access_token": "tok_abc",
                    "refresh_token": "ref_abc",
                },
            )

        assert result["status"] == "connected"
        assert result["deployment_type"] == "cloud"
