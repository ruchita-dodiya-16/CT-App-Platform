from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PRCreateResult:
    success: bool
    url: str | None = None
    error: str | None = None
    output: str = ""
    pr_number: int | None = None
    head_sha: str | None = None
    created_new: bool | None = None


class PRCreator:
    """Create / find PRs for AutoFix branches.

    When *github_client* is provided, all remote GitHub operations use the
    native REST API (D1-T3).  When ``None``, PR operations are skipped
    gracefully — the engine can still apply patches and commit locally.
    """

    def __init__(
        self,
        repo_root: str | Path,
        github_client: GitHubClient | None = None,
    ) -> None:
        self.repo_root = Path(repo_root)
        self._client = github_client

    def create_pr(
        self,
        branch_name: str,
        finding_title: str,
        finding_description: str,
        fix_explanation: str,
        validation_results: dict[str, Any],
        confidence: float,
        *,
        autofix_job_id: str = "",
        autofix_finding_id: str = "",
        autofix_patch_hash: str = "",
    ) -> PRCreateResult:
        if self._client is None:
            return PRCreateResult(
                success=False,
                error="no_github_client",
                output="GitHub client not available; PR creation skipped.",
            )

        base = self._client.base_branch
        title = f"AutoFix: {finding_title}"
        body = _build_pr_body(
            finding_description,
            fix_explanation,
            validation_results,
            confidence,
            autofix_job_id=autofix_job_id,
            autofix_finding_id=autofix_finding_id,
            autofix_patch_hash=autofix_patch_hash,
        )

        try:
            from project_analysis.Auto.github.errors import GitHubAutoFixError

            pr_info = self._client.create_or_get_pr(
                head=branch_name,
                base=base,
                title=title,
                body=body,
            )
        except GitHubAutoFixError as exc:
            logger.warning("GitHub PR creation failed: %s", exc.public_message)
            return PRCreateResult(
                success=False,
                error=type(exc).__name__,
                output=exc.public_message,
            )
        except Exception as exc:
            logger.exception("Unexpected error during PR creation")
            return PRCreateResult(success=False, error="unexpected_error", output=str(exc)[:500])

        return PRCreateResult(
            success=True,
            url=pr_info.url,
            output="existing_pr" if not pr_info.created_new else "created",
            pr_number=pr_info.number,
            head_sha=pr_info.head_sha,
            created_new=pr_info.created_new,
        )

    def create_tier2_pr(
        self,
        branch_name: str,
        finding_title: str,
        finding_description: str,
        fix_explanation: str,
        validation_results: dict[str, Any],
        confidence: float,
        *,
        affected_file: str = "",
        tier1_skip_reason: str = "Patch requires human review.",
        simulation_result: str = "Not available.",
    ) -> PRCreateResult:
        """Open a Tier-2 PR with rich body.  Never auto-merges."""
        if self._client is None:
            return PRCreateResult(
                success=False,
                error="no_github_client",
                output="GitHub client not available; Tier-2 PR creation skipped.",
            )

        base = self._client.base_branch
        title = f"[AutoFix Tier-2 Review] {finding_title}"
        val_str = (
            f"syntax={validation_results.get('syntax', '?')} "
            f"static={validation_results.get('static', '?')} "
            f"safe={validation_results.get('safe', '?')}"
        )
        body = build_tier2_pr_body(
            finding_title=finding_title,
            finding_description=finding_description,
            affected_file=affected_file,
            patch_summary=fix_explanation,
            simulation_result=simulation_result,
            validation_result=val_str,
            tier1_skip_reason=tier1_skip_reason,
            confidence=confidence,
        )

        try:
            from project_analysis.Auto.github.errors import GitHubAutoFixError

            pr_info = self._client.create_or_get_pr(
                head=branch_name,
                base=base,
                title=title,
                body=body,
            )
        except GitHubAutoFixError as exc:
            logger.warning("GitHub Tier-2 PR creation failed: %s", exc.public_message)
            return PRCreateResult(
                success=False,
                error=type(exc).__name__,
                output=exc.public_message,
            )
        except Exception as exc:
            logger.exception("Unexpected error during Tier-2 PR creation")
            return PRCreateResult(success=False, error="unexpected_error", output=str(exc)[:500])

        return PRCreateResult(
            success=True,
            url=pr_info.url,
            output="existing_pr" if not pr_info.created_new else "created",
            pr_number=pr_info.number,
            head_sha=pr_info.head_sha,
            created_new=pr_info.created_new,
        )

    def get_existing_pr_url(self, branch_name: str) -> str | None:
        if self._client is None:
            return None

        try:
            pr_info = self._client.find_open_pr(head=branch_name)
        except Exception:
            logger.debug("find_open_pr failed for branch %s", branch_name, exc_info=True)
            return None

        if pr_info is not None:
            return pr_info.url
        return None


