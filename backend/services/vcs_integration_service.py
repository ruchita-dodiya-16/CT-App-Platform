"""Generic Version Control integration service — the interface AI agents use.

This service provides a provider-agnostic way to:
- List repositories and branches using the org's stored credentials
- Build clone URLs and git authentication environment variables
- Verify that the stored access token is still valid
- Resolve the active VCS integration for an organization

Currently resolves the first connected plugin whose category is
``version_control``. Callers delegate to the concrete provider without
knowing whether the org uses GitHub, Azure DevOps, or another VCS plugin.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from plugins.categories import PluginCategory
from plugins.version_control.base_vcs import BaseVCSPlugin


class VCSIntegrationService:
    """VCS integration facade for AI agents and internal services."""

    # ── Resolution ───────────────────────────────────────────────────

    @staticmethod
    def get_vcs_plugin(org_id: int) -> Optional[BaseVCSPlugin]:
        """Return the connected VCS plugin for *org_id*, or ``None``.

        If multiple VCS plugins are connected (unusual), returns the first
        connected row from :meth:`PluginConfigRepository.list_connected` that
        is a :class:`BaseVCSPlugin`.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.VERSION_CONTROL.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseVCSPlugin):
                        return p
                    if row.plugin_id == "github":
                        from plugins.version_control.github.plugin import GitHubPlugin

                        return GitHubPlugin()
        return None

    @staticmethod
    def get_vcs_plugin_by_id(plugin_id: str) -> Optional[BaseVCSPlugin]:
        """Return the registered VCS plugin for *plugin_id*, or ``None``.

        This looks up the plugin in :class:`PluginRegistry` only; it does not
        check org connection state. Use :meth:`get_vcs_plugin` to resolve the
        org's active integration.
        """
        from plugins.registry import PluginRegistry

        p = PluginRegistry.get(plugin_id)
        if isinstance(p, BaseVCSPlugin):
            return p
        return None

    @staticmethod
    def get_stored_token(org_id: int) -> Optional[str]:
        """Return the stored VCS access token, or ``None``.

        .. deprecated::
            Prefer :meth:`get_valid_token` which goes through the plugin's
            credential lifecycle (handles App tokens, refresh, expiry checks).
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.VERSION_CONTROL.value:
                    return row.access_token
        return None

    @classmethod
    async def get_valid_token(
        cls,
        org_id: int,
        *,
        repo_full_name: Optional[str] = None,
    ) -> Optional[str]:
        """Return a guaranteed-valid token via the plugin's credential lifecycle.

        Unlike :meth:`get_stored_token` this method calls
        ``plugin.ensure_credential_valid()`` which handles GitHub App JWT
        generation, token refresh, Redis caching and expiry — so callers
        never need to know *how* the token was produced.

        When *repo_full_name* is provided and the plugin supports per-repo
        installation resolution (e.g. GitHub App with multiple installations),
        the token is scoped to the installation that covers that specific repo.
        """
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return None
        result = await p.ensure_credential_valid(org_id, repo_full_name=repo_full_name)
        if result.valid:
            return result.access_token
        return None

    @staticmethod
    def get_vcs_status(org_id: int) -> Dict[str, Any]:
        """Return high-level VCS connection status for the org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.VERSION_CONTROL.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if isinstance(p, BaseVCSPlugin):
                        return {
                            "configured": True,
                            "plugin_id": row.plugin_id,
                            "display_name": p.display_name,
                            "integration_identifier": row.integration_identifier,
                            "credential_status": row.credential_status,
                            "connected_at": (row.connected_at.isoformat() if row.connected_at else None),
                        }
        return {
            "configured": False,
            "plugin_id": None,
            "display_name": None,
            "integration_identifier": None,
            "credential_status": None,
            "connected_at": None,
        }

    # ── VCS operations (token from DB) ───────────────────────────────

    @classmethod
    async def list_repositories(
        cls,
        org_id: int,
        query_params: Optional[Mapping[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """List repositories visible to the org's VCS credentials."""
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return []
        token = await cls.get_valid_token(org_id)
        if not token:
            return []
        params: Mapping[str, str] = query_params if query_params is not None else {}
        return await p.list_repositories(token, params)

    @classmethod
    async def list_branches(
        cls,
        org_id: int,
        repository: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """List branches for *repository* using the org's VCS token."""
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return []
        token = await cls.get_valid_token(org_id)
        if not token:
            return []
        return await p.list_branches(token, repository)

    @classmethod
    def get_clone_url(cls, org_id: int, repo: Dict[str, Any]) -> str:
        """Return the HTTPS clone URL for *repo* using the org's VCS provider.

        Clone URL derivation does not require the access token; only a
        configured VCS plugin is needed.
        """
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return ""
        return p.get_clone_url(repo)

    @classmethod
    async def build_git_auth_env(cls, org_id: int) -> Dict[str, str]:
        """Env vars for authenticated ``git`` (clone, fetch, etc.)."""
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return {}
        token = await cls.get_valid_token(org_id)
        return p.build_git_auth_env(token)

    @classmethod
    async def verify_token(cls, org_id: int) -> Dict[str, Any]:
        """Verify the org's VCS token with the provider."""
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return {
                "ok": False,
                "error": ("No version control integration configured for this organization"),
            }
        token = await cls.get_valid_token(org_id)
        if not token:
            return {
                "ok": False,
                "error": ("No access token available for the version control integration"),
            }
        return await p.verify_token(token)

    @classmethod
    async def list_pull_requests(
        cls,
        org_id: int,
        owner: str,
        repo: str,
        *,
        base: Optional[str] = None,
        state: str = "open",
    ) -> List[Dict[str, Any]]:
        """Return open pull requests for *owner/repo* via the org's VCS plugin.

        Provider-agnostic: works with GitHub, Azure DevOps, or any future VCS
        plugin that implements :meth:`BaseVCSPlugin.list_pull_requests`.
        Returns an empty list when no VCS integration is configured or the
        plugin does not support PR listing.
        """
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return []
        # Scope the token to the installation that covers this repo. Without
        # this, an org with multiple GitHub App installations can pick the
        # wrong one and get a 404 for a repo it actually has access to.
        token = await cls.get_valid_token(org_id, repo_full_name=f"{owner}/{repo}")
        if not token:
            return []
        return await p.list_pull_requests(token, owner, repo, base=base, state=state)

    @classmethod
    async def create_pr_review(
        cls,
        org_id: int,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
        event: str,
        comments: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Submit a PR review with optional inline comments.

        Delegates to the org's connected VCS plugin.  Returns
        ``{"ok": False, ...}`` when no VCS integration is configured.
        """
        p = cls.get_vcs_plugin(org_id)
        if not p:
            return {
                "ok": False,
                "error": ("No version control integration configured for this organization"),
            }
        # Scope the token to the installation that owns this repo so the review
        # is posted via the correct GitHub App installation (orgs may have more
        # than one). Using the default installation caused write-backs to fail.
        token = await cls.get_valid_token(org_id, repo_full_name=f"{owner}/{repo}")
        if not token:
            return {
                "ok": False,
                "error": ("No access token available for the version control integration"),
            }
        return await p.create_pr_review(token, owner, repo, pr_number, body, event, comments)
