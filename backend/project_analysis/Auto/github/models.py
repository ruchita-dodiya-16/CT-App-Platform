"""Typed data models for AutoFix GitHub integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class GitHubCredentials:
    """Pre-fetched credential snapshot passed into the sync engine layer.

    Resolved once in async context (Celery / orchestrator) via
    ``GitHubCredentialProvider``, then threaded into ``GitHubClient``.
    """

    token: str
    owner: str
    repo: str
    base_branch: str = "main"
    credential_source: str = "installation_token"

    def safe_repr(self) -> str:
        return f"GitHubCredentials(owner={self.owner!r}, repo={self.repo!r}, base_branch={self.base_branch!r})"

    def __repr__(self) -> str:
        return self.safe_repr()


@dataclass(frozen=True)
class PullRequestInfo:
    """Normalized PR metadata returned by ``GitHubClient``."""

    number: int
    url: str
    head_sha: str = ""
    head_branch: str = ""
    base_branch: str = ""
    state: str = "open"
    created_new: bool = False
    title: str = ""
    body: str = ""

    def to_safe_dict(self) -> dict[str, Any]:
        return {
            "pr_number": self.number,
            "pr_url": self.url,
            "head_sha": self.head_sha,
            "head_branch": self.head_branch,
            "base_branch": self.base_branch,
            "state": self.state,
            "created_new": self.created_new,
        }


@dataclass(frozen=True)
class CheckRunSummary:
    """Single check run for watchdog readiness (T4)."""

    name: str
    status: str
    conclusion: str = ""
    details_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "conclusion": self.conclusion,
            "details_url": self.details_url,
        }


@dataclass(frozen=True)
class CombinedStatusSummary:
    """Commit combined status for watchdog readiness (T4)."""

    state: str
    total_count: int = 0
    statuses: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "total_count": self.total_count,
            "statuses": list(self.statuses),
        }
