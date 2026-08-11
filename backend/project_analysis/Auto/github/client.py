"""Native GitHub API client for AutoFix PR and check/status operations."""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Callable

import httpx

from project_analysis.Auto.github.config import GitHubClientConfig
from project_analysis.Auto.github.errors import (
    GitHubAutoFixError,
    GitHubPermissionError,
    GitHubPRCreationError,
    GitHubRateLimitError,
    GitHubRepositoryNotFoundError,
    GitHubTransientError,
    GitHubValidationError,
)
from project_analysis.Auto.github.models import (
    CheckRunSummary,
    CombinedStatusSummary,
    GitHubCredentials,
    PullRequestInfo,
)
from project_analysis.Auto.github.redaction import redact_token

logger = logging.getLogger(__name__)

_API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


class GitHubClient:
    """Sync GitHub REST client for AutoFix operations.

    Receives a pre-fetched ``GitHubCredentials`` snapshot (resolved in async
    context).  All methods are synchronous — safe to call from the sync
    ``AutoFixEngine`` layer.
    """

    def __init__(
        self,
        credentials: GitHubCredentials,
        config: GitHubClientConfig | None = None,
        *,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._creds = credentials
        self._config = config or GitHubClientConfig()
        self._sleep = sleep_fn or time.sleep

    @property
    def owner(self) -> str:
        return self._creds.owner

    @property
    def repo(self) -> str:
        return self._creds.repo

    @property
    def base_branch(self) -> str:
        return self._creds.base_branch

    # ── PR operations ─────────────────────────────────────────────────

    def find_open_pr(self, head: str, base: str | None = None) -> PullRequestInfo | None:
        """Find an open PR for *head* branch against *base*."""
        base = base or self._creds.base_branch
        head_param = head if ":" in head else f"{self._creds.owner}:{head}"
        params: dict[str, str] = {"head": head_param, "base": base, "state": "open", "per_page": "1"}
        data = self._request("GET", f"/repos/{self.owner}/{self.repo}/pulls", params=params)
        if not isinstance(data, list) or not data:
            return None
        pr = data[0]
        return _parse_pr(pr, created_new=False)

    def create_pr(self, head: str, base: str, title: str, body: str) -> PullRequestInfo:
        """Create a new pull request."""
        payload = {"head": head, "base": base, "title": title, "body": body}
        try:
            data = self._request("POST", f"/repos/{self.owner}/{self.repo}/pulls", json_body=payload)
        except GitHubValidationError as exc:
            raise GitHubPRCreationError(detail=str(exc)) from exc
        return _parse_pr(data, created_new=True)

    def create_or_get_pr(self, head: str, base: str, title: str, body: str) -> PullRequestInfo:
        """Idempotent: return existing open PR or create a new one."""
        existing = self.find_open_pr(head, base)
        if existing is not None:
            return existing
        return self.create_pr(head, base, title, body)

    def add_comment(self, pr_number: int, body: str) -> dict[str, Any]:
        """Post an issue comment on *pr_number*."""
        return self._request(
            "POST",
            f"/repos/{self.owner}/{self.repo}/issues/{pr_number}/comments",
            json_body={"body": body},
        )

    def add_labels(self, pr_number: int, labels: list[str]) -> list[dict[str, Any]]:
        """Add labels to *pr_number* (creates labels if they don't exist)."""
        return self._request(
            "POST",
            f"/repos/{self.owner}/{self.repo}/issues/{pr_number}/labels",
            json_body={"labels": labels},
        )

    def close_pr(self, pr_number: int) -> PullRequestInfo:
        """Close an open PR."""
        data = self._request(
            "PATCH",
            f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}",
            json_body={"state": "closed"},
        )
        return _parse_pr(data, created_new=False)

    def get_pull(self, pr_number: int) -> PullRequestInfo:
        """Get PR metadata by number."""
        data = self._request("GET", f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}")
        return _parse_pr(data, created_new=False)

    def get_pr_head_sha(self, pr_number: int) -> str:
        """Return the current head SHA of *pr_number*."""
        pr = self.get_pull(pr_number)
        return pr.head_sha

    def merge_pr(
        self,
        pr_number: int,
        *,
        merge_method: str = "squash",
        commit_title: str = "",
    ) -> dict[str, Any]:
        """Squash-merge (or merge/rebase) an open pull request.

        Returns a dict with ``merge_status`` (``merged`` | ``failed``), optional
        ``merge_sha``, and ``merge_error`` on failure.  Does not raise on 409
        merge conflicts / branch protection blocks — callers decide how to proceed.
        """
        payload: dict[str, Any] = {"merge_method": merge_method}
        if commit_title:
            payload["commit_title"] = commit_title
        try:
            data = self._request(
                "PUT",
                f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}/merge",
                json_body=payload,
            )
            sha = str(data.get("sha") or "") if isinstance(data, dict) else ""
            return {"merge_status": "merged", "merge_sha": sha, "merged": True}
        except GitHubAutoFixError as exc:
            detail = getattr(exc, "detail", None) or str(exc)
            if exc.http_status in (409, 422, 405):
                logger.warning(
                    "PR #%s merge failed (%s): %s",
                    pr_number,
                    exc.http_status,
                    detail,
                )
                return {
                    "merge_status": "failed",
                    "merge_error": detail,
                    "merged": False,
                    "http_status": exc.http_status,
                }
            raise

    def revert_merge(self, sha: str, branch: str | None = None) -> dict[str, Any]:
        """Revert a single squash-merge commit on *branch* via the Git Data API.

        Works when *sha* is the current HEAD of *branch* (typical immediately after
        autofix squash merges).  Creates a new revert commit (never force-pushes).
        """
        branch = branch or self.base_branch
        ref_path = f"/repos/{self.owner}/{self.repo}/git/ref/heads/{branch}"
        ref = self._request("GET", ref_path)
        head_sha = str((ref.get("object") or {}).get("sha") or "")

        if not head_sha:
            return {"revert_status": "failed", "revert_error": "could not resolve branch HEAD"}

        if head_sha != sha:
            return {
                "revert_status": "skipped",
                "revert_error": (
                    f"branch HEAD ({head_sha[:7]}) is not the merge commit ({sha[:7]}); manual revert may be required"
                ),
            }

        commit = self._request("GET", f"/repos/{self.owner}/{self.repo}/git/commits/{sha}")
        parents = commit.get("parents") or []
        if not parents:
            return {"revert_status": "failed", "revert_error": "commit has no parent"}
        parent_sha = str(parents[0].get("sha") or "")
        parent = self._request("GET", f"/repos/{self.owner}/{self.repo}/git/commits/{parent_sha}")

        new_commit = self._request(
            "POST",
            f"/repos/{self.owner}/{self.repo}/git/commits",
            json_body={
                "message": f"Revert autofix squash {sha[:7]}",
                "tree": parent["tree"]["sha"],
                "parents": [head_sha],
            },
        )
        new_sha = str(new_commit.get("sha") or "")
        self._request(
            "PATCH",
            ref_path,
            json_body={"sha": new_sha, "force": False},
        )
        return {
            "revert_status": "reverted",
            "revert_sha": new_sha,
            "original_sha": sha,
        }

    def is_commit_on_branch(self, sha: str, branch: str | None = None) -> bool:
        """Return True if *sha* is an ancestor of the current *branch* HEAD."""
        branch = branch or self.base_branch
        try:
            ref = self._request("GET", f"/repos/{self.owner}/{self.repo}/git/ref/heads/{branch}")
            head_sha = str((ref.get("object") or {}).get("sha") or "")
            if not head_sha:
                return False
            if head_sha == sha:
                return True
            data = self._request(
                "GET",
                f"/repos/{self.owner}/{self.repo}/compare/{sha}...{head_sha}",
            )
            status = str(data.get("status") or "")
            return status in {"behind", "identical"}
        except GitHubAutoFixError:
            return False

    def get_pr_merge_commit_sha(self, pr_number: int) -> str:
        """Return the merge commit SHA for a merged PR, or '' on failure.

        Falls back to the GitHub pull request ``merge_commit_sha`` field
        when the merge API response did not include it.
        """
        try:
            data = self._request("GET", f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}")
            if not isinstance(data, dict):
                return ""
            return str(data.get("merge_commit_sha") or "")
        except GitHubAutoFixError as exc:
            logger.debug("get_pr_merge_commit_sha failed for PR #%s: %s", pr_number, exc)
            return ""

    def revert_pull_request(
        self,
        pr_number: int,
        *,
        title: str = "",
        body: str = "",
    ) -> dict[str, Any]:
        """Open a revert PR for a merged pull request using the GitHub Revert API.

        Uses ``POST /repos/{owner}/{repo}/pulls/{pr_number}/revert`` (official
        GitHub endpoint).  Creates a new revert branch and opens a draft PR —
        never rewrites history or force-pushes.

        Returns a dict with keys:
          ``revert_status``  – ``revert_pr_opened`` | ``failed``
          ``revert_pr_url``  – URL of the new revert PR
          ``revert_pr_number`` – PR number of the revert PR
          ``revert_branch``  – name of the new revert branch
          ``revert_error``   – error detail on failure
        """
        payload: dict[str, Any] = {}
        if title:
            payload["title"] = title
        if body:
            payload["body"] = body

        try:
            data = self._request(
                "POST",
                f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}/revert",
                json_body=payload or None,
            )
            if not isinstance(data, dict):
                return {
                    "revert_status": "failed",
                    "revert_error": "unexpected response type from GitHub revert API",
                }
            pr_url = str(data.get("url") or data.get("html_url") or "")
            pr_num = int(data.get("number") or 0)
            branch = str((data.get("head") or {}).get("ref") or data.get("head_branch") or "")
            return {
                "revert_status": "revert_pr_opened",
                "revert_pr_url": pr_url,
                "revert_pr_number": pr_num,
                "revert_branch": branch,
            }
        except GitHubAutoFixError as exc:
            detail = getattr(exc, "detail", None) or str(exc)
            if exc.http_status == 422:
                logger.warning(
                    "GitHub revert API returned 422 for PR #%s — may already be reverted: %s",
                    pr_number,
                    detail,
                )
                return {"revert_status": "failed", "revert_error": f"github_422: {detail}"}
            logger.warning("revert_pull_request failed for PR #%s: %s", pr_number, detail)
            return {"revert_status": "failed", "revert_error": detail}

    # ── Git Data / Contents API (used when no local .git is available) ──

    def get_branch_head_sha(self, branch: str) -> str:
        """Return the HEAD commit SHA of *branch*. Empty string on failure."""
        try:
            ref = self._request("GET", f"/repos/{self.owner}/{self.repo}/git/ref/heads/{branch}")
            return str((ref.get("object") or {}).get("sha") or "")
        except GitHubAutoFixError:
            return ""

    def create_branch_from_sha(self, new_branch: str, sha: str) -> bool:
        """Create *new_branch* pointing at *sha* via the Git Refs API.

        Returns True on success, False if the branch already exists (idempotent),
        and raises on other errors.
        """
        try:
            self._request(
                "POST",
                f"/repos/{self.owner}/{self.repo}/git/refs",
                json_body={"ref": f"refs/heads/{new_branch}", "sha": sha},
            )
            return True
        except GitHubValidationError:
            # 422 usually means the ref already exists — treat as idempotent.
            return False

    def get_file_meta(self, path: str, ref: str) -> tuple[str, str]:
        """Return (raw_content, blob_sha) for *path* at *ref*.

        The raw content is decoded from base64.  Returns ('', '') when the
        file is not found or any error occurs.
        """
        import base64

        try:
            data = self._request(
                "GET",
                f"/repos/{self.owner}/{self.repo}/contents/{path}",
                params={"ref": ref},
            )
            if not isinstance(data, dict):
                return "", ""
            b64 = str(data.get("content") or "").replace("\n", "")
            content = base64.b64decode(b64).decode("utf-8", errors="replace") if b64 else ""
            sha = str(data.get("sha") or "")
            return content, sha
        except GitHubAutoFixError:
            return "", ""

    def put_file(
        self,
        path: str,
        message: str,
        content: str,
        branch: str,
        sha: str = "",
    ) -> bool:
        """Create or update *path* on *branch* via the Contents API.

        *content* is the raw (UTF-8) file body — this method handles
        base64 encoding internally.  Supply *sha* when updating an existing
        file (GitHub requires it); omit or pass '' when creating a new file.
        Returns True on success, False otherwise.
        """
        import base64

        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        body: dict[str, Any] = {
            "message": message,
            "content": encoded,
            "branch": branch,
        }
        if sha:
            body["sha"] = sha
        try:
            self._request(
                "PUT",
                f"/repos/{self.owner}/{self.repo}/contents/{path}",
                json_body=body,
            )
            return True
        except GitHubAutoFixError as exc:
            logger.warning("put_file failed for %s on branch %s: %s", path, branch, exc)
            return False

    # ── Check / status operations (T4 watchdog readiness) ─────────────

    def get_check_runs(self, ref: str) -> list[CheckRunSummary]:
        """List check runs for a git ref (SHA or branch)."""
        data = self._request("GET", f"/repos/{self.owner}/{self.repo}/commits/{ref}/check-runs")
        runs = data.get("check_runs", []) if isinstance(data, dict) else []
        return [
            CheckRunSummary(
                name=str(r.get("name", "")),
                status=str(r.get("status", "")),
                conclusion=str(r.get("conclusion") or ""),
                details_url=str(r.get("details_url") or ""),
            )
            for r in runs
            if isinstance(r, dict)
        ]

    def get_combined_status(self, ref: str) -> CombinedStatusSummary:
        """Get combined commit status for a git ref."""
        data = self._request("GET", f"/repos/{self.owner}/{self.repo}/commits/{ref}/status")
        statuses = []
        for s in data.get("statuses", []) if isinstance(data, dict) else []:
            if isinstance(s, dict):
                statuses.append(
                    {
                        "context": s.get("context", ""),
                        "state": s.get("state", ""),
                        "target_url": s.get("target_url", ""),
                    }
                )
        return CombinedStatusSummary(
            state=str(data.get("state", "unknown")) if isinstance(data, dict) else "unknown",
            total_count=int(data.get("total_count", 0)) if isinstance(data, dict) else 0,
            statuses=statuses,
        )

    def get_pr_ci_status(self, pr_number: int) -> str:
        """Return a simple CI status string for an open PR.

        Returns one of: ``"pass"``, ``"fail"``, ``"pending"``, ``"unknown"``.
        Queries the PR's head SHA and derives combined status from check-runs
        and commit statuses.  Never raises — returns ``"unknown"`` on any error.
        """
        try:
            pr_data = self._request("GET", f"/repos/{self.owner}/{self.repo}/pulls/{pr_number}")
            if not isinstance(pr_data, dict):
                return "unknown"
            head_sha = str(pr_data.get("head", {}).get("sha") or "")
            if not head_sha:
                return "unknown"

            combined = self.get_combined_status(head_sha)
            if combined.state == "failure":
                return "fail"
            if combined.state == "success":
                # Still check check-runs below.
                pass

            runs = self.get_check_runs(head_sha)
            if not runs and combined.state == "unknown":
                return "unknown"

            conclusions = [r.conclusion for r in runs if r.conclusion]
            statuses = [r.status for r in runs]

            if any(c in ("failure", "timed_out", "action_required") for c in conclusions):
                return "fail"
            if any(s == "in_progress" for s in statuses) or any(c == "" for c in conclusions if not c):
                return "pending"
            if combined.state in ("success", "pending"):
                return "pass" if combined.state == "success" else "pending"
            return "pass"
        except Exception as exc:
            logger.debug("get_pr_ci_status failed for PR #%s: %s", pr_number, exc)
            return "unknown"

    def create_pr_comment(self, pr_number: int, *, body: str) -> dict[str, Any]:
        """Post an issue comment on a pull request.

        Returns the created comment dict on success.  Never raises — on failure
        logs a warning and returns an empty dict.
        """
        try:
            return self._request(
                "POST",
                f"/repos/{self.owner}/{self.repo}/issues/{pr_number}/comments",
                json_body={"body": body},
            )
        except Exception as exc:
            logger.warning("create_pr_comment failed for PR #%s: %s", pr_number, exc)
            return {}

    # ── Internal request machinery ────────────────────────────────────

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self._config.api_base_url}{path}"
        headers = {
            **_API_HEADERS,
            "Authorization": f"Bearer {self._creds.token}",
        }

        last_exc: Exception | None = None
        for attempt in range(self._config.max_retries):
            try:
                resp = httpx.request(
                    method,
                    url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    timeout=self._config.timeout_seconds,
                )
            except httpx.HTTPError as exc:
                last_exc = GitHubTransientError(detail=redact_token(str(exc)))
                logger.warning(
                    "GitHub API network error (attempt %d/%d): %s %s",
                    attempt + 1,
                    self._config.max_retries,
                    method,
                    path,
                )
                self._backoff(attempt)
                continue

            if resp.status_code < 400:
                return resp.json() if resp.content else {}

            last_exc = self._classify_error(resp, method, path)
            if not isinstance(last_exc, GitHubAutoFixError) or not last_exc.retryable:
                raise last_exc

            logger.warning(
                "GitHub API retryable error %d (attempt %d/%d): %s %s",
                resp.status_code,
                attempt + 1,
                self._config.max_retries,
                method,
                path,
            )
            if isinstance(last_exc, GitHubRateLimitError) and last_exc.retry_after:
                self._sleep(min(last_exc.retry_after, self._config.max_delay_seconds))
            else:
                self._backoff(attempt)

        raise last_exc  # type: ignore[misc]

    def _backoff(self, attempt: int) -> None:
        delay = min(
            self._config.base_delay_seconds * (2**attempt) + random.uniform(0, 0.5),
            self._config.max_delay_seconds,
        )
        self._sleep(delay)

    def _classify_error(self, resp: httpx.Response, method: str, path: str) -> GitHubAutoFixError:
        status = resp.status_code
        try:
            body = resp.json()
            message = str(body.get("message", ""))[:200]
        except Exception:
            message = resp.text[:200] if resp.text else ""
        message = redact_token(message)

        log_msg = "GitHub API %d %s %s: %s"
        logger.info(log_msg, status, method, path, message)

        if status == 401:
            return GitHubPermissionError(self.owner, self.repo, detail="Token invalid or expired (401).")
        if status == 403:
            retry_after = _parse_retry_after(resp)
            if "rate limit" in message.lower() or retry_after is not None:
                return GitHubRateLimitError(retry_after=retry_after)
            return GitHubPermissionError(self.owner, self.repo, detail=message)
        if status == 404:
            return GitHubRepositoryNotFoundError(self.owner, self.repo)
        if status == 409:
            return GitHubAutoFixError(
                message or "Merge conflict or branch protection blocked merge (409).",
                http_status=409,
                operation=f"{method} {path}",
                retryable=False,
            )
        if status == 405:
            return GitHubAutoFixError(
                message or "Method not allowed (405).",
                http_status=405,
                operation=f"{method} {path}",
                retryable=False,
            )
        if status == 422:
            return GitHubValidationError(detail=message)
        if status == 429:
            retry_after = _parse_retry_after(resp)
            return GitHubRateLimitError(retry_after=retry_after)
        if status >= 500:
            return GitHubTransientError(detail=message, http_status=status)

        return GitHubAutoFixError(
            f"Unexpected GitHub API error {status}: {message}",
            http_status=status,
            operation=f"{method} {path}",
        )


def _parse_retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("Retry-After")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return None


def _parse_pr(data: dict[str, Any], *, created_new: bool) -> PullRequestInfo:
    head = data.get("head") or {}
    base = data.get("base") or {}
    return PullRequestInfo(
        number=int(data.get("number", 0)),
        url=str(data.get("html_url") or ""),
        head_sha=str(head.get("sha") or ""),
        head_branch=str(head.get("ref") or ""),
        base_branch=str(base.get("ref") or ""),
        state=str(data.get("state") or "open"),
        created_new=created_new,
        title=str(data.get("title") or ""),
        body=str(data.get("body") or ""),
    )
