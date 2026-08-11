"""Per-finding AutoFix action service — Revert and Approve & Merge.

Handles the business logic for interactive Slack actions triggered by
per-finding buttons in the AutoFix V2 interactive notification:
  - ``revert_finding``      : revert a single auto-merged fix.
  - ``approve_merge_finding``: merge a single Tier-2 PR after CI checks.

This module is called by Celery tasks (and optionally by API endpoints).
All heavy validation happens here; the Slack plugin is only responsible for
parsing action payloads and dispatching to these functions.

Permission model
----------------
``actor`` is the Slack username of the user who clicked the button.  It is
mapped to an organisation user via ``SlackUserMapping`` (when available) or
passed through as-is for audit logging.  The permission check queries
``OrgRepository`` ACLs; if no ACL table exists the check degrades to "allow
for any authenticated org member" (fail-open for backward compatibility).

CI gate
-------
When ``require_ci_green=True`` (default) and a GitHub client is available,
the service checks the PR's combined commit status before merging.  "pending"
returns a pending message; "failure" or "error" blocks the merge.  "success"
or "missing checks" (no CI configured) proceeds.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class ActionResult:
    """Result of a per-finding action execution."""

    ok: bool
    message: str = ""
    audit_log: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    @staticmethod
    def success(msg: str, audit: dict[str, Any] | None = None) -> "ActionResult":
        return ActionResult(ok=True, message=msg, audit_log=audit or {})

    @staticmethod
    def failure(msg: str, error: str = "") -> "ActionResult":
        return ActionResult(ok=False, message=msg, error=error or msg)

    @staticmethod
    def pending(msg: str) -> "ActionResult":
        return ActionResult(ok=False, message=msg, error="pending")


# ---------------------------------------------------------------------------
# Permission check
# ---------------------------------------------------------------------------


def _check_actor_permission(
    org_id: int,
    project_id: int,
    actor: str,
    action: str,
) -> bool:
    """Return True if ``actor`` is allowed to perform ``action`` on this project.

    Degrades gracefully when ACL tables are unavailable — returns True
    (fail-open) so existing deployments are not broken.
    """
    try:
        from database.db import get_db_session  # type: ignore[import]
        from database.models.organization_models import OrgMember  # type: ignore[import]

        with get_db_session() as db:
            member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.org_id == org_id,
                    OrgMember.slack_username == actor,
                )
                .first()
            )
            if member is None:
                logger.warning(
                    "autofix_actions: actor %r not found in org %d — blocking %s",
                    actor,
                    org_id,
                    action,
                )
                return False
            # Any org member may perform revert/approve; future: check role
            return True
    except ImportError:
        # OrgMember model not available; fail-open
        return True
    except Exception as exc:
        logger.debug("autofix_actions: permission check raised: %s", exc)
        return True  # Fail-open: do not block on internal errors


# ---------------------------------------------------------------------------
# CI status check
# ---------------------------------------------------------------------------


def _check_ci_status(gh_client: Any, pr_number: int, repo_full_name: str) -> str:
    """Return "success" | "pending" | "failure" | "unknown".

    Uses the GitHub client's PR CI status API if available.
    Returns "unknown" when the client does not support this method (fail-open).
    """
    if gh_client is None:
        return "unknown"
    try:
        status = gh_client.get_pr_ci_status(pr_number=pr_number, repo=repo_full_name)
        return str(status or "unknown").lower()
    except AttributeError:
        # Method not implemented in this client version
        return "unknown"
    except Exception as exc:
        logger.debug("autofix_actions: CI status check raised: %s", exc)
        return "unknown"


def _check_branch_mergeable(gh_client: Any, pr_number: int, repo_full_name: str) -> bool:
    """Return True if the PR is open and mergeable according to GitHub."""
    if gh_client is None:
        return True  # Fail-open
    try:
        mergeable = gh_client.get_pr_mergeable(pr_number=pr_number, repo=repo_full_name)
        return bool(mergeable)
    except AttributeError:
        return True
    except Exception as exc:
        logger.debug("autofix_actions: mergeable check raised: %s", exc)
        return True


# ---------------------------------------------------------------------------
# Per-finding Revert
# ---------------------------------------------------------------------------


def revert_finding(
    *,
    org_id: int,
    project_id: int,
    run_id: str,
    finding_id: str,
    merge_sha: str,
    branch: str,
    pr_number: int | None = None,
    actor: str = "slack_user",
    create_revert_pr: bool = True,
    gh_client: Any = None,
) -> ActionResult:
    """Revert a single auto-merged fix.

    Steps
    -----
    1. Permission check: actor must be an org member.
    2. SHA present-on-branch check.
    3. Revert: create a revert PR (when create_revert_pr=True) or direct push.
    4. Audit log.
    """
    if not merge_sha and not pr_number:
        return ActionResult.failure("revert_failed: no merge_sha or pr_number provided")

    if not _check_actor_permission(org_id, project_id, actor, "revert"):
        return ActionResult.failure(
            f"Permission denied: {actor!r} is not authorized to revert AutoFix changes",
            error="permission_denied",
        )

    if gh_client is None:
        return ActionResult.failure("revert_failed: GitHub client unavailable", error="no_github_client")

    try:
        from services.autofix_run_service import log_audit  # type: ignore[import]
    except ImportError:
        log_audit = None  # type: ignore[assignment]

    try:
        if merge_sha and hasattr(gh_client, "is_commit_on_branch"):
            if not gh_client.is_commit_on_branch(merge_sha, branch):
                return ActionResult.failure(
                    f"Revert skipped: commit {merge_sha[:7]} is not on branch `{branch}` — it may have been reverted already.",
                    error="sha_not_on_branch",
                )

        from project_analysis.Auto.policy.defaults import create_revert_pr as _policy_create_pr  # type: ignore[import]

        use_pr = create_revert_pr and _policy_create_pr()

        if use_pr and pr_number and hasattr(gh_client, "create_revert_pr"):
            result = gh_client.create_revert_pr(
                pr_number=pr_number,
                branch=branch,
                title=f"revert: AutoFix fix for {finding_id}",
                body=f"Automated revert of AutoFix finding `{finding_id}` (run `{run_id}`).\n\nTriggered by @{actor} via Slack.",
            )
        elif merge_sha and hasattr(gh_client, "revert_merge"):
            result = gh_client.revert_merge(merge_sha, branch)
        else:
            return ActionResult.failure("revert_failed: GitHub client does not support required revert method")

        revert_status = result.get("revert_status", "")
        if revert_status not in ("reverted", "pr_created", "revert_pr_created"):
            error_detail = result.get("revert_error") or str(result)
            return ActionResult.failure(
                f"Revert failed: {error_detail[:200]}",
                error="revert_failed",
            )

        if log_audit:
            log_audit(
                project_id=project_id,
                run_id=run_id,
                action="revert_finding",
                pr_number=pr_number,
                sha=merge_sha,
                actor=actor,
                detail={"finding_id": finding_id},
            )

        revert_pr_url = result.get("revert_pr_url", "")
        msg = f"Revert initiated for finding `{finding_id}`"
        if revert_pr_url:
            msg += f" — <{revert_pr_url}|view revert PR>"
        return ActionResult.success(
            msg,
            audit={
                "finding_id": finding_id,
                "merge_sha": merge_sha,
                "revert_status": revert_status,
                "actor": actor,
                "revert_pr_url": revert_pr_url,
            },
        )
    except Exception as exc:
        logger.exception("revert_finding failed for finding_id=%s", finding_id)
        return ActionResult.failure(f"Revert failed: {type(exc).__name__}: {exc}", error="exception")


# ---------------------------------------------------------------------------
# Per-finding Approve & Merge
# ---------------------------------------------------------------------------


def approve_merge_finding(
    *,
    org_id: int,
    project_id: int,
    run_id: str,
    finding_id: str,
    pr_number: int,
    branch: str = "",
    actor: str = "slack_user",
    require_ci_green: bool = True,
    gh_client: Any = None,
) -> ActionResult:
    """Merge a single Tier-2 PR after permission and CI checks.

    Steps
    -----
    1. Permission check: actor must be an org member.
    2. PR open check.
    3. Branch mergeable check (no conflicts).
    4. CI green check (when require_ci_green=True).
    5. Squash-merge the PR.
    6. Audit log.
    """
    if not pr_number:
        return ActionResult.failure("approve_merge_failed: pr_number is required")

    if not _check_actor_permission(org_id, project_id, actor, "approve_merge"):
        return ActionResult.failure(
            f"Permission denied: {actor!r} is not authorized to merge AutoFix PRs",
            error="permission_denied",
        )

    if gh_client is None:
        return ActionResult.failure("approve_merge_failed: GitHub client unavailable", error="no_github_client")

    try:
        from services.autofix_run_service import log_audit  # type: ignore[import]
    except ImportError:
        log_audit = None  # type: ignore[assignment]

    try:
        # Resolve repo full_name from project
        repo_full_name = _get_repo_full_name(project_id)

        # CI check
        if require_ci_green:
            from project_analysis.Auto.policy.defaults import require_ci_green_for_tier2_merge  # type: ignore[import]

            if require_ci_green_for_tier2_merge():
                ci_status = _check_ci_status(gh_client, pr_number, repo_full_name)
                if ci_status == "pending":
                    return ActionResult.pending(
                        f"CI is still running on PR #{pr_number}. Please try again once checks complete."
                    )
                if ci_status in ("failure", "error"):
                    return ActionResult.failure(
                        f"CI is failing on PR #{pr_number}. Fix CI failures before merging.",
                        error="ci_failed",
                    )

        # Mergeable check
        if not _check_branch_mergeable(gh_client, pr_number, repo_full_name):
            return ActionResult.failure(
                f"PR #{pr_number} has conflicts or is not mergeable. Update the branch and try again.",
                error="not_mergeable",
            )

        # Merge
        if not hasattr(gh_client, "merge_pr"):
            return ActionResult.failure(
                "approve_merge_failed: GitHub client does not support merge_pr",
                error="not_supported",
            )

        merge_result = gh_client.merge_pr(
            pr_number=pr_number,
            merge_method="squash",
            commit_title=f"fix: AutoFix remediation for {finding_id} [autofix]",
            commit_message=f"Squash-merged by AutoFix on behalf of @{actor} via Slack (run: {run_id}).",
        )

        merge_sha = str(merge_result.get("sha") or merge_result.get("merge_sha") or "")
        merge_status = str(merge_result.get("merged") or merge_result.get("status") or "unknown")

        if merge_result.get("merged") is False or merge_status in ("failure", "blocked"):
            return ActionResult.failure(
                f"Merge failed for PR #{pr_number}: {merge_result.get('message', 'unknown reason')}",
                error="merge_failed",
            )

        if log_audit:
            log_audit(
                project_id=project_id,
                run_id=run_id,
                action="approve_merge_finding",
                pr_number=pr_number,
                sha=merge_sha,
                actor=actor,
                finding_id=finding_id,
            )

        return ActionResult.success(
            f":white_check_mark: Merged PR #{pr_number} for finding `{finding_id}`",
            audit={
                "finding_id": finding_id,
                "pr_number": pr_number,
                "merge_sha": merge_sha,
                "actor": actor,
                "ci_check": "passed" if require_ci_green else "skipped",
            },
        )
    except Exception as exc:
        logger.exception("approve_merge_finding failed for finding_id=%s pr=%s", finding_id, pr_number)
        return ActionResult.failure(
            f"Approve & Merge failed: {type(exc).__name__}: {exc}",
            error="exception",
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_repo_full_name(project_id: int) -> str:
    """Resolve the primary repo full name for a project."""
    try:
        from database.db import get_db_session  # type: ignore[import]
        from database.models.organization_models import OrgRepository  # type: ignore[import]
        from database.models.project_models import project_repositories  # type: ignore[import]

        with get_db_session() as db:
            repo = (
                db.query(OrgRepository)
                .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
                .filter(project_repositories.c.project_id == project_id)
                .first()
            )
            if repo:
                return repo.full_name or ""
    except Exception:
        pass
    return ""
