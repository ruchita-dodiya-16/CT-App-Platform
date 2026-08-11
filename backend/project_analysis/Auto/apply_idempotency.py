"""Shared idempotent apply resolution for git and GitHub API paths."""

from __future__ import annotations

import logging
from typing import Any, TYPE_CHECKING

from project_analysis.Auto.branch_naming import (
    build_collision_safe_branch_name,
    build_legacy_tier1_branch_name,
    build_tier1_branch_name,
    compute_patch_hash,
)
from project_analysis.Auto.diff_utils import _extract_diff_file_paths
from project_analysis.Auto.pr_metadata import verify_existing_pr_identity

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient
    from project_analysis.Auto.github.models import PullRequestInfo

logger = logging.getLogger(__name__)


def _fetch_pr_body(client: Any, pr_number: int) -> str:
    try:
        pull = client.get_pull(pr_number)
        body = getattr(pull, "body", "") or ""
        if body:
            return body
    except Exception:
        pass
    try:
        data = client._request("GET", f"/repos/{client.owner}/{client.repo}/pulls/{pr_number}")
        if isinstance(data, dict):
            return str(data.get("body") or "")
    except Exception:
        logger.debug("Could not fetch PR body for #%s", pr_number, exc_info=True)
    return ""


def _inspect_branch_pr(
    client: Any,
    *,
    branch_name: str,
    base_branch: str,
    expected_job_id: str,
    expected_finding_id: str,
    expected_patch_hash: str,
    diff: str,
) -> dict[str, Any] | None:
    existing_pr: PullRequestInfo | None = client.find_open_pr(head=branch_name, base=base_branch)
    if existing_pr is None:
        return None

    pr_body = _fetch_pr_body(client, existing_pr.number)
    changed_files = sorted(_extract_diff_file_paths(diff))
    verified, reason, can_merge = verify_existing_pr_identity(
        pr_body=pr_body,
        pr_title=getattr(existing_pr, "title", "") or "",
        branch_name=branch_name,
        expected_job_id=expected_job_id,
        expected_finding_id=expected_finding_id,
        expected_patch_hash=expected_patch_hash,
        expected_base_branch=base_branch,
        expected_changed_files=changed_files,
        diff=diff,
        pr_base_branch=getattr(existing_pr, "base_branch", "") or base_branch,
    )
    status = "already_exists_reusable" if verified and can_merge else "already_exists_mismatch"
    return {
        "apply_status": status,
        "branch": branch_name,
        "pr_url": existing_pr.url,
        "pr_number": existing_pr.number,
        "head_sha": existing_pr.head_sha or "",
        "can_auto_merge_existing": bool(verified and can_merge),
        "idempotency_reason": reason,
        "apply_path": "github_api",
    }


def resolve_tier1_apply_target(
    client: GitHubClient,
    *,
    run_id: str | None,
    finding_id: str,
    diff: str,
    base_branch: str | None = None,
) -> dict[str, Any]:
    """Resolve whether to reuse an existing PR, open on a new branch, or reject."""
    base = base_branch or getattr(client, "base_branch", "main") or "main"
    patch_hash = compute_patch_hash(diff)
    primary_branch = build_tier1_branch_name(run_id=run_id, finding_id=finding_id, diff=diff)
    legacy_branch = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
    job_id = str(run_id or "")

    for branch in (primary_branch, legacy_branch):
        if branch == legacy_branch and branch == primary_branch:
            continue
        resolution = _inspect_branch_pr(
            client,
            branch_name=branch,
            base_branch=base,
            expected_job_id=job_id,
            expected_finding_id=finding_id,
            expected_patch_hash=patch_hash,
            diff=diff,
        )
        if resolution is not None:
            if resolution["apply_status"] == "already_exists_reusable":
                resolution["patch_hash"] = patch_hash
                return resolution
            if branch == legacy_branch and resolution["apply_status"] == "already_exists_mismatch":
                # Different patch on legacy branch — use hash branch instead of reusing.
                resolution["recommended_branch"] = primary_branch
                resolution["patch_hash"] = patch_hash
                return resolution
            resolution["patch_hash"] = patch_hash
            return resolution

    # Branch exists without an open PR?
    for branch in (primary_branch, legacy_branch):
        head_sha = ""
        try:
            head_sha = client.get_branch_head_sha(branch)
        except Exception:
            head_sha = ""
        if head_sha:
            open_pr = client.find_open_pr(head=branch, base=base)
            if open_pr is None:
                collision = build_collision_safe_branch_name(
                    run_id=run_id,
                    finding_id=finding_id,
                    diff=diff,
                )
                if collision != branch:
                    return {
                        "apply_status": "branch_exists_no_pr",
                        "branch": branch,
                        "recommended_branch": collision if collision != primary_branch else primary_branch,
                        "patch_hash": patch_hash,
                        "idempotency_reason": "branch_without_open_pr",
                        "can_auto_merge_existing": False,
                    }

    return {
        "apply_status": "fresh_apply",
        "branch": primary_branch,
        "patch_hash": patch_hash,
        "can_auto_merge_existing": False,
    }


def resolve_git_tier1_apply_target(
    creator: Any,
    *,
    run_id: str | None,
    finding_id: str,
    diff: str,
    github_client: Any | None = None,
) -> dict[str, Any]:
    """Git-path idempotency using PRCreator / GitHubClient when available."""
    patch_hash = compute_patch_hash(diff)
    primary_branch = build_tier1_branch_name(run_id=run_id, finding_id=finding_id, diff=diff)
    legacy_branch = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
    job_id = str(run_id or "")

    client = github_client or getattr(creator, "_client", None)
    if client is None:
        return {"apply_status": "fresh_apply", "branch": primary_branch, "patch_hash": patch_hash}

    base = getattr(client, "base_branch", "main") or "main"
    for branch in (primary_branch, legacy_branch):
        if branch == legacy_branch and branch == primary_branch:
            continue
        resolution = _inspect_branch_pr(
            client,
            branch_name=branch,
            base_branch=base,
            expected_job_id=job_id,
            expected_finding_id=finding_id,
            expected_patch_hash=patch_hash,
            diff=diff,
        )
        if resolution is not None:
            resolution["apply_path"] = "git"
            resolution["patch_hash"] = patch_hash
            return resolution

    return {"apply_status": "fresh_apply", "branch": primary_branch, "patch_hash": patch_hash}
