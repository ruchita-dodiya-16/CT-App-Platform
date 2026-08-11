"""
Dedicated git helper for Project Analysis.

Agents must never execute clone/fetch directly; all git operations are
centralized in project_analysis.helpers.github_cloning. This module
delegates to that helper and provides the public API used by the Celery task.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from services.auth_service import AuthService


async def clone_project_repositories_for_org(
    org_id: int,
    project_id: int,
    repositories: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Clone repos using the org's stored VCS credential (plugin token).

    Use this from Celery/background jobs where there is no end-user context.
    ``user_id`` is not available; the connected GitHub/Azure DevOps (etc.) token
    on the organization is the same source as :meth:`VCSIntegrationService.get_stored_token`.
    """
    from project_analysis.helpers.github_cloning import (
        clone_project_repositories as _clone_repos,
    )

    async def get_org_vcs_token(
        _user_id: int,
        _provider: str,
        _force_refresh: bool = False,
    ) -> str | None:
        from services.vcs_integration_service import VCSIntegrationService

        # Use get_valid_token (async) rather than the deprecated
        # get_stored_token.  For GitHub App the stored access_token column
        # is always NULL — the token is generated on demand via JWT exchange
        # inside ensure_credential_valid().  get_stored_token() returned None
        # here, producing a bare HTTPS clone URL with no credentials.
        return await VCSIntegrationService.get_valid_token(org_id)

    # github_cloning only consults tokens when user_id > 0 or token_user_id is set;
    # pass org_id so the candidate-user loop runs and resolves the org token.
    return await _clone_repos(
        project_id=project_id,
        org_id=org_id,
        user_id=org_id,
        repositories=repositories,
        get_token_for_provider=get_org_vcs_token,
    )


async def _get_token_for_provider(user_id: int, provider: str, *, force_refresh: bool = False):
    token_info = await AuthService.get_user_token_fresh(
        user_id=user_id,
        provider=provider,
        force_refresh=force_refresh,
    )
    if not token_info:
        return None
    return token_info.get("access_token")


async def clone_project_repositories(
    project_id: int,
    user_id: int,
    repositories: List[Dict[str, Any]],
    org_id: int | None = None,
) -> List[Dict[str, Any]]:
    """
    Clone all selected repositories into project_workspace/{project_id}/repos/{repo_dir_name}/codebase,
    where repo_dir_name is the repo original name (full_name with "/" replaced by "_").
    Delegates to helpers.github_cloning. Commit SHA is included for input fingerprinting.
    """
    from project_analysis.helpers.github_cloning import clone_project_repositories as _clone_repos

    return await _clone_repos(
        project_id=project_id,
        org_id=org_id,
        user_id=user_id,
        repositories=repositories,
        get_token_for_provider=_get_token_for_provider,
    )


def clone_project_repositories_sync(
    project_id: int,
    user_id: int,
    repositories: List[Dict[str, Any]],
    org_id: int | None = None,
) -> List[Dict[str, Any]]:
    return asyncio.run(clone_project_repositories(project_id, user_id, repositories, org_id=org_id))
