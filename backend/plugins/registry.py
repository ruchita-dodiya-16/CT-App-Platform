"""Plugin registry — auto-discovery and lookup."""

from __future__ import annotations

import importlib
import logging
import pkgutil
from pathlib import Path
from typing import Dict, List, Optional

from plugins.base import BasePlugin
from plugins.categories import PluginCapability, PluginCategory
from plugins.manifest_validator import ManifestValidationError, load_and_validate

logger = logging.getLogger(__name__)


class PluginRegistry:
    """Central registry for all platform plugins."""

    _plugins: Dict[str, BasePlugin] = {}

    @classmethod
    def register(cls, plugin: BasePlugin) -> None:
        """Register a plugin instance."""
        if plugin.plugin_id in cls._plugins:
            logger.warning("Plugin %s already registered — overwriting", plugin.plugin_id)
        cls._plugins[plugin.plugin_id] = plugin
        logger.info("Registered plugin: %s (%s)", plugin.plugin_id, plugin.category.value)

    @classmethod
    def get(cls, plugin_id: str) -> Optional[BasePlugin]:
        """Look up a plugin by ID."""
        return cls._plugins.get(plugin_id)

    @classmethod
    def list_all(cls) -> List[BasePlugin]:
        """Return all registered plugins."""
        return list(cls._plugins.values())

    @classmethod
    def list_by_category(cls, category: PluginCategory) -> List[BasePlugin]:
        """Return plugins in a specific category."""
        return [p for p in cls._plugins.values() if p.category == category]

    @classmethod
    def list_with_capability(cls, cap: PluginCapability) -> List[BasePlugin]:
        """Return plugins that have a specific capability."""
        return [p for p in cls._plugins.values() if p.supports(cap)]

    @classmethod
    def clear(cls) -> None:
        """Remove all registered plugins (useful for testing)."""
        cls._plugins.clear()

    @classmethod
    def discover_and_register(cls) -> None:
        """Auto-discover plugin modules under ``plugins/`` and register them.

        Convention: each plugin package exposes a module-level ``plugin``
        attribute that is a :class:`BasePlugin` instance.

        If a ``manifest.json`` exists alongside ``plugin.py``, it is loaded
        and validated. The validated manifest is attached to the plugin as
        ``_manifest``. Plugins with invalid manifests are logged and skipped.
        """
        import plugins as plugins_pkg

        plugins_root = Path(plugins_pkg.__path__[0])

        for category_info in pkgutil.iter_modules(plugins_pkg.__path__):
            if not category_info.ispkg:
                continue
            category_mod = importlib.import_module(f"plugins.{category_info.name}")
            for provider_info in pkgutil.iter_modules(category_mod.__path__):
                if not provider_info.ispkg:
                    continue
                fqn = f"plugins.{category_info.name}.{provider_info.name}.plugin"
                provider_dir = plugins_root / category_info.name / provider_info.name
                manifest_path = provider_dir / "manifest.json"

                try:
                    mod = importlib.import_module(fqn)
                    plugin_instance = getattr(mod, "plugin", None)
                    if not isinstance(plugin_instance, BasePlugin):
                        logger.debug("No 'plugin' attribute in %s", fqn)
                        continue

                    if manifest_path.is_file():
                        try:
                            manifest = load_and_validate(manifest_path)
                        except ManifestValidationError as exc:
                            logger.error(
                                "Invalid manifest for %s — skipping plugin: %s",
                                fqn,
                                exc,
                            )
                            continue

                        if manifest.plugin_id != plugin_instance.plugin_id:
                            logger.error(
                                "Manifest plugin_id '%s' does not match class plugin_id '%s' in %s — skipping plugin",
                                manifest.plugin_id,
                                plugin_instance.plugin_id,
                                fqn,
                            )
                            continue

                        plugin_instance._manifest = manifest
                    else:
                        plugin_instance._manifest = None
                        logger.debug("No manifest.json for %s — using class attributes only", fqn)

                    cls.register(plugin_instance)
                except Exception:
                    logger.debug("Could not import %s — skipping", fqn, exc_info=True)
