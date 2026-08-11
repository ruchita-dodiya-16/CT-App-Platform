"""
Phase 3 orchestrator — connects baseline, PR analysis, drift,
recommendation, and reporting into a single pipeline.

This is the primary entry point for Phase 3. It:
1. Loads the project baseline from existing analysis artifacts
2. Loads PR analysis from existing PR analysis artifacts
3. Computes security drift between baseline and PR
4. Generates a review recommendation
5. Produces a PR comment (GitHub-ready markdown)
6. Produces a Slack alert (compact, executive-readable)

All steps use additive wrappers only — no existing Phase 1, Phase 2,
project analysis, or PR analysis behavior is modified.
"""

from __future__ import annotations

import logging
from typing import Any

from phase3.drift.drift_engine import compute_drift
from phase3.drift.recommendation_engine import generate_recommendation
from phase3.reporting.pr_comment_generator import generate_pr_comment
from phase3.reporting.pr_review_generator import generate_pr_review
from phase3.reporting.slack_alert_generator import generate_slack_alert
from phase3.schemas.alerts import Phase3Result
from phase3.wrappers.baseline_wrapper import load_baseline
from phase3.wrappers.pr_wrapper import load_pr_analysis

logger = logging.getLogger(__name__)


def run_phase3_pipeline(
    project_id: int,
    *,
    repo_name: str = "",
    pr_number: int = 0,
    pr_url: str = "",
    base_branch: str = "main",
) -> Phase3Result:
    """Execute the full Phase 3 continuous security intelligence pipeline.

    Parameters
    ----------
    project_id:
        Identifies the project workspace (same id used by project analysis).
    repo_name:
        Repository full name (e.g. ``org/repo``) for display in reports.
    pr_number:
        PR number for display in reports.
    pr_url:
        Full URL to the PR for linking in Slack alerts.
    base_branch:
        Target branch name (informational, for report context).

    Returns
    -------
    Phase3Result
        Contains drift analysis, recommendation, PR comment, Slack alert,
        and any non-fatal errors accumulated during the pipeline.
    """
    errors: list[str] = []

    logger.info(
        "Phase 3 pipeline starting: project_id=%s repo=%s pr=%s",
        project_id,
        repo_name,
        pr_number,
    )

    baseline = load_baseline(project_id)
    if not baseline.loaded:
        errors.extend(baseline.errors)
        logger.warning(
            "Baseline not fully loaded for project_id=%s: %s",
            project_id,
            baseline.errors,
        )

    pr_analysis = load_pr_analysis(project_id, pr_number=pr_number)
    if not pr_analysis.loaded:
        errors.extend(pr_analysis.errors)
        logger.warning(
            "PR analysis not loaded for project_id=%s pr=%s: %s",
            project_id,
            pr_number,
            pr_analysis.errors,
        )

    drift = compute_drift(baseline, pr_analysis)
    errors.extend(drift.errors)

    # If the PR analysis artifact was missing entirely, we cannot safely approve —
    # the absence of findings is indistinguishable from an agent failure.  Force
    # a human review so nothing is silently approved on incomplete data.
    if not pr_analysis.loaded:
        from phase3.schemas.alerts import ACTION_REVIEW, ReviewRecommendation

        err_summary = "; ".join(pr_analysis.errors) if pr_analysis.errors else "PR analysis data unavailable"
        recommendation = ReviewRecommendation(
            action=ACTION_REVIEW,
            reasons=[
                "PR analysis data unavailable — automated analysis did not complete",
                *pr_analysis.errors,
            ],
            summary=f"Manual review required: {err_summary}",
            confidence=0.0,
        )
    else:
        recommendation = generate_recommendation(drift)

    pr_comment = generate_pr_comment(
        drift,
        recommendation,
        repo_name=repo_name,
        pr_number=pr_number,
    )

    slack_alert = generate_slack_alert(
        drift,
        recommendation,
        repo_name=repo_name,
        pr_number=pr_number,
        pr_url=pr_url,
    )

    review_payload = generate_pr_review(
        drift,
        recommendation,
        pr_analysis,
        repo_name=repo_name,
        pr_number=pr_number,
    )

    logger.info(
        "Phase 3 pipeline complete: project_id=%s direction=%s action=%s added=%d mitigated=%d",
        project_id,
        drift.risk_direction,
        recommendation.action,
        drift.added_count,
        drift.mitigated_count,
    )

    return Phase3Result(
        project_id=project_id,
        drift=drift.to_dict(),
        recommendation=recommendation.to_dict(),
        pr_comment=pr_comment.to_dict(),
        slack_alert=slack_alert.to_dict(),
        review_payload=review_payload.to_dict(),
        errors=_deduplicate_errors(errors),
    )


def run_drift_only(project_id: int) -> dict[str, Any]:
    """Run only baseline + PR comparison without generating reports.

    Useful for programmatic consumers that want raw drift data.
    """
    from phase3.schemas.alerts import ACTION_REVIEW, ReviewRecommendation

    baseline = load_baseline(project_id)
    pr_analysis = load_pr_analysis(project_id)  # pr_number=0 — generic path for programmatic callers
    drift = compute_drift(baseline, pr_analysis)

    # Mirror the same guard as run_phase3_pipeline: if the PR artifact is missing,
    # force review rather than approving on empty data.
    if not pr_analysis.loaded:
        err_summary = "; ".join(pr_analysis.errors) if pr_analysis.errors else "PR analysis data unavailable"
        recommendation = ReviewRecommendation(
            action=ACTION_REVIEW,
            reasons=[
                "PR analysis data unavailable — automated analysis did not complete",
                *pr_analysis.errors,
            ],
            summary=f"Manual review required: {err_summary}",
            confidence=0.0,
        )
    else:
        recommendation = generate_recommendation(drift)

    return {
        "drift": drift.to_dict(),
        "recommendation": recommendation.to_dict(),
    }


def run_baseline_only(project_id: int) -> dict[str, Any]:
    """Load and return just the normalized baseline for a project.

    Useful for inspecting what the system considers the current security posture.
    """
    baseline = load_baseline(project_id)
    return baseline.to_dict()


def _deduplicate_errors(errors: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for e in errors:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out
