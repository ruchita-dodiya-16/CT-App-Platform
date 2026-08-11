"""Antigravity IDE plugin."""

from __future__ import annotations

from typing import Any, Dict, Set

from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ide.base_ide import BaseIDEPlugin

DEFAULT_ANTIGRAVITY_HOOKS = {
    "beforeShellExecution": True,
    "afterShellExecution": True,
    "beforeMCPExecution": True,
    "afterMCPExecution": True,
    "beforeReadFile": True,
    "afterFileEdit": True,
    "beforeSubmitPrompt": True,
    "stop": True,
}


class AntigravityPlugin(BaseIDEPlugin):
    plugin_id = "antigravity"
    display_name = "Antigravity"
    category = PluginCategory.IDE
    icon_url = "/static/plugin-icons/antigravity.png"
    color = "#4285F4"
    description = "Next-generation IDE with first-class governance awareness"
    capabilities: Set[PluginCapability] = {
        PluginCapability.SEND_INSTRUCTIONS,
        PluginCapability.RECEIVE_INSTRUCTIONS,
        PluginCapability.RECEIVE_EVENTS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.API_KEY,
        supports_refresh=True,
        ttl_seconds=2_592_000,
        refresh_threshold_pct=0.15,
    )
    config_schema: Dict[str, Any] = {}

    def get_default_hook_config(self) -> Dict[str, bool]:
        return dict(DEFAULT_ANTIGRAVITY_HOOKS)

    def get_token_expiry_minutes(self) -> float:
        return 43200.0

    async def connect(self, org_id: int, config: dict, *, user: dict | None = None) -> dict:
        db_result = self.persist_connection(
            org_id,
            integration_identifier=f"antigravity-{org_id}",
            config=config,
            connected_by=user["id"] if user else None,
        )
        return {"status": "connected", "plugin_id": self.plugin_id, **db_result}

    async def disconnect(self, org_id: int) -> None:
        self.persist_disconnection(org_id)

    async def health_check(self, org_id: int) -> dict:
        conn = self.get_connection_status(org_id)
        return {"healthy": conn.get("connected", False), "plugin_id": self.plugin_id}


plugin = AntigravityPlugin()
