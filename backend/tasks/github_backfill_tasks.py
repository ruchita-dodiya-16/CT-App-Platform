"""GitHub-to-Brain historical backfill tasks.

The live GitHub webhook path only emits events that arrive after an
installation is connected. This task fills the initial gap by walking every
repository visible to a GitHub App installation and emitting one ``raw.git``
event per currently open pull request.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

import httpx

from celery_app import celery
from plugins.version_control.github.plugin import API_BASE, _get_token_manager, _headers
from services.brain_bridge.client import _PRODUCERS_BY_LOOP, bridge_producer
from services.brain_bridge.flags import flags as brain_flags

logger = logging.getLogger(__name__)


_PER_PAGE = 100
_GITHUB_TIMEOUT_S = 30.0
_BACKFILL_SLEEP_BETWEEN_REPOS_S = float(os.getenv("GITHUB_BACKFILL_SLEEP_BETWEEN_REPOS_S", "0.5"))


async def _respect_rate_limit(response: httpx.Response) -> None:
    remaining = response.headers.get("X-RateLimit-Remaining")
    reset_at = response.headers.get("X-RateLimit-Reset")
    if remaining != "0" or not reset_at:
        return
    try:
        sleep_for = max(0.0, float(reset_at) - time.time())
    except ValueError:
        return
    if sleep_for > 0:
        logger.info("github_pr_backfill.rate_limited sleep_s=%s", round(sleep_for, 1))
        await asyncio.sleep(sleep_for)


async def _github_get_response(
    client: httpx.AsyncClient,
    *,
    url: str,
    token: str,
    installation_id: int,
) -> tuple[httpx.Response, str]:
    """GET from GitHub with one token refresh on 401."""
    token_manager = _get_token_manager()
    response = await client.get(url, headers=_headers(token))
    if response.status_code == 401 and token_manager is not None:
        await token_manager.invalidate(installation_id)
        token = await token_manager.get_installation_token(installation_id)
        response = await client.get(url, headers=_headers(token))
    response.raise_for_status()
    await _respect_rate_limit(response)
    return response, token


async def _list_installation_repositories(
    *,
    client: httpx.AsyncClient,
    token: str,
    installation_id: int,
) -> tuple[list[dict[str, Any]], str]:
    repos: list[dict[str, Any]] = []
    url: str | None = f"{API_BASE}/installation/repositories?per_page={_PER_PAGE}"
    while url:
        response, token = await _github_get_response(
            client,
            url=url,
            token=token,
            installation_id=installation_id,
        )
        data = response.json()
        page_repos = data.get("repositories", []) if isinstance(data, dict) else data
        repos.extend([repo for repo in page_repos if isinstance(repo, dict)])
        url = response.links.get("next", {}).get("url")
    return repos, token


async def _list_open_pull_requests(
    *,
    client: httpx.AsyncClient,
    token: str,
    installation_id: int,
    owner: str,
    repo: str,
) -> tuple[list[dict[str, Any]], str]:
    pulls: list[dict[str, Any]] = []
    url: str | None = f"{API_BASE}/repos/{owner}/{repo}/pulls?state=open&per_page={_PER_PAGE}"
    while url:
        response, token = await _github_get_response(
            client,
            url=url,
            token=token,
            installation_id=installation_id,
        )
        data = response.json()
        pulls.extend([pr for pr in data if isinstance(pr, dict)])
        url = response.links.get("next", {}).get("url")
    return pulls, token


def _change_id_for_pr(pr: dict[str, Any]) -> str | None:
    head_sha = ((pr.get("head") or {}).get("sha") or "").strip()
    if head_sha:
        return f"chg_gh_{head_sha[:16]}"
    node_id = str(pr.get("node_id") or "").strip()
    if node_id:
        return f"chg_gh_{node_id[-16:]}"
    number = pr.get("number")
    if number is not None:
        return f"chg_gh_pr_{number}"
    return None


def _raw_git_payload(
    *,
    org_id: int,
    repo: dict[str, Any],
    pr: dict[str, Any],
    installation_id: int,
) -> dict[str, Any]:
    repo_full_name = str(repo.get("full_name") or "")
    actor = ((pr.get("user") or {}).get("login") or "").strip()
    title = str(pr.get("title") or "").strip()
    head_sha = ((pr.get("head") or {}).get("sha") or "").strip()
    change_id = _change_id_for_pr(pr)
    event_time = pr.get("created_at") or pr.get("updated_at")
    return {
        "kind": "pr_open",
        "event_kind": "pull_request.opened",
        "org_id": int(org_id),
        "change_id": change_id,
        "change_id_confidence": 1.0 if change_id else 0.0,
        "repo": repo_full_name,
        "pull_request": {
            "number": pr.get("number"),
            "title": title,
            "body": pr.get("body") or "",
            "user": pr.get("user"),
            "head": pr.get("head"),
            "base": pr.get("base"),
            "html_url": pr.get("html_url"),
            "state": pr.get("state"),
            "merged": pr.get("merged", False),
            "draft": pr.get("draft", False),
            "created_at": pr.get("created_at"),
            "updated_at": pr.get("updated_at"),
        },
        "review": None,
        "alert": None,
        "ref": (pr.get("head") or {}).get("ref"),
        "actor": actor,
        "title": title,
        "summary": title,
        "commit_message": "",
        "files": [],
        "diff": "",
        "pr_body": (pr.get("body") or "")[:4096],
        "head_sha": head_sha,
        "commit_sha": head_sha,
        "event_time": event_time,
        "backfill": True,
        "installation_id": int(installation_id),
        "raw": {
            "action": "opened",
            "installation": {"id": int(installation_id)},
            "repository": repo,
            "pull_request": pr,
        },
    }


async def _github_backfill_prs_async(org_id: int, installation_id: int) -> dict[str, Any]:
    if not brain_flags.enabled:
        return {"status": "skipped", "reason": "brain_disabled", "org_id": org_id}

    token_manager = _get_token_manager()
    if token_manager is None:
        return {"status": "skipped", "reason": "github_app_not_configured", "org_id": org_id}

    loop_id = id(asyncio.get_running_loop())
    producer = await bridge_producer()
    if producer is None:
        return {"status": "skipped", "reason": "brain_producer_unavailable", "org_id": org_id}

    try:
        token = await token_manager.get_installation_token(int(installation_id))
        emitted = 0
        repos_seen = 0
        pull_requests_seen = 0
        errors: list[dict[str, Any]] = []

        async with httpx.AsyncClient(timeout=_GITHUB_TIMEOUT_S) as client:
            repos, token = await _list_installation_repositories(
                client=client,
                token=token,
                installation_id=int(installation_id),
            )
            for repo in repos:
                repos_seen += 1
                full_name = str(repo.get("full_name") or "")
                if "/" not in full_name:
                    continue
                owner, repo_name = full_name.split("/", 1)
                try:
                    pulls, token = await _list_open_pull_requests(
                        client=client,
                        token=token,
                        installation_id=int(installation_id),
                        owner=owner,
                        repo=repo_name,
                    )
                except Exception as exc:
                    logger.warning(
                        "github_pr_backfill.repo_failed org_id=%s installation_id=%s repo=%s err=%s",
                        org_id,
                        installation_id,
                        full_name,
                        type(exc).__name__,
                    )
                    errors.append({"repo": full_name, "error": type(exc).__name__})
                    continue

                pull_requests_seen += len(pulls)
                for pr in pulls:
                    payload = _raw_git_payload(
                        org_id=int(org_id),
                        repo=repo,
                        pr=pr,
                        installation_id=int(installation_id),
                    )
                    await producer.send_and_wait("raw.git", value=payload, key=int(org_id))
                    emitted += 1

                if _BACKFILL_SLEEP_BETWEEN_REPOS_S > 0:
                    await asyncio.sleep(_BACKFILL_SLEEP_BETWEEN_REPOS_S)

        return {
            "status": "ok",
            "org_id": int(org_id),
            "installation_id": int(installation_id),
            "repos_seen": repos_seen,
            "pull_requests_seen": pull_requests_seen,
            "emitted": emitted,
            "errors": errors,
        }
    finally:
        _PRODUCERS_BY_LOOP.pop(loop_id, None)
        try:
            await producer.stop()
        except Exception:
            logger.debug("github_pr_backfill.producer_stop_failed", exc_info=True)


@celery.task(name="tasks.github_backfill_tasks.github_backfill_prs")
def github_backfill_prs(org_id: int, installation_id: int) -> dict[str, Any]:
    """Backfill open GitHub PRs into Brain for one installation."""
    try:
        return asyncio.run(_github_backfill_prs_async(int(org_id), int(installation_id)))
    except Exception as exc:
        logger.exception(
            "github_pr_backfill.failed org_id=%s installation_id=%s",
            org_id,
            installation_id,
        )
        return {
            "status": "error",
            "org_id": int(org_id),
            "installation_id": int(installation_id),
            "error": type(exc).__name__,
        }
