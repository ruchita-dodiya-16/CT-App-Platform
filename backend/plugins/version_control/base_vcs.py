"""Base class for version-control plugins."""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, Dict, List, Mapping, Optional

from plugins.base import BasePlugin
from plugins.categories import PluginCategory


class BaseVCSPlugin(BasePlugin):
    """Shared interface for all version-control providers."""

    category = PluginCategory.VERSION_CONTROL

    # ── Repository & branch operations (abstract) ─────────────────────────────

    @abstractmethod
    async def list_repositories(self, token: str, query_params: Mapping[str, str]) -> List[Dict[str, Any]]:
        """Return repositories visible to the authenticated user."""
        ...

    @abstractmethod
    async def list_branches(self, token: str, repository: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return branches for a repository."""
        ...

    @abstractmethod
    def normalize_repo(self, provider_repo: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize a provider-specific repo payload to a standard dict."""
        ...

    @abstractmethod
    def get_clone_url(self, repo: Dict[str, Any]) -> str:
        """Build the HTTPS clone URL for *repo*."""
        ...

    @abstractmethod
    def build_git_auth_env(self, token: Optional[str]) -> Dict[str, str]:
        """Return env-var dict for authenticated ``git clone``."""
        ...

    # ── Phase 2: Metrics Engine operations ─────────────────────────

    async def get_pr_reviews(
        self,
        token: str,
        owner: str,
        repo: str,
        pr_number: int,
    ) -> List[Dict[str, Any]]:
        """Fetch the review timeline for a pull request.

        Returns a list of normalised review dicts::

            {
                "reviewer": str,
                "state": "approved" | "changes_requested"
                         | "commented" | "dismissed",
                "submitted_at": str,   # ISO-8601
                "body": str | None,
                "comments_count": int,
            }

        Default implementation returns an empty list so providers that
        have not implemented this yet degrade gracefully.
        """
        return []

    async def get_deployment_events(
        self,
        token: str,
        owner: str,
        repo: str,
        ref: str,
    ) -> List[Dict[str, Any]]:
        """Fetch deployment statuses for a git ref (commit SHA or branch).

        Returns a list of normalised deployment dicts::

            {
                "environment": str,
                "state": "success" | "failure" | "pending"
                         | "in_progress" | "error",
                "created_at": str,   # ISO-8601
                "updated_at": str,   # ISO-8601
                "creator": str | None,
                "description": str | None,
            }

        Default returns an empty list.
        """
        return []

    async def get_file_blame(
        self,
        token: str,
        owner: str,
        repo: str,
        path: str,
        ref: str = "HEAD",
    ) -> Dict[str, Any]:
        """Fetch line-by-line blame data for code-survival analysis.

        Returns::

            {
                "file_path": str,
                "ref": str,
                "ranges": [
                    {
                        "start_line": int,
                        "end_line": int,
                        "commit_sha": str,
                        "author": str,
                        "date": str,   # ISO-8601
                    },
                    ...
                ]
            }

        Default returns an empty-ranges structure.
        """
        return {"file_path": path, "ref": ref, "ranges": []}

    async def handle_security_alert(
        self,
        webhook_payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Normalise a security-alert webhook into a standard format.

        Returns ``None`` if the payload is not a recognised security alert.

        When recognised, returns::

            {
                "alert_type": "code_scanning"
                              | "dependabot" | "secret_scanning",
                "severity": "critical" | "high" | "medium" | "low",
                "file_path": str | None,
                "rule_id": str,
                "description": str,
                "created_at": str,   # ISO-8601
                "state": "open" | "fixed" | "dismissed",
            }

        Default returns ``None`` (provider does not support security alerts).
        """
        return None

    async def verify_token(self, token: str) -> Dict[str, Any]:
        """Verify a token is still valid. Return ``{'ok': True/False}``."""
        return {"ok": True}

    async def list_pull_requests(
        self,
        token: str,
        owner: str,
        repo: str,
        *,
        base: Optional[str] = None,
        state: str = "open",
    ) -> List[Dict[str, Any]]:
        """Return open pull requests for *owner/repo*.

        Normalised fields every implementation **must** include:

        ``number`` / ``pr_id``
            Provider-specific PR identifier (integer preferred).
        ``title``
            PR title string.
        ``author``
            Login / display name of the PR author.
        ``html_url``
            Deep link to the PR on the provider's web UI.
        ``head_sha``
            Latest commit SHA on the PR branch (for staleness detection).
        ``base_branch``
            Target branch the PR merges into (e.g. ``"main"``).
        ``repo_full_name``
            ``owner/repo`` string identifying the repository.

        Optional fields (include when available):

        ``head_ref``  — source branch name
        ``draft``     — boolean, True if the PR is a draft
        ``created_at`` / ``updated_at`` — ISO-8601 timestamps

        Returns an empty list by default; providers that do not support PR
        listing can leave this method unimplemented.
        """
        return []

    async def create_pr_review(
        self,
        token: str,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
        event: str,
        comments: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Submit a pull request review with optional inline comments.

        Parameters
        ----------
        token:
            Access token for the VCS provider.
        owner:
            Repository owner (org or user).
        repo:
            Repository name.
        pr_number:
            Pull request number.
        body:
            Overall review body (markdown).
        event:
            Review verdict — provider-specific but typically one of
            ``APPROVE``, ``COMMENT``, ``REQUEST_CHANGES``.
        comments:
            Optional list of inline comment dicts, each with at minimum
            ``path``, ``line``, and ``body``.  Multi-line comments may
            also include ``start_line``.

        Returns
        -------
        dict
            ``{"ok": True, ...}`` on success,
            ``{"ok": False, "error": "..."}`` on failure.
        """
        return {
            "ok": False,
            "error": "PR review not supported by this provider",
        }
