"""Base class for knowledge base plugins (Confluence, Notion)."""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, Dict, List, Optional

from plugins.base import BasePlugin
from plugins.categories import PluginCategory


class BaseKnowledgeBasePlugin(BasePlugin):
    """Shared interface for knowledge base integrations.

    Concrete implementations: ConfluencePlugin, NotionPlugin.
    Callers use KnowledgeBaseIntegrationService for provider-agnostic access.
    """

    category = PluginCategory.KNOWLEDGE_BASE

    @abstractmethod
    async def list_spaces(self, org_id: int) -> List[Dict[str, Any]]:
        """List spaces / workspaces / top-level containers."""
        ...

    @abstractmethod
    async def search_pages(
        self,
        org_id: int,
        query: str,
        *,
        space_key: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """Full-text search across accessible pages."""
        ...

    @abstractmethod
    async def get_page(self, org_id: int, page_id: str) -> Dict[str, Any]:
        """Retrieve a single page with its content."""
        ...

    @abstractmethod
    async def create_page(
        self,
        org_id: int,
        space_key: str,
        title: str,
        content: str,
        *,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a new page inside a space."""
        ...

    @abstractmethod
    async def update_page(
        self,
        org_id: int,
        page_id: str,
        title: str,
        content: str,
        *,
        version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Update an existing page's title and content."""
        ...

    async def list_comments(self, org_id: int, page_id: str) -> List[Dict[str, Any]]:
        """List comments attached to a page. Override per provider."""
        return []

    async def export_page(self, org_id: int, page_id: str, *, fmt: str = "markdown") -> str:
        """Export page content as plain text / markdown. Override per provider."""
        raise NotImplementedError(f"{self.plugin_id} does not support page export")