def _build_pr_body(
    finding_description: str,
    fix_explanation: str,
    validation_results: dict[str, Any],
    confidence: float,
    tier: Any = None,
    patch_source: str | None = None,
    tier2_reasons: list[str] | None = None,
    tier_blockers: list[str] | None = None,
    simulation_summary: str | None = None,
    *,
    autofix_job_id: str = "",
    autofix_finding_id: str = "",
    autofix_patch_hash: str = "",
) -> str:
    """Build a PR description body for AutoFix pull requests.

    Tier-1 bodies include CI gate and auto-merge disclosure.
    Tier-2 bodies include a review checklist and reasons for not auto-merging.
    """
    from project_analysis.Auto.pr_metadata import build_autofix_metadata_block

    _tier_val = getattr(tier, "value", str(tier)) if tier is not None else "TIER_2"
    is_tier1 = str(_tier_val).upper() == "TIER_1"
    is_llm = patch_source in ("llm", "bounded_llm", "hybrid_llm", "repair_loop_llm")

    meta_block = ""
    if autofix_job_id and autofix_finding_id and autofix_patch_hash:
        meta_block = build_autofix_metadata_block(
            job_id=autofix_job_id,
            finding_id=autofix_finding_id,
            patch_hash=autofix_patch_hash,
            tier_candidate="TIER_1" if is_tier1 else "TIER_2",
        )

    header = "## Security Fix — AutoFix\n\n"
    body = header
    if meta_block:
        body += meta_block + "\n\n"
    body += (
        "## Vulnerability\n"
        f"{finding_description}\n\n"
        "## Fix Explanation\n"
        f"{fix_explanation}\n\n"
        "## Validation Results\n"
        f"```json\n{json.dumps(validation_results, indent=2)}\n```\n\n"
        f"## Confidence\n{confidence}\n\n"
    )

    if is_llm:
        body += "## LLM Disclosure\nThis patch was generated by an LLM (Anthropic Claude Sonnet). Please review carefully.\n\n"

    if simulation_summary:
        body += f"## Simulation Result\n{simulation_summary}\n\n"

    if tier_blockers and not tier2_reasons:
        tier2_reasons = tier_blockers

    if is_tier1:
        body += (
            "## Tier-1 Auto-Merge\n"
            "This patch is a Tier-1 candidate. It will be **auto-merged** once CI passes.\n\n"
            "**CI gate:** CI must pass before auto-merge proceeds.\n\n"
        )
    else:
        body += "## Tier-2 Review Required\n"
        if tier2_reasons:
            body += "**Reasons for manual review:**\n"
            for r in tier2_reasons:
                body += f"- {r}\n"
            body += "\n"
        body += (
            "This patch **must not be auto-merged** until a human reviewer approves it.\n\n"
            "**Review checklist:**\n"
            "- [ ] Verify the fix addresses the security finding\n"
            "- [ ] Check that no new vulnerabilities are introduced\n"
            "- [ ] Confirm API/behavior compatibility\n"
            "- [ ] Validate test coverage\n\n"
        )

    body += "## Context Evidence\n\nNo Context Graph evidence attached yet.\n"
    return body


