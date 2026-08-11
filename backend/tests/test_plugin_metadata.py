"""Tests for plugin metadata enrichment — icon_url, color, description."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestPluginMeta:
    def test_github_plugin_has_metadata(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        p = GitHubPlugin()
        meta = p.meta
        assert meta["id"] == "github"
        assert meta["name"] == "GitHub"
        assert "icon_url" in meta
        assert "color" in meta
        assert "description" in meta
        assert meta["icon_url"]  # non-empty

    def test_azure_devops_plugin_has_metadata(self):
        from plugins.version_control.azure_devops.plugin import AzureDevOpsPlugin

        p = AzureDevOpsPlugin()
        meta = p.meta
        assert "icon_url" in meta
        assert meta["color"] == "#0078D7"

    def test_cursor_plugin_has_metadata(self):
        from plugins.ide.cursor.plugin import CursorPlugin

        p = CursorPlugin()
        meta = p.meta
        assert "icon_url" in meta
        assert "description" in meta

    def test_claude_code_plugin_has_metadata(self):
        from plugins.ide.claude_code.plugin import ClaudeCodePlugin

        p = ClaudeCodePlugin()
        meta = p.meta
        assert "icon_url" in meta
        assert meta["color"] == "#D97706"

    def test_slack_plugin_has_metadata(self):
        from plugins.chat.slack.plugin import SlackPlugin

        p = SlackPlugin()
        meta = p.meta
        assert "icon_url" in meta
        assert meta["color"] == "#4A154B"

    def test_jira_plugin_has_metadata(self):
        from plugins.ticket_orchestration.jira.plugin import JiraPlugin

        p = JiraPlugin()
        meta = p.meta
        assert "icon_url" in meta
        assert meta["color"] == "#0052CC"

    def test_meta_without_optional_fields(self):
        """BasePlugin with no icon_url/color/description should not include them."""
        from plugins.base import BasePlugin, CredentialPolicy
        from plugins.categories import CredentialType, PluginCapability, PluginCategory

        class MinimalPlugin(BasePlugin):
            plugin_id = "test"
            display_name = "Test"
            category = PluginCategory.VERSION_CONTROL
            capabilities = {PluginCapability.OAUTH}
            credential_policy = CredentialPolicy(credential_type=CredentialType.OAUTH)

            async def connect(self, org_id, config, *, user=None):
                return {}

            async def disconnect(self, org_id):
                return {}

            async def health_check(self, org_id, credentials):
                return True

        p = MinimalPlugin()
        meta = p.meta
        assert "icon_url" not in meta
        assert "color" not in meta
        assert "description" not in meta
