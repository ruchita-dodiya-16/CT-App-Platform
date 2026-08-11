"""Generic Knowledge Base Integration Service — provider-agnostic KB access.

This service provides a provider-agnostic way to:
- Retrieve pages and content from the org's connected knowledge base
- Search the knowledge base
- Retrieve the active KB integration for an org

Currently enforces a single knowledge base integration per org. The
``get_kb_plugin`` helper resolves whichever KB plugin is connected for
the given org, so callers never need to know whether the org uses
Confluence, Notion, or another provider.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from plugins.categories import PluginCategory

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from plugins.knowledge_base.base_kb import BaseKnowledgeBasePlugin


class KnowledgeBaseIntegrationService:
    """Provider-agnostic knowledge base integration used by AI agents and internal services."""

    # ── Resolution ───────────────────────────────────────────────────

    @staticmethod
    def get_kb_plugin(org_id: int) -> Optional[BaseKnowledgeBasePlugin]:
        """Return the connected knowledge base plugin for *org_id*, or ``None``.

        Currently only one KB integration per org is supported.
        If multiple KB plugins are connected (future), this returns the
        first one found.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.knowledge_base.base_kb import BaseKnowledgeBasePlugin
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.KNOWLEDGE_BASE.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseKnowledgeBasePlugin):
                        return p
        return None

    @staticmethod
    def get_kb_status(org_id: int) -> Dict[str, Any]:
        """Return high-level status of the knowledge base integration for an org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.knowledge_base.base_kb import BaseKnowledgeBasePlugin
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.KNOWLEDGE_BASE.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseKnowledgeBasePlugin):
                        return {
                            "configured": True,
                            "plugin_id": row.plugin_id,
                            "display_name": p.display_name,
                            "integration_identifier": row.integration_identifier,
                            "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                        }
        return {"configured": False, "plugin_id": None}

    # ── KB operations ────────────────────────────────────────────────

    @classmethod
    async def search(
        cls,
        org_id: int,
        query: str,
        **kwargs: Any,
    ) -> List[Dict[str, Any]]:
        """Search the org's knowledge base.

        Returns a list of matching pages/documents. If no KB integration is
        configured, returns an empty list.
        """
        p = cls.get_kb_plugin(org_id)
        if not p:
            return []
        return await p.search(org_id, query, **kwargs)

    @classmethod
    async def get_page(
        cls,
        org_id: int,
        page_id: str,
        **kwargs: Any,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve a specific page from the org's knowledge base.

        Returns the page dict, or ``None`` if not found or no integration configured.
        """
        p = cls.get_kb_plugin(org_id)
        if not p:
            return None
        return await p.get_page(org_id, page_id, **kwargs)

    # ── Enforcement ──────────────────────────────────────────────────

    @staticmethod
    def check_single_kb_limit(org_id: int, new_plugin_id: str) -> Optional[str]:
        """Check if connecting ``new_plugin_id`` would exceed the single-KB limit.

        Returns ``None`` if OK, or an error message string if blocked.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.KNOWLEDGE_BASE.value and row.plugin_id != new_plugin_id:
                    return (
                        f"A knowledge base integration ({row.plugin_id}) is already connected. "
                        "Only one knowledge base integration is allowed at a time. "
                        "Disconnect the existing one before connecting a new one."
                    )
        return None
