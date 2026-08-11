"""Cursor IDE plugin."""

from __future__ import annotations

from typing import Any, Dict, Set

from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.ide.base_ide import BaseIDEPlugin

DEFAULT_CURSOR_HOOKS = {
    # Tool / file lifecycle
    "beforeShellExecution": True,
    "afterShellExecution": True,
    "beforeMCPExecution": True,
    "afterMCPExecution": True,
    "beforeReadFile": True,
    "afterFileEdit": True,
    "beforeSubmitPrompt": True,
    # Phase 1 parity with extension/src/hook_registry — these provide
    # the session start/end, sub-agent and post-agent telemetry that
    # Brain's ide_extractor relies on for full provenance and session
    # close envelopes (see plan §A step 5).
    "sessionStart": True,
    "sessionEnd": True,
    "subagentStart": True,
    "subagentStop": True,
    "afterAgentResponse": True,
    "afterAgentThought": True,
    "preCompact": True,
    "stop": True,
}


class CursorPlugin(BaseIDEPlugin):
    plugin_id = "cursor"
    display_name = "Cursor"
    category = PluginCategory.IDE
    icon_url = "/static/plugin-icons/cursor.png"
    color = "#000000"
    description = "AI-powered IDE with hook-based governance integration"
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
        return dict(DEFAULT_CURSOR_HOOKS)

    def get_token_expiry_minutes(self) -> float:
        return 43200.0

    async def connect(self, org_id: int, config: dict, *, user: dict | None = None) -> dict:
        db_result = self.persist_connection(
            org_id,
            integration_identifier=f"cursor-{org_id}",
            config=config,
            connected_by=user["id"] if user else None,
        )
        return {"status": "connected", "plugin_id": self.plugin_id, **db_result}

    async def disconnect(self, org_id: int) -> None:
        self.persist_disconnection(org_id)

    async def health_check(self, org_id: int) -> dict:
        conn = self.get_connection_status(org_id)
        return {"healthy": conn.get("connected", False), "plugin_id": self.plugin_id}


plugin = CursorPlugin()
