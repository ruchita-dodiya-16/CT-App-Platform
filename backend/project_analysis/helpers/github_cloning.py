"""
Centralized Git clone/fetch for Project Analysis.

Agents never run git directly; all clone/fetch operations are isolated here.
Repos are cloned into project_workspace/{project_id}/repos/{repo_dir_name}/codebase,
where repo_dir_name is the repository's original name (full_name with "/" replaced by "_").
Selected branch is respected; commit SHA is captured for input fingerprinting.

Provider-specific logic (clone URL, git auth env) is delegated to SCMProvider
subclasses — this module never branches on provider name.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import stat
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from git import Repo

from project_analysis.workspace import repos_root
from services.scm_providers import get_scm_provider

logger = logging.getLogger(__name__)

DEFAULT_MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 2.0


def _normalize_provider(provider: str | None) -> str:
    value = (provider or "github").strip().lower()
    if value in {"azure", "azuredevops", "ado"}:
        return "azure_devops"
    return value


def _remove_dir(path: Path) -> None:
    if not path.exists():
        return

    def on_rm_error(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
        except OSError:
            pass
        func(p)

    shutil.rmtree(path, onerror=on_rm_error)


def _write_branch_info(target_dir: Path, provider: str, branch: str, commit_sha: str = "") -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    info_path = target_dir / "branch_info.txt"
    lines = [f"provider: {provider}", f"branch: {branch}"]
    if commit_sha:
        lines.append(f"commit_sha: {commit_sha}")
    info_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _repo_dir_name(full_name: str) -> str:
    if not full_name or not isinstance(full_name, str):
        return "repo"
    return full_name.strip().replace("/", "_") or "repo"


def _capture_commit_sha(codebase_dir: Path) -> str:
    git_dir = codebase_dir / ".git"
    if not git_dir.exists():
        return ""
    try:
        repo = Repo(codebase_dir)
        return (repo.head.commit.hexsha or "").strip()
    except Exception as e:
        logger.warning("Could not read commit SHA from %s: %s", codebase_dir, e)
        return ""


_AUTH_ERROR_KEYWORDS = (
    "authentication",
    "403",
    "401",
    "fatal: could not read",
    "authorization",
    "access denied",
    "permission denied",
    "terminal prompts disabled",
    "invalid credentials",
)


def _is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(kw in msg for kw in _AUTH_ERROR_KEYWORDS)


def clone_one_repository(
    project_id: int,
    repository_id: int,
    repo: Dict[str, Any],
    token: Optional[str],
    *,
    org_id: int | None = None,
    remove_git_after_clone: bool = True,
    max_retries: int = DEFAULT_MAX_RETRIES,
    on_auth_failure: Optional[Callable[[str], Optional[str]]] = None,
) -> Dict[str, Any]:
    """
    Clone a single repository.  Provider-specific behaviour (clone URL,
    git auth env) is delegated to the ``SCMProvider`` registered for the
    repo's provider.  On auth errors the optional *on_auth_failure*
    callback is invoked to refresh the token before retrying.
    """
    full_name = repo.get("full_name") or ""
    if not full_name:
        raise ValueError("Repository must have 'full_name'")
    provider = _normalize_provider(repo.get("provider"))
    branch = (repo.get("selected_branch") or repo.get("default_branch") or "main").strip()
    # Defense in depth: never pass an unsafe ref to GitPython's clone.
    from shared.validation_utils import is_valid_git_ref

    if not is_valid_git_ref(branch):
        raise ValueError(f"Invalid branch name for clone: {branch!r}")
    repo_dir_name = _repo_dir_name(full_name)

    dest_root = repos_root(project_id, org_id=org_id)
    dest_root.mkdir(parents=True, exist_ok=True)
    repo_dir = dest_root / repo_dir_name
    codebase_dir = repo_dir / "codebase"
    repo_dir.mkdir(parents=True, exist_ok=True)
    _remove_dir(codebase_dir)

    scm = get_scm_provider(provider)
    clone_url = scm.get_clone_url(repo)
    current_token = token

    auth_refreshed = False
    last_error: Optional[Exception] = None
    for attempt in range(max_retries):
        clone_env = scm.build_git_auth_env(current_token)
        try:
            Repo.clone_from(clone_url, codebase_dir, branch=branch, env=clone_env)
            break
        except Exception as e:
            last_error = e
            _remove_dir(codebase_dir)

            if _is_auth_error(e) and not auth_refreshed and on_auth_failure:
                logger.warning(
                    "Clone auth failure for %s (attempt %s/%s): %s — requesting token refresh",
                    full_name,
                    attempt + 1,
                    max_retries,
                    e,
                )
                try:
                    refreshed_token = on_auth_failure(provider)
                    if refreshed_token and refreshed_token != current_token:
                        current_token = refreshed_token
                        auth_refreshed = True
                        logger.info("Token refreshed for %s; retrying clone", full_name)
                        time.sleep(RETRY_DELAY_SECONDS)
                        continue
                except Exception as refresh_err:
                    logger.warning("Token refresh callback failed: %s", refresh_err)

            if attempt < max_retries - 1:
                time.sleep(RETRY_DELAY_SECONDS)
                logger.warning(
                    "Clone attempt %s/%s failed for %s: %s; retrying...",
                    attempt + 1,
                    max_retries,
                    full_name,
                    e,
                )
            else:
                logger.error("Clone failed for %s after %s attempts: %s", full_name, max_retries, e)
                raise last_error

    commit_sha = _capture_commit_sha(codebase_dir)

    if remove_git_after_clone:
        git_dir = codebase_dir / ".git"
        if git_dir.exists():
            _remove_dir(git_dir)

    _write_branch_info(repo_dir, provider, branch, commit_sha)

    return {
        "full_name": full_name,
        "provider": provider,
        "branch": branch,
        "commit_sha": commit_sha,
        "workspace_path": str(repo_dir),
        "codebase_path": str(codebase_dir),
        "repository_id": repository_id,
        "repo_dir_name": repo_dir_name,
    }


# --------------------------------------------------------------------- #
#  Batch cloning for entire project                                      #
# --------------------------------------------------------------------- #


def _run_async(coro):
    """Run an async coroutine from sync context, handling nested event loops."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=60)
    return asyncio.run(coro)


