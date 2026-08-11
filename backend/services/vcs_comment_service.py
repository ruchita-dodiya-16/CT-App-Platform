from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)


def _get_or_create_event_loop() -> asyncio.AbstractEventLoop:
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
        return loop
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop


def post_pr_issue_comment(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    body: str,
    *,
    label: str = "PR comment",
) -> None:
    """Post a plain issue comment on a pull request via the active VCS integration."""
    try:
        import httpx

        from services.vcs_integration_service import VCSIntegrationService

        parts = repo_full_name.split("/", 1)
        if len(parts) != 2:
            logger.warning("Invalid repo_full_name for %s: %s", label, repo_full_name)
            return

        owner, repo = parts

        async def _post() -> None:
            token = await VCSIntegrationService.get_valid_token(
                org_id, repo_full_name=repo_full_name
            )
            if not token:
                logger.warning("No VCS token for org %s - cannot post %s", org_id, label)
                return
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    f"https://api.github.com/repos/{owner}/{repo}/issues/{pr_number}/comments",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                    json={"body": body},
                )
                if response.status_code not in (200, 201):
                    logger.warning(
                        "Failed to post %s to %s #%s: %s %s",
                        label,
                        repo_full_name,
                        pr_number,
                        response.status_code,
                        response.text[:200],
                    )
                    return
                logger.info(
                    "Posted %s to %s #%s",
                    label,
                    repo_full_name,
                    pr_number,
                )

        loop = _get_or_create_event_loop()
        loop.run_until_complete(_post())
    except Exception:
        logger.exception("Error posting %s for %s #%s", label, repo_full_name, pr_number)
