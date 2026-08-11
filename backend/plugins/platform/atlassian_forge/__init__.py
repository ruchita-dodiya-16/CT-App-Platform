"""Atlassian Forge unified plugin — Jira + Confluence Cloud bot identity.

This package contains:
- plugin.py           AtlassianForgePlugin (visible in frontend; handles all modes)
- manifest.json       Plugin manifest with deployment_picker connect flow
- fit_verifier.py     Forge Invocation Token (FIT) verification
- token_manager.py    appSystemToken in-memory cache with TTL
- event_normalizer.py Forge product events → CognitivTrust internal event format
- app/                Atlassian Forge Node.js app (manifest.yml, src/index.js)
"""

from __future__ import annotations

from plugins.platform.atlassian_forge.token_manager import ForgeTokenManager

# Singleton token manager shared across the plugin instance and internal plugins.
_token_manager: ForgeTokenManager | None = None


def get_forge_token_manager() -> ForgeTokenManager:
    """Return the singleton ForgeTokenManager instance."""
    global _token_manager
    if _token_manager is None:
        _token_manager = ForgeTokenManager()
    return _token_manager