async def clone_project_repositories(
    project_id: int,
    user_id: int,
    repositories: List[Dict[str, Any]],
    get_token_for_provider: Optional[Any] = None,
    *,
    org_id: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> List[Dict[str, Any]]:
    """
    Clone all project repositories.  Token resolution and refresh are
    delegated to *get_token_for_provider* (typically
    ``AuthService.get_user_token_fresh``).  On clone auth failures the
    cached token is evicted and re-fetched, which triggers the OAuth
    refresh flow if the provider supports it.
    """
    if get_token_for_provider is None:

        async def _no_token(_uid: int, _prov: str) -> Optional[str]:
            await asyncio.sleep(0)
            return None

        get_token_for_provider = _no_token

    destination = repos_root(project_id, org_id=org_id)
    destination.mkdir(parents=True, exist_ok=True)

    tokens_cache: Dict[tuple[str, int], Optional[str]] = {}
    active_user_for_provider: Dict[str, int] = {}

    cloned: List[Dict[str, Any]] = []
    for repo in repositories:
        repository_id = int(repo.get("project_repo_id") or repo.get("id") or 0)
        if repository_id <= 0:
            repository_id = len(cloned) + 1
        provider = _normalize_provider(repo.get("provider"))
        candidate_user_ids: List[int] = []
        preferred_user_id = int(repo.get("token_user_id") or 0)
        if preferred_user_id > 0:
            candidate_user_ids.append(preferred_user_id)
        if user_id > 0 and user_id not in candidate_user_ids:
            candidate_user_ids.append(user_id)

        token: Optional[str] = None
        for candidate_user_id in candidate_user_ids:
            cache_key = (provider, candidate_user_id)
            if cache_key not in tokens_cache:
                try:
                    tokens_cache[cache_key] = await get_token_for_provider(candidate_user_id, provider)
                except Exception as e:
                    logger.warning(
                        "Could not get token for provider %s and user %s: %s",
                        provider,
                        candidate_user_id,
                        e,
                    )
                    tokens_cache[cache_key] = None
            token = tokens_cache.get(cache_key)
            if token:
                active_user_for_provider[provider] = candidate_user_id
                break

        def _on_auth_failure(
            failed_provider: str, _uid=active_user_for_provider.get(provider, user_id)
        ) -> Optional[str]:
            """Evict cached token, force-refresh via OAuth, return new token.
            The force_refresh flag ensures the provider's refresh_token flow
            runs even if the stored expires_at hasn't passed yet."""
            cache_key = (failed_provider, _uid)
            tokens_cache.pop(cache_key, None)
            try:
                fresh = _run_async(get_token_for_provider(_uid, failed_provider, force_refresh=True))
            except TypeError:
                # Fallback if caller doesn't accept force_refresh kwarg
                fresh = _run_async(get_token_for_provider(_uid, failed_provider))
            if fresh:
                tokens_cache[cache_key] = fresh
                logger.info("Refreshed token for provider=%s user=%s", failed_provider, _uid)
            return fresh

        result = clone_one_repository(
            project_id,
            repository_id,
            repo,
            token,
            org_id=org_id,
            max_retries=max_retries,
            on_auth_failure=_on_auth_failure,
        )
        if repo.get("org_repository_id") is not None:
            result["org_repository_id"] = repo["org_repository_id"]
        cloned.append(result)

    return cloned
