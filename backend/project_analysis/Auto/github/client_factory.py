"""Factory helpers to build a GitHubClient from platform context.

These helpers are used when a GitHubClient is needed outside the normal
AutoFixEngine flow (e.g. Slack-triggered reverts, watchdog checks).
They resolve credentials through the platform credential provider.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient

logger = logging.getLogger(__name__)


def build_github_client_for_project(
    *,
    org_id: int,
    project_id: str,
) -> "GitHubClient | None":
    """Synchronously build a GitHubClient for a project.

    Looks up the project's VCS repo configuration from the DB, then resolves
    an installation token via the platform's credential provider.  Returns
    ``None`` on any failure — callers must handle the no-client case.

    This is intentionally sync-safe (uses ``asyncio.run`` only if no event
    loop is running) so it can be called from watchdog or Slack handlers.
    """
    try:
        from database.db import get_db_session
        from database.repositories.project_repo import ProjectRepository

        with get_db_session() as session:
            repo = ProjectRepository(session)
            project = repo.get_by_id(project_id)
            if project is None:
                logger.warning("build_github_client_for_project: project %s not found", project_id)
                return None
            repo_full_name: str = getattr(project, "repo_full_name", "") or ""
            base_branch: str = getattr(project, "base_branch", "main") or "main"
    except Exception as exc:
        logger.warning("build_github_client_for_project: DB lookup failed: %s", exc)
        return None

    if not repo_full_name:
        logger.warning("build_github_client_for_project: project %s has no repo_full_name", project_id)
        return None

    try:
        import asyncio

        from project_analysis.Auto.github.credentials import GitHubCredentialProvider
        from project_analysis.Auto.github.client import GitHubClient

        provider = GitHubCredentialProvider()

        async def _get_creds() -> "GitHubClient":
            creds = await provider.get_credentials(
                org_id=org_id,
                repo_full_name=repo_full_name,
                base_branch=base_branch,
            )
            return GitHubClient(credentials=creds)

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # We're inside an async context — use a thread executor.
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(asyncio.run, _get_creds())
                    return future.result(timeout=15)
            else:
                return loop.run_until_complete(_get_creds())
        except RuntimeError:
            return asyncio.run(_get_creds())

    except Exception as exc:
        logger.warning(
            "build_github_client_for_project: credential resolution failed for %s: %s",
            repo_full_name,
            exc,
        )
        return None
