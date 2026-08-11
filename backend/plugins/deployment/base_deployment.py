"""Base class for deployment plugins (future)."""

from __future__ import annotations

from abc import abstractmethod

from plugins.base import BasePlugin
from plugins.categories import PluginCategory


class BaseDeploymentPlugin(BasePlugin):
    """Shared interface for deployment plugins."""

    category = PluginCategory.DEPLOYMENT

    @abstractmethod
    async def trigger_deploy(self, org_id: int, config: dict) -> dict:
        """Trigger a deployment."""
        ...
