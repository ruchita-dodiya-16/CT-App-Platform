"""Claude Code IDE plugin."""

from __future__ import annotations

from typing import Any, Dict, Set

from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ide.base_ide import BaseIDEPlugin

DEFAULT_CLAUDE_HOOKS = {
    "PreToolUse": True,
    "PostToolUse": True,
    "PostToolUseFailure": True,
    "UserPromptSubmit": True,
    "Stop": True,
    "SessionStart": True,
    "SessionEnd": True,
}


class ClaudeCodePlugin(BaseIDEPlugin):
    plugin_id = "claude_code"
    display_name = "Claude Code"
    category = PluginCategory.IDE
    # Query string busts browser cache when the SVG asset is updated in place.
    icon_url = "/static/plugin-icons/claude_code.svg?v=2"
    color = "#D97706"
    description = "Anthropic Claude Code CLI with hook-based governance"
    capabilities: Set[PluginCapability] = {
        PluginCapability.SEND_INSTRUCTIONS,
        PluginCapability.RECEIVE_INSTRUCTIONS,
        PluginCapability.RECEIVE_EVENTS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.API_KEY,
        supports_refresh=False,
        ttl_seconds=2_592_000,
    )
    config_schema: Dict[str, Any] = {}

    def get_default_hook_config(self) -> Dict[str, bool]:
        return dict(DEFAULT_CLAUDE_HOOKS)

    def get_token_expiry_minutes(self) -> float:
        return 43200.0

    async def connect(self, org_id: int, config: dict, *, user: dict | None = None) -> dict:
        db_result = self.persist_connection(
            org_id,
            integration_identifier=f"claude-code-{org_id}",
            config=config,
            connected_by=user["id"] if user else None,
        )
        return {"status": "connected", "plugin_id": self.plugin_id, **db_result}

    async def disconnect(self, org_id: int) -> None:
        self.persist_disconnection(org_id)

    async def health_check(self, org_id: int) -> dict:
        conn = self.get_connection_status(org_id)
        return {"healthy": conn.get("connected", False), "plugin_id": self.plugin_id}


plugin = ClaudeCodePlugin()
