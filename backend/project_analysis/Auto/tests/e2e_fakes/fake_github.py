"""Fake GitHub client for E2E AutoFix tests.

In-memory store for branches, PRs, and merge SHAs.
Implements the methods used by PRCreator and AutoFixRevertService.
"""

from __future__ import annotations

import hashlib
import itertools
from typing import Any

from project_analysis.Auto.github.models import GitHubCredentials, PullRequestInfo


_PR_COUNTER = itertools.count(start=100)
_SHA_COUNTER = itertools.count(start=1)


def _fake_sha(label: str = "") -> str:
    n = next(_SHA_COUNTER)
    raw = f"{label}_{n}"
    return hashlib.sha1(raw.encode()).hexdigest()


class FakeGitHubClient:
    """Deterministic, in-memory GitHub client substitute.

    Records all calls for assertion in tests.
    """

    def __init__(
        self,
        owner: str = "test-org",
        repo: str = "test-repo",
        base_branch: str = "main",
        *,
        ci_state: str = "success",
        fail_merge: bool = False,
        fail_pr_create: bool = False,
    ) -> None:
        self._creds = GitHubCredentials(
            token="ghs_fake_e2e_token",
            owner=owner,
            repo=repo,
            base_branch=base_branch,
        )
        self._ci_state = ci_state
        self._fail_merge = fail_merge
        self._fail_pr_create = fail_pr_create

        # State
        self._branches: dict[str, str] = {"main": _fake_sha("head")}
        self._prs: dict[int, dict[str, Any]] = {}
        self._branch_to_pr: dict[str, int] = {}
        self._reverted: dict[str, dict[str, Any]] = {}
        self._comments: dict[int, list[str]] = {}
        self._labels: dict[int, list[str]] = {}

        # Call log
        self.calls: list[dict[str, Any]] = []

    # ── Properties expected by engine ───────────────────────────────────

    @property
    def owner(self) -> str:
        return self._creds.owner

    @property
    def repo(self) -> str:
        return self._creds.repo

    @property
    def base_branch(self) -> str:
        return self._creds.base_branch

    # ── Branch / commit ops ─────────────────────────────────────────────

    def create_branch(self, branch: str, sha: str) -> dict[str, Any]:
        self.calls.append({"method": "create_branch", "branch": branch, "sha": sha})
        self._branches[branch] = sha
        return {"ref": f"refs/heads/{branch}", "sha": sha}

    def get_ref_sha(self, branch: str) -> str:
        return self._branches.get(branch, "")

    def push_commit(
        self,
        branch: str,
        *,
        tree_sha: str = "",
        message: str = "",
        parent_sha: str = "",
        **kwargs: Any,
    ) -> dict[str, Any]:
        sha = _fake_sha(f"commit_{branch}")
        self.calls.append({"method": "push_commit", "branch": branch, "sha": sha})
        self._branches[branch] = sha
        return {"sha": sha}

    def get_or_create_branch(self, branch: str, base: str | None = None) -> str:
        if branch not in self._branches:
            base_sha = self._branches.get(base or self.base_branch, _fake_sha("base"))
            self._branches[branch] = base_sha
        return self._branches[branch]

    # ── PR operations ────────────────────────────────────────────────────

    def find_open_pr(self, head: str, base: str | None = None) -> PullRequestInfo | None:
        pr_num = self._branch_to_pr.get(head)
        if pr_num is None:
            return None
        pr = self._prs.get(pr_num, {})
        if pr.get("state") == "open":
            return PullRequestInfo(
                number=pr_num,
                url=pr.get("url", ""),
                head_sha=pr.get("head_sha", ""),
                head_branch=head,
                base_branch=base or self.base_branch,
                state="open",
                title=pr.get("title", ""),
                body=pr.get("body", ""),
            )
        return None

    def create_pr(self, head: str, base: str, title: str, body: str) -> PullRequestInfo:
        self.calls.append({"method": "create_pr", "head": head, "base": base, "title": title})
        if self._fail_pr_create:
            from project_analysis.Auto.github.errors import GitHubPRCreationError
            raise GitHubPRCreationError(detail="Fake: PR creation disabled")
        pr_num = next(_PR_COUNTER)
        url = f"https://github.com/{self.owner}/{self.repo}/pull/{pr_num}"
        head_sha = self._branches.get(head, _fake_sha(f"pr_{pr_num}"))
        self._prs[pr_num] = {
            "number": pr_num,
            "url": url,
            "head_sha": head_sha,
            "head_branch": head,
            "base_branch": base,
            "state": "open",
            "title": title,
            "body": body,
        }
        self._branch_to_pr[head] = pr_num
        return PullRequestInfo(
            number=pr_num,
            url=url,
            head_sha=head_sha,
            head_branch=head,
            base_branch=base,
            state="open",
            created_new=True,
            title=title,
        )

    def create_or_get_pr(self, head: str, base: str, title: str, body: str) -> PullRequestInfo:
        existing = self.find_open_pr(head, base)
        if existing is not None:
            return existing
        return self.create_pr(head, base, title, body)

    def get_pull(self, pr_number: int) -> PullRequestInfo:
        pr = self._prs.get(pr_number)
        if not pr:
            raise ValueError(f"PR #{pr_number} not found in FakeGitHubClient")
        return PullRequestInfo(
            number=pr["number"],
            url=pr["url"],
            head_sha=pr.get("head_sha", ""),
            head_branch=pr.get("head_branch", ""),
            base_branch=pr.get("base_branch", self.base_branch),
            state=pr.get("state", "open"),
            title=pr.get("title", ""),
            body=pr.get("body", ""),
        )

    def get_pr_head_sha(self, pr_number: int) -> str:
        return self._prs.get(pr_number, {}).get("head_sha", "")

    def merge_pr(
        self,
        pr_number: int,
        *,
        merge_method: str = "squash",
        commit_title: str = "",
    ) -> dict[str, Any]:
        self.calls.append({"method": "merge_pr", "pr_number": pr_number})
        if self._fail_merge:
            return {"merge_status": "failed", "merge_error": "Fake: merge blocked", "merged": False}
        if self._ci_state not in ("success", ""):
            return {
                "merge_status": "failed",
                "merge_error": f"CI state is {self._ci_state!r}, merge blocked",
                "merged": False,
                "http_status": 409,
            }
        pr = self._prs.get(pr_number)
        if not pr:
            return {"merge_status": "failed", "merge_error": "PR not found", "merged": False}
        sha = _fake_sha(f"merge_{pr_number}")
        pr["state"] = "merged"
        pr["merge_sha"] = sha
        self._branches[pr.get("base_branch", self.base_branch)] = sha
        return {"merge_status": "merged", "merge_sha": sha, "merged": True}

    def get_pr_merge_commit_sha(self, pr_number: int) -> str:
        return self._prs.get(pr_number, {}).get("merge_sha", "")

    def revert_pull_request(
        self,
        pr_number: int,
        *,
        title: str = "",
        body: str = "",
    ) -> dict[str, Any]:
        self.calls.append({"method": "revert_pull_request", "pr_number": pr_number})
        key = str(pr_number)
        if key in self._reverted:
            return self._reverted[key]
        revert_num = next(_PR_COUNTER)
        url = f"https://github.com/{self.owner}/{self.repo}/pull/{revert_num}"
        result = {
            "revert_status": "revert_pr_opened",
            "revert_pr_url": url,
            "revert_pr_number": revert_num,
            "revert_branch": f"revert-{pr_number}",
            "revert_error": "",
        }
        self._reverted[key] = result
        return result

    def revert_merge(self, sha: str, branch: str | None = None) -> dict[str, Any]:
        self.calls.append({"method": "revert_merge", "sha": sha})
        if not sha:
            return {"revert_status": "failed", "revert_error": "missing sha"}
        revert_sha = _fake_sha(f"revert_{sha}")
        return {"revert_status": "reverted", "revert_sha": revert_sha, "original_sha": sha}

    def is_commit_on_branch(self, sha: str, branch: str | None = None) -> bool:
        branch = branch or self.base_branch
        return self._branches.get(branch) == sha

    def get_combined_status(self, sha: str) -> dict[str, Any]:
        return {"state": self._ci_state, "total_count": 1}

    def list_check_runs(self, sha: str) -> list[dict[str, Any]]:
        conclusion = "success" if self._ci_state == "success" else "failure"
        return [{"name": "ci/test", "status": "completed", "conclusion": conclusion}]

    def add_comment(self, pr_number: int, body: str) -> dict[str, Any]:
        self.calls.append({"method": "add_comment", "pr_number": pr_number})
        self._comments.setdefault(pr_number, []).append(body)
        return {"id": 1}

    def add_labels(self, pr_number: int, labels: list[str]) -> list[dict[str, Any]]:
        self.calls.append({"method": "add_labels", "pr_number": pr_number, "labels": labels})
        self._labels.setdefault(pr_number, []).extend(labels)
        return [{"name": l} for l in labels]

    def create_pr_comment(self, pr_number: int, *, body: str) -> dict[str, Any]:
        return self.add_comment(pr_number, body)

    # ── Inspection helpers ───────────────────────────────────────────────

    def pr_count(self) -> int:
        return len(self._prs)

    def merged_prs(self) -> list[dict[str, Any]]:
        return [p for p in self._prs.values() if p.get("state") == "merged"]

    def open_prs(self) -> list[dict[str, Any]]:
        return [p for p in self._prs.values() if p.get("state") == "open"]

    def pr_titles(self) -> list[str]:
        return [p.get("title", "") for p in self._prs.values()]

    def call_methods(self) -> list[str]:
        return [c["method"] for c in self.calls]
