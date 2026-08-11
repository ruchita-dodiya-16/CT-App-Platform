"""Base class for ticket orchestration plugins."""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, Dict, List

from plugins.base import BasePlugin
from plugins.categories import PluginCategory


class BaseTicketPlugin(BasePlugin):
    """Shared interface for ticket plugins (Jira, Linear, …)."""

    category = PluginCategory.TICKET_ORCHESTRATION

    @abstractmethod
    async def create_ticket(self, org_id: int, project_key: str, summary: str, **kwargs: Any) -> dict:
        """Create a ticket in the external system."""
        ...

    @abstractmethod
    async def list_projects(self, org_id: int) -> List[Dict[str, Any]]:
        """List available projects / boards."""
        ...
