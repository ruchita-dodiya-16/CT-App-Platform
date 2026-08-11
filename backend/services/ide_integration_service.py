"""Generic IDE Integration Service — the interface internal services use.

This service provides a provider-agnostic way to:
- Resolve connected IDE plugins for an organization (multiple allowed)
- Look up IDE plugin implementations by registry ID
- Inspect connection status, sessions, and hook configuration

Unlike chat, an org may have several IDE integrations active at once.
``get_ide_plugin`` returns the first connected IDE for callers that only
need a single instance; use ``get_connected_ide_plugins`` for the full set.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from plugins.categories import PluginCategory

if TYPE_CHECKING:
    from plugins.ide.base_ide import BaseIDEPlugin

logger = logging.getLogger(__name__)


class IDEIntegrationService:
    """Provider-agnostic IDE integration for routes and internal services."""

    # ── Resolution ───────────────────────────────────────────────────

    @staticmethod
    def get_ide_plugin(org_id: int) -> Optional[BaseIDEPlugin]:
        """Return the first connected IDE plugin for *org_id*, or ``None``.

        Multiple IDE integrations per org are supported; this returns the
        first connected IDE plugin found in repository order.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.ide.base_ide import BaseIDEPlugin
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.IDE.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseIDEPlugin):
                        return p
        return None

    @staticmethod
    def get_ide_plugin_by_id(plugin_id: str) -> Optional[BaseIDEPlugin]:
        """Return the IDE plugin registered as *plugin_id*, or ``None``.

        Only consults the plugin registry; does not verify org connection.
        """
        from plugins.ide.base_ide import BaseIDEPlugin
        from plugins.registry import PluginRegistry

        p = PluginRegistry.get(plugin_id)
        return p if isinstance(p, BaseIDEPlugin) else None

    @staticmethod
    def get_connected_ide_plugins(org_id: int) -> List[BaseIDEPlugin]:
        """Return every connected IDE plugin instance for *org_id*.

        Order matches ``list_connected`` (typically connection order).
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.ide.base_ide import BaseIDEPlugin
        from plugins.registry import PluginRegistry

        out: List[BaseIDEPlugin] = []
        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.IDE.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseIDEPlugin):
                        out.append(p)
        return out

    @staticmethod
    def get_ide_status(org_id: int) -> Dict[str, Any]:
        """Return connection status for every connected IDE plugin for *org_id*.

        Each entry reflects stored ``PluginConfig`` fields: plugin identity,
        integration identifier, connection timestamps, credential status, and
        org-specific ``config`` (hooks and other settings may live there).
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.ide.base_ide import BaseIDEPlugin
        from plugins.registry import PluginRegistry

        integrations: List[Dict[str, Any]] = []
        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category != PluginCategory.IDE.value:
                    continue
                p = PluginRegistry.get(row.plugin_id)
                if not isinstance(p, BaseIDEPlugin):
                    continue
                integrations.append(
                    {
                        "plugin_id": row.plugin_id,
                        "display_name": p.display_name,
                        "category": row.category,
                        "status": row.status,
                        "integration_identifier": row.integration_identifier,
                        "connected_at": (row.connected_at.isoformat() if row.connected_at else None),
                        "credential_status": row.credential_status,
                        "config": row.config or {},
                        "provider_data": row.provider_data,
                    }
                )

        return {
            "configured": len(integrations) > 0,
            "integrations": integrations,
        }

    @staticmethod
    def list_all_sessions(org_id: int) -> dict:
        """List IDE sessions for *org_id* across every ``ide_type``."""
        from plugins.ide.base_ide import BaseIDEPlugin

        return BaseIDEPlugin.list_sessions(org_id, None)

    @staticmethod
    def get_hook_configs(org_id: int) -> Dict[str, Any]:
        """Return hook configuration for each connected IDE plugin.

        Defaults come from ``get_default_hook_config()`` on each plugin.
        If the org's stored ``config`` contains a ``hooks`` dict, its keys
        override the defaults for that integration.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.ide.base_ide import BaseIDEPlugin
        from plugins.registry import PluginRegistry

        plugins: List[Dict[str, Any]] = []
        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category != PluginCategory.IDE.value:
                    continue
                p = PluginRegistry.get(row.plugin_id)
                if not isinstance(p, BaseIDEPlugin):
                    continue
                defaults = p.get_default_hook_config()
                stored = (row.config or {}).get("hooks")
                if isinstance(stored, dict):
                    hooks = {**defaults, **stored}
                else:
                    hooks = dict(defaults)
                plugins.append(
                    {
                        "plugin_id": row.plugin_id,
                        "display_name": p.display_name,
                        "hooks": hooks,
                    }
                )

        return {"plugins": plugins}
