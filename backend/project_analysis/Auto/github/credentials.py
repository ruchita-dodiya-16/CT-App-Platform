"""Credential provider that delegates to the platform's existing VCS integration."""

from __future__ import annotations

import logging

from project_analysis.Auto.github.errors import (
    GitHubCredentialRevokedError,
    GitHubCredentialUnavailableError,
)
from project_analysis.Auto.github.models import GitHubCredentials

logger = logging.getLogger(__name__)


class GitHubCredentialProvider:
    """Resolve GitHub credentials using the platform's existing GitHub App integration.

    Call ``get_credentials`` in an **async** context (Celery task, orchestrator)
    before entering the sync ``AutoFixEngine``.  The returned ``GitHubCredentials``
    snapshot is safe to pass into the sync layer.
    """

    async def get_credentials(
        self,
        org_id: int,
        repo_full_name: str,
        base_branch: str = "main",
    ) -> GitHubCredentials:
        """Return a short-lived installation token for *org_id* / *repo_full_name*.

        Delegates to ``get_credentials_for_repo`` which calls
        ``GitHubPlugin.ensure_credential_valid`` directly — works in any
        process context (FastAPI, Celery worker, CLI) without requiring
        the PluginRegistry to be pre-populated.
        """
        return await self.get_credentials_for_repo(org_id, repo_full_name, base_branch)

    async def get_credentials_for_repo(
        self,
        org_id: int,
        repo_full_name: str,
        base_branch: str = "main",
    ) -> GitHubCredentials:
        """Variant that resolves the correct installation for multi-install orgs.

        Uses ``GitHubPlugin.ensure_credential_valid(org_id, repo_full_name=...)``
        directly so the token manager picks the installation that covers the
        target repository.
        """
        owner, repo = _parse_full_name(repo_full_name)

        try:
            from plugins.registry import PluginRegistry
            from plugins.version_control.base_vcs import BaseVCSPlugin

            plugin = PluginRegistry.get("github")
            if not isinstance(plugin, BaseVCSPlugin):
                from plugins.version_control.github.plugin import GitHubPlugin

                plugin = GitHubPlugin()

            result = await plugin.ensure_credential_valid(org_id, repo_full_name=repo_full_name)
        except GitHubCredentialUnavailableError:
            raise
        except Exception as exc:
            logger.error(
                "GitHub credential resolution (repo-aware) failed for org_id=%s repo=%s: %s",
                org_id,
                repo_full_name,
                type(exc).__name__,
            )
            raise GitHubCredentialUnavailableError(org_id, detail=str(exc)) from exc

        if not result.valid:
            error = result.error or "unknown"
            if error in ("not_connected", "no_active_installations", "github_app_not_configured"):
                raise GitHubCredentialUnavailableError(org_id, detail=error)
            if "suspend" in error.lower() or "revok" in error.lower():
                raise GitHubCredentialRevokedError(org_id)
            raise GitHubCredentialUnavailableError(org_id, detail=error)

        return GitHubCredentials(
            token=result.access_token,
            owner=owner,
            repo=repo,
            base_branch=base_branch,
            credential_source="installation_token",
        )


def _parse_full_name(repo_full_name: str) -> tuple[str, str]:
    """Split ``"owner/repo"`` into ``(owner, repo)``."""
    parts = repo_full_name.strip().split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ValueError(f"Invalid repo_full_name: {repo_full_name!r} (expected 'owner/repo')")
    return parts[0], parts[1]
