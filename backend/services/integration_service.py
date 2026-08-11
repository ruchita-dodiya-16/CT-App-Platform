"""Unified integration facade for plugin/category operations.

This module gives internal services and AI agents one place to interact
with integrations without caring about provider-specific details.

Use cases:
- Resolve a connected plugin by ``plugin_id`` or category
- Run common health/status checks
- Execute common operations by plugin type (VCS, Chat, IDE, Ticket)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from plugins.categories import PluginCategory
from services.chat_integration_service import ChatIntegrationService
from services.ide_integration_service import IDEIntegrationService
from services.ticket_integration_service import TicketIntegrationService
from services.vcs_integration_service import VCSIntegrationService


class IntegrationService:
    """Single facade for all integration categories."""

    @staticmethod
    def get_primary_plugin_id(org_id: int, category: str) -> Optional[str]:
        """Resolve the primary connected plugin ID for a category.

        Current behavior:
        - ``chat``: returns the single connected chat plugin if present.
        - other categories: no implicit default yet (returns ``None``).

        TODO:
        - Support customer-configured default plugin per category.
        - Support conditional routing rules (e.g. by project/repo/severity).
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            if category == PluginCategory.CHAT.value:
                for row in rows:
                    if row.category == PluginCategory.CHAT.value:
                        return row.plugin_id
        return None

    @staticmethod
    def _resolve_plugin_id(
        org_id: int,
        plugin_id: Optional[str],
        category: Optional[PluginCategory] = None,
    ) -> Optional[str]:
        """Resolve plugin id from explicit value or category default."""
        if plugin_id:
            return plugin_id
        if category == PluginCategory.CHAT:
            return IntegrationService.get_primary_plugin_id(org_id, category.value)
        return None

    @staticmethod
    def get_plugin_by_id(plugin_id: str):
        """Return registered plugin instance for ``plugin_id`` or ``None``."""
        from plugins.registry import PluginRegistry

        return PluginRegistry.get(plugin_id)

    @staticmethod
    def get_connected_plugin(
        org_id: int,
        plugin_id: Optional[str] = None,
        category: Optional[PluginCategory] = None,
    ):
        """Return connected plugin instance for org + plugin_id, else ``None``."""
        resolved_plugin_id = IntegrationService._resolve_plugin_id(org_id, plugin_id, category)
        if not resolved_plugin_id:
            return None
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, resolved_plugin_id)
            if not row or row.status != "connected":
                return None
        return PluginRegistry.get(resolved_plugin_id)

    @staticmethod
    def get_connection_status(org_id: int, plugin_id: str) -> Dict[str, Any]:
        """Return connection + credential status for a specific plugin."""
        p = IntegrationService.get_plugin_by_id(plugin_id)
        if not p:
            return {"configured": False, "error": "plugin_not_found", "plugin_id": plugin_id}
        status = p.get_connection_status(org_id)
        return {"configured": bool(status.get("connected")), "plugin_id": plugin_id, **status}

    @staticmethod
    def get_category_status(org_id: int, category: str) -> Dict[str, Any]:
        """Return status for a whole category (chat/vcs/ide/ticket)."""
        if category == PluginCategory.CHAT.value:
            return ChatIntegrationService.get_chat_integration_status(org_id)
        if category == PluginCategory.VERSION_CONTROL.value:
            return VCSIntegrationService.get_vcs_status(org_id)
        if category == PluginCategory.IDE.value:
            return IDEIntegrationService.get_ide_status(org_id)
        if category == PluginCategory.TICKET_ORCHESTRATION.value:
            return TicketIntegrationService.get_ticket_status(org_id)
        return {"configured": False, "error": "unsupported_category", "category": category}

    @staticmethod
    async def health_check(
        org_id: int,
        plugin_id: Optional[str] = None,
        *,
        category: Optional[PluginCategory] = None,
    ) -> Dict[str, Any]:
        """Run plugin-specific health check.

        If ``plugin_id`` is omitted and ``category`` is ``CHAT``,
        resolves the org's default/primary chat plugin automatically.
        """
        p = IntegrationService.get_connected_plugin(org_id, plugin_id=plugin_id, category=category)
        resolved_plugin_id = plugin_id or (p.plugin_id if p else None)
        if not p:
            return {
                "healthy": False,
                "plugin_id": resolved_plugin_id,
                "error": "not_connected",
            }
        return await p.health_check(org_id)

    @staticmethod
    async def execute(
        org_id: int,
        plugin_id: Optional[str],
        operation: str,
        *,
        category: Optional[PluginCategory] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Execute common integration operations via plugin_id.

        Supported operations:
        - VCS: ``list_repos``, ``list_branches``
        - Chat: ``send_message``, ``send_notification``, ``list_channels``
        - Ticket: ``create_ticket``, ``list_projects``
        - IDE: ``list_sessions``, ``get_hooks``
        """
        p = IntegrationService.get_connected_plugin(org_id, plugin_id=plugin_id, category=category)
        resolved_plugin_id = plugin_id or (p.plugin_id if p else None)
        if not p:
            return {
                "ok": False,
                "error": "plugin_not_connected",
                "plugin_id": resolved_plugin_id,
            }

        if p.category == PluginCategory.VERSION_CONTROL:
            token = p.get_stored_token(org_id)
            if not token:
                return {"ok": False, "error": "missing_token"}
            if operation == "list_repos":
                repos = await p.list_repositories(token, kwargs.get("query_params") or {})
                return {"ok": True, "repositories": repos, "count": len(repos)}
            if operation == "list_branches":
                repo = kwargs.get("repository") or {}
                branches = await p.list_branches(token, repo)
                return {"ok": True, "branches": branches, "count": len(branches)}

        if p.category == PluginCategory.CHAT:
            if operation == "send_message":
                result = await p.send_message(
                    org_id,
                    kwargs.get("channel", ""),
                    kwargs.get("text", ""),
                    blocks=kwargs.get("blocks"),
                    thread_ts=kwargs.get("thread_ts"),
                )
                return result
            if operation == "send_notification":
                result = await p.send_notification(
                    org_id,
                    kwargs.get("text", ""),
                    channel=kwargs.get("channel"),
                    blocks=kwargs.get("blocks"),
                )
                return result
            if operation == "list_channels":
                channels = await p.list_channels(org_id)
                return {"ok": True, "channels": channels, "count": len(channels)}

        if p.category == PluginCategory.TICKET_ORCHESTRATION:
            if operation == "create_ticket":
                result = await p.create_ticket(
                    org_id,
                    kwargs.get("project_key", ""),
                    kwargs.get("summary", ""),
                    **(kwargs.get("extra") or {}),
                )
                return result if isinstance(result, dict) else {"ok": True, "data": result}
            if operation == "list_projects":
                projects = await p.list_projects(org_id)
                return {"ok": True, "projects": projects, "count": len(projects)}

        if p.category == PluginCategory.IDE:
            if operation == "list_sessions":
                sessions = p.list_sessions(org_id, ide_type=plugin_id)
                return {"ok": True, **sessions}
            if operation == "get_hooks":
                hooks = p.get_default_hook_config()
                return {"ok": True, "hooks": hooks}

        return {
            "ok": False,
            "error": "unsupported_operation",
            "plugin_id": resolved_plugin_id,
            "category": p.category.value,
            "operation": operation,
        }
