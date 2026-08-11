"""Atlassian Forge — Confluence internal plugin.

This plugin is internal (not shown in the frontend) and is managed entirely
by the shared ``AtlassianForgePlugin`` (platform/atlassian_forge/).

Provides Confluence-specific knowledge base operations: list spaces,
search pages, get/create/update pages.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set

from plugins.base import CredentialPolicy, CredentialResult
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.knowledge_base.atlassian_forge_confluence.client import (
    ConfluenceClient,
    ConfluenceClientError,
)
from plugins.knowledge_base.base_kb import BaseKnowledgeBasePlugin

logger = logging.getLogger(__name__)


class AtlassianForgeConfluencePlugin(BaseKnowledgeBasePlugin):
    """Internal Confluence plugin backed by the Atlassian Forge shared plugin."""

    plugin_id = "atlassian_forge_confluence"
    display_name = "Atlassian Forge - Confluence"
    category = PluginCategory.KNOWLEDGE_BASE
    capabilities: Set[PluginCapability] = {
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_PAGES,
        PluginCapability.CREATE_PAGES,
        PluginCapability.UPDATE_PAGES,
        PluginCapability.SEARCH_CONTENT,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.FORGE_SYSTEM_TOKEN,
        supports_refresh=False,
    )

    def _get_client(self, org_id: int) -> ConfluenceClient:
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            raise ConfluenceClientError("Plugin not connected for org_id=%s" % org_id)
        access_token = row.access_token or self._parent_access_token(org_id, row.provider_data or {})
        return ConfluenceClient(
            provider_data=row.provider_data or {},
            access_token=access_token,
            org_id=org_id,
        )

    def _parent_access_token(self, org_id: int, provider_data: dict) -> str | None:
        """Use the shared Forge connection token when the child row is empty."""
        try:
            from database.db import get_db_session
            from database.repositories.plugin_repo import PluginConfigRepository

            child_installation = provider_data.get("forge_installation_id") or provider_data.get(
                "linked_installation_id"
            )
            with get_db_session() as session:
                parent = PluginConfigRepository(session).get_for_org(org_id, "atlassian_forge")
                if not parent or parent.status != "connected":
                    return None
                parent_data = parent.provider_data or {}
                parent_installation = parent_data.get("forge_installation_id") or parent_data.get(
                    "linked_installation_id"
                )
                if child_installation and parent_installation and child_installation != parent_installation:
                    return None
                return parent.access_token
        except Exception:
            logger.debug("confluence_parent_token_lookup_failed org_id=%s", org_id, exc_info=True)
            return None

    # ── Knowledge base operations ─────────────────────────────────────

    async def list_spaces(self, org_id: int) -> List[Dict[str, Any]]:
        """List Confluence spaces accessible to the bot user."""
        try:
            client = self._get_client(org_id)
            spaces = await client.list_spaces()
            return [
                {
                    "key": s.get("key"),
                    "name": s.get("name"),
                    "id": s.get("id"),
                    "type": s.get("type"),
                    "url": s.get("_links", {}).get("webui"),
                }
                for s in spaces
            ]
        except Exception as exc:
            # "No token available" / "Plugin not connected" means the org has
            # not configured Confluence — expected, log at WARNING not ERROR.
            if "No token available" in str(exc) or "not connected" in str(exc):
                logger.warning("list_spaces skipped org_id=%s: %s", org_id, exc)
            else:
                logger.error("list_spaces failed org_id=%s: %s", org_id, exc)
            return []

    async def search_pages(
        self,
        org_id: int,
        query: str,
        *,
        space_key: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """Full-text search across Confluence pages."""
        try:
            client = self._get_client(org_id)
            results = await client.search_content(query, space_key=space_key, limit=limit)
            return [
                {
                    "id": r.get("id"),
                    "title": r.get("title"),
                    "space_key": r.get("space", {}).get("key"),
                    "url": r.get("_links", {}).get("webui"),
                    "version": r.get("version", {}).get("number"),
                }
                for r in results
            ]
        except Exception as exc:
            # "No token available" / "Plugin not connected" means the org has
            # not configured Confluence — expected, log at WARNING not ERROR.
            if "No token available" in str(exc) or "not connected" in str(exc):
                logger.warning("search_pages skipped org_id=%s: %s", org_id, exc)
            else:
                logger.error("search_pages failed org_id=%s: %s", org_id, exc)
            return []

    async def get_page(self, org_id: int, page_id: str) -> Dict[str, Any]:
        """Retrieve a single page with its content."""
        client = self._get_client(org_id)
        page = await client.get_page(page_id)
        return {
            "id": page.get("id"),
            "title": page.get("title"),
            "space_key": page.get("space", {}).get("key"),
            "content": page.get("body", {}).get("storage", {}).get("value", ""),
            "version": page.get("version", {}).get("number"),
            "url": page.get("_links", {}).get("webui"),
        }

    async def create_page(
        self,
        org_id: int,
        space_key: str,
        title: str,
        content: str,
        *,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new Confluence page as the bot user."""
        try:
            client = self._get_client(org_id)
            page = await client.create_page(
                space_key=space_key,
                title=title,
                content=content,
                parent_id=parent_id,
            )
            return {
                "status": "created",
                "id": page.get("id"),
                "title": page.get("title"),
                "url": page.get("_links", {}).get("webui"),
            }
        except Exception as exc:
            logger.error("create_page failed org_id=%s: %s", org_id, exc)
            return {"status": "error", "error": str(exc)}

    async def update_page(
        self,
        org_id: int,
        page_id: str,
        title: str,
        content: str,
        *,
        version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update a Confluence page."""
        try:
            client = self._get_client(org_id)
            page = await client.update_page(page_id, title, content, version=version)
            return {
                "status": "updated",
                "id": page.get("id"),
                "version": page.get("version", {}).get("number"),
            }
        except Exception as exc:
            logger.error("update_page failed org_id=%s: %s", org_id, exc)
            return {"status": "error", "error": str(exc)}

    # ── Event processing ──────────────────────────────────────────────

    async def process_normalized_event(self, org_id: int, event: Any) -> dict:
        """Handle a normalized Confluence event dispatched from the shared plugin."""
        from plugins.knowledge_base.atlassian_forge_confluence.events import dispatch_event

        return await dispatch_event(org_id, event)

    # ── Lifecycle (no-op — managed by shared plugin) ──────────────────

    async def connect(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        return {"status": "managed_by_parent", "plugin_id": self.plugin_id}

    async def disconnect(self, org_id: int, **_kwargs) -> None:
        pass

    async def health_check(self, org_id: int) -> dict:
        try:
            client = self._get_client(org_id)
            info = await client.get_myself()
            return {
                "healthy": True,
                "brain_backfill_ready": True,
                "account_id": info.get("accountId"),
                "display_name": info.get("displayName"),
            }
        except Exception as exc:
            return {"healthy": False, "reason": str(exc)}

    async def ensure_credential_valid(self, org_id: int) -> CredentialResult:
        """Delegate credential resolution to the shared plugin's token manager."""
        from plugins.registry import PluginRegistry

        shared = PluginRegistry.get("atlassian_forge")
        if shared:
            return await shared.ensure_credential_valid(org_id)
        return CredentialResult(valid=False, error="shared_plugin_not_found")


plugin = AtlassianForgeConfluencePlugin()