def build_tier2_pr_body(
    *,
    finding_title: str,
    finding_description: str,
    affected_file: str,
    patch_summary: str,
    simulation_result: str,
    validation_result: str,
    tier1_skip_reason: str,
    confidence: float,
) -> str:
    """Build a rich Tier-2 PR body with all required review information."""
    checklist = (
        "- [ ] Verify the patch fixes the reported vulnerability\n"
        "- [ ] Confirm existing behavior is preserved for safe inputs\n"
        "- [ ] Review diff for unintended side-effects\n"
        "- [ ] Confirm no new security issues are introduced\n"
        "- [ ] Run the full test suite locally before merging\n"
        "- [ ] Verify output shape / API contracts are unchanged"
    )
    return (
        "## AutoFix — Tier 2: Human Review Required\n\n"
        "> **This PR was automatically opened by AutoFix.** "
        "The patch requires human review before merging — it will not be auto-merged.\n\n"
        "---\n\n"
        f"### Finding\n**{finding_title}**\n\n"
        f"{finding_description}\n\n"
        f"### Affected file\n`{affected_file}`\n\n"
        f"### Patch summary\n{patch_summary}\n\n"
        f"### Why Tier 1 was not allowed\n{tier1_skip_reason}\n\n"
        f"### Simulation result\n{simulation_result}\n\n"
        f"### Validation result\n{validation_result}\n\n"
        f"### Confidence score\n`{confidence:.2f}`\n\n"
        "### Review checklist\n"
        f"{checklist}\n\n"
        "### Rollback / revert guidance\n"
        "If this merge causes a regression, revert this PR via the GitHub "
        "Revert button, or use the AutoFix revert API:\n"
        "```\nPOST /v1/projects/{project_id}/autofix/runs/{run_id}/findings/{finding_id}/revert\n```\n"
    )


def build_tier2_pr_body(
    *,
    finding_title: str,
    finding_description: str,
    affected_file: str,
    patch_summary: str,
    simulation_result: str,
    validation_result: str,
    tier1_skip_reason: str,
    confidence: float,
) -> str:
    """Build a rich Tier-2 PR body with all required review information."""
    checklist = (
        "- [ ] Verify the patch fixes the reported vulnerability\n"
        "- [ ] Confirm existing behavior is preserved for safe inputs\n"
        "- [ ] Review diff for unintended side-effects\n"
        "- [ ] Confirm no new security issues are introduced\n"
        "- [ ] Run the full test suite locally before merging\n"
        "- [ ] Verify output shape / API contracts are unchanged"
    )
    return (
        "## AutoFix — Tier 2: Human Review Required\n\n"
        "> **This PR was automatically opened by AutoFix.** "
        "The patch requires human review before merging — it will not be auto-merged.\n\n"
        "---\n\n"
        f"### Finding\n**{finding_title}**\n\n"
        f"{finding_description}\n\n"
        f"### Affected file\n`{affected_file}`\n\n"
        f"### Patch summary\n{patch_summary}\n\n"
        f"### Why Tier 1 was not allowed\n{tier1_skip_reason}\n\n"
        f"### Simulation result\n{simulation_result}\n\n"
        f"### Validation result\n{validation_result}\n\n"
        f"### Confidence score\n`{confidence:.2f}`\n\n"
        "### Review checklist\n"
        f"{checklist}\n\n"
        "### Rollback / revert guidance\n"
        "If this merge causes a regression, revert this PR via the GitHub "
        "Revert button, or use the AutoFix revert API:\n"
        "```\nPOST /v1/projects/{project_id}/autofix/runs/{run_id}/findings/{finding_id}/revert\n```\n"
    )
