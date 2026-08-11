"""Generic Ticket Integration Service — provider-agnostic ticket orchestration.

This service provides a provider-agnostic way to:
- Create tickets in the org's connected system
- List available projects / boards
- Retrieve the active ticket integration for an org

Currently enforces a single ticket orchestration integration per org. The
``get_ticket_plugin`` helper resolves whichever ticket plugin is connected for
the given org, so callers never need to know whether the org uses Jira, Linear,
or another provider.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from plugins.categories import PluginCategory

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin


class TicketIntegrationService:
    """Provider-agnostic ticket orchestration used by AI agents and internal services."""

    # ── Resolution ───────────────────────────────────────────────────

    @staticmethod
    def get_ticket_plugin(org_id: int) -> Optional[BaseTicketPlugin]:
        """Return the connected ticket orchestration plugin for *org_id*, or ``None``.

        Currently only one ticket integration per org is supported.
        If multiple ticket plugins are connected (future), this returns the
        first one found.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry
        from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.TICKET_ORCHESTRATION.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseTicketPlugin):
                        return p
        return None

    @staticmethod
    def get_ticket_plugin_by_id(plugin_id: str) -> Optional[BaseTicketPlugin]:
        """Return the registered ticket plugin for *plugin_id*, or ``None``.

        Resolves the plugin from the registry and ensures it implements
        :class:`~plugins.ticket_orchestration.base_ticket.BaseTicketPlugin`.
        Does not check org connection state; use ``get_ticket_plugin`` when
        you need the org's active integration.
        """
        from plugins.registry import PluginRegistry
        from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

        p = PluginRegistry.get(plugin_id)
        return p if isinstance(p, BaseTicketPlugin) else None

    @staticmethod
    def get_ticket_status(org_id: int) -> Dict[str, Any]:
        """Return high-level status of the ticket orchestration integration for an org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry
        from plugins.ticket_orchestration.base_ticket import BaseTicketPlugin

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.TICKET_ORCHESTRATION.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseTicketPlugin):
                        return {
                            "configured": True,
                            "plugin_id": row.plugin_id,
                            "display_name": p.display_name,
                            "integration_identifier": row.integration_identifier,
                            "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                        }
        return {"configured": False, "plugin_id": None}

    # ── Ticket operations ────────────────────────────────────────────

    @classmethod
    async def create_ticket(
        cls,
        org_id: int,
        project_key: str,
        summary: str,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Create a ticket using the org's ticket integration.

        Returns the provider response dict. If no ticket integration is
        configured, returns ``{"ok": False, "error": "..."}``.
        """
        p = cls.get_ticket_plugin(org_id)
        if not p:
            return {
                "ok": False,
                "error": "No ticket orchestration integration configured for this organization",
            }
        return await p.create_ticket(org_id, project_key, summary, **kwargs)

    @classmethod
    async def list_projects(cls, org_id: int) -> List[Dict[str, Any]]:
        """List projects / boards visible to the org's ticket integration."""
        p = cls.get_ticket_plugin(org_id)
        if not p:
            return []
        return await p.list_projects(org_id)

    # ── Enforcement ──────────────────────────────────────────────────

    @staticmethod
    def check_single_ticket_limit(org_id: int, new_plugin_id: str) -> Optional[str]:
        """Check if connecting ``new_plugin_id`` would exceed the single-ticket limit.

        Returns ``None`` if OK, or an error message string if blocked.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.TICKET_ORCHESTRATION.value and row.plugin_id != new_plugin_id:
                    return (
                        f"A ticket integration ({row.plugin_id}) is already connected. "
                        "Only one ticket orchestration integration is allowed at a time. "
                        "Disconnect the existing one before connecting a new one."
                    )
        return None
