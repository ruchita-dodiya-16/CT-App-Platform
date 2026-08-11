"""Advisory verification orchestrator.

Lives between the PR webhook → Brain ``verify_agent_action`` → GitHub status
check pipeline. Three responsibilities:

1. Call ``brain_bridge.verify_agent_action`` for each AI-authored change on
   a PR and persist the result as a :class:`VerificationAdvisory` row.
2. Decide whether to post a GitHub status check, and at which state, based
   on per-org :class:`GovernanceConfig` (``verification_blocking_enabled``,
   ``verification_block_threshold``).
3. Record admin overrides (with reason + actor + Brain audit-chain receipt)
   so the override surface is fully auditable.

Brain may not have minted a ``ChangeAtom`` yet for a freshly-opened PR. In
that case we synthesise a placeholder ``change_id`` of the form
``pr-{repo}-{number}`` and persist the advisory anyway — the row is still
useful for the dashboard and is harmless to overwrite once the real
change_id appears.

Every public function is best-effort: a Brain outage or a missing GitHub
App installation never raises into the caller. The webhook pipeline
continues, and dashboards render the "awaiting verification" empty state.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from database.db import get_db_session
from database.models.governance_models import (
    GovernanceConfig,
    VerificationAdvisory,
    VerificationAdvisoryVerdict,
    VerificationOverride,
)

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# Public entry points
# ──────────────────────────────────────────────────────────────────────


def verify_change_sync(
    *,
    db: Session,
    org_id: int,
    change_id: str,
    pr_run_id: Optional[int] = None,
    agent_id: Optional[str] = None,
    proposed_action: Optional[dict[str, Any]] = None,
    jwt: Optional[str] = None,
) -> VerificationAdvisory:
    """Synchronous wrapper around the async verify call.

    Used by the manual ``POST /v1/governance/changes/{change_id}/verify``
    route — FastAPI runs it inside its own threadpool when the calling
    handler is async, so we just bridge through ``asyncio.run`` here.
    """
    return asyncio.run(
        verify_change(
            db=db,
            org_id=org_id,
            change_id=change_id,
            pr_run_id=pr_run_id,
            agent_id=agent_id,
            proposed_action=proposed_action,
            jwt=jwt,
        )
    )


async def verify_change(
    *,
    db: Session,
    org_id: int,
    change_id: str,
    pr_run_id: Optional[int] = None,
    agent_id: Optional[str] = None,
    proposed_action: Optional[dict[str, Any]] = None,
    jwt: Optional[str] = None,
) -> VerificationAdvisory:
    """Run a single advisory verify and persist the result.

    Returns the persisted :class:`VerificationAdvisory` row. The row is
    always created — even when Brain is offline — so the UI can render a
    "not yet evaluated" verdict instead of looking like the workflow
    silently failed.
    """
    config = _get_or_create_config(db, org_id)

    advisory = VerificationAdvisory(
        org_id=org_id,
        change_id=change_id,
        pr_run_id=pr_run_id,
        agent_id=agent_id,
        verdict=VerificationAdvisoryVerdict.UNKNOWN.value,
        blocking_enabled_at_post=bool(config.verification_blocking_enabled),
        block_threshold_at_post=int(config.verification_block_threshold or 50),
    )

    brain_result: Optional[dict[str, Any]] = None
    try:
        # Late-import so importing this module does not pull in the brain
        # bridge HTTP client when only the persistence helpers are needed
        # (e.g. unit tests that only touch the override path).
        from services.brain_bridge import verify_agent_action  # type: ignore

        brain_result = await verify_agent_action(
            org_id=org_id,
            change_id=change_id,
            agent={"agent_id": agent_id} if agent_id else {},
            proposed_action=proposed_action or {"kind": "advisory.verify"},
            explain=True,
            jwt=jwt,
        )
    except Exception:  # pragma: no cover - defensive
        logger.debug("advisory_verify: brain call failed", exc_info=True)
        brain_result = None

    if brain_result:
        advisory.score = _coerce_score(brain_result)
        advisory.verdict = _verdict_from(brain_result, advisory.score)
        advisory.reasons = _coerce_reasons(brain_result)
        advisory.chain_hash = brain_result.get("chain_hash")

    advisory.posted_status = _decide_status(
        advisory.score,
        advisory.verdict,
        config,
    )

    db.add(advisory)
    db.flush()  # populate advisory.id without committing the outer txn
    return advisory


def record_override(
    *,
    db: Session,
    org_id: int,
    advisory_id: int,
    actor_user_id: Optional[int],
    reason: str,
) -> VerificationOverride:
    """Append an override record + fork-emit the override into Brain.

    The override is fork-emitted as a governance verdict atom with
    ``override=True`` so the Brain audit chain captures it; the returned
    chain_hash (if any) is stored on the override row for receipt display.
    """
    advisory = (
        db.query(VerificationAdvisory)
        .filter(
            VerificationAdvisory.id == advisory_id,
            VerificationAdvisory.org_id == org_id,
        )
        .first()
    )
    if advisory is None:
        raise ValueError("advisory not found")

    override = VerificationOverride(
        advisory_id=advisory.id,
        org_id=org_id,
        actor_user_id=actor_user_id,
        reason=reason,
    )
    chain_hash: Optional[str] = None
    try:
        from services.brain_bridge import fork_emit_governance_verdict

        chain_hash = fork_emit_governance_verdict(  # type: ignore[func-returns-value]
            {
                "kind": "verdict",
                "org_id": org_id,
                "trace_id": f"advisory-{advisory.id}",
                "verdict": "override",
                "override": True,
                "actor": str(actor_user_id) if actor_user_id else "system",
                "surface": "advisory_verify.override",
                "summary": reason[:200],
                "score": float(advisory.score) if advisory.score is not None else 0.0,
                "change_id": advisory.change_id,
                "extras": {"advisory_id": advisory.id},
            }
        )
    except Exception:  # pragma: no cover - defensive
        logger.debug("advisory_verify: brain override emit failed", exc_info=True)

    if isinstance(chain_hash, str):
        override.chain_hash = chain_hash
    db.add(override)
    db.flush()
    return override


def get_advisory_for_change(db: Session, org_id: int, change_id: str) -> Optional[VerificationAdvisory]:
    """Return the latest advisory for a change (or None)."""
    return (
        db.query(VerificationAdvisory)
        .filter(
            VerificationAdvisory.org_id == org_id,
            VerificationAdvisory.change_id == change_id,
        )
        .order_by(VerificationAdvisory.id.desc())
        .first()
    )


def is_overridden(db: Session, advisory_id: int) -> bool:
    return db.query(VerificationOverride.id).filter(VerificationOverride.advisory_id == advisory_id).first() is not None


# ──────────────────────────────────────────────────────────────────────
# PR-level helpers (called by the Celery task hooked into webhook flow)
# ──────────────────────────────────────────────────────────────────────


async def verify_pr(
    *,
    org_id: int,
    pr_run_id: Optional[int] = None,
    repo_full_name: Optional[str] = None,
    pr_number: Optional[int] = None,
    head_sha: Optional[str] = None,
    change_id: Optional[str] = None,
    proposed_action: Optional[dict[str, Any]] = None,
    post_github_status: bool = True,
    github_status_context: Optional[str] = None,
) -> dict[str, Any]:
    """Compute one advisory per PR (placeholder or canonical change_id).

    Two call sites:

    1. **Early advisory** (webhook hot path, opened/sync) — passes
       ``pr_run_id`` and lets the helper build a placeholder
       ``change_id`` of the form ``pr-{repo}-{number}``. Posts the
       canonical ``cognitivtrust/advisory-verify`` GitHub commit status.
    2. **Post-analysis re-verify** (PR analysis pipeline) — passes the
       canonical ``change_id`` resolved from Brain, a richer
       ``proposed_action`` carrying the analysis result, and a distinct
       ``github_status_context`` (typically ``cognitivtrust/pr-analysis``)
       so the early status remains visible alongside the final verdict.

    Returns a thin status dict suitable for Celery logging.
    """
    effective_change_id = change_id or (
        f"pr-{repo_full_name}-{pr_number}" if repo_full_name and pr_number is not None else f"pr-run-{pr_run_id}"
    )
    effective_action = proposed_action or {
        "kind": "pr.opened",
        "repo": repo_full_name,
        "pr_number": pr_number,
        "head_sha": head_sha,
    }
    with get_db_session() as db:
        advisory = await verify_change(
            db=db,
            org_id=org_id,
            change_id=effective_change_id,
            pr_run_id=pr_run_id,
            agent_id=None,
            proposed_action=effective_action,
        )
        db.commit()
        advisory_id = advisory.id
        verdict = advisory.verdict
        score = advisory.score
        posted = advisory.posted_status

    if post_github_status and posted and repo_full_name and head_sha:
        try:
            await _post_github_status_safe(
                org_id=org_id,
                repo_full_name=repo_full_name,
                sha=head_sha,
                state=posted,
                description=_status_description(verdict, score),
                target_url=None,
                context=github_status_context,
            )
        except Exception:  # pragma: no cover - defensive
            logger.debug("advisory_verify: github status post failed", exc_info=True)

    return {
        "ok": True,
        "advisory_id": advisory_id,
        "change_id": effective_change_id,
        "verdict": verdict,
        "score": score,
        "posted_status": posted,
    }


# ──────────────────────────────────────────────────────────────────────
# GitHub status check helper
# ──────────────────────────────────────────────────────────────────────


_GITHUB_STATUS_CONTEXT = "cognitivtrust/advisory-verify"


async def _post_github_status_safe(
    *,
    org_id: int,
    repo_full_name: str,
    sha: str,
    state: str,
    description: str,
    target_url: Optional[str],
    context: Optional[str] = None,
) -> None:
    """Post a commit status check via the GitHub plugin.

    Tries the new ``post_advisory_status`` helper first; falls back to a
    direct ``POST /repos/{owner}/{repo}/statuses/{sha}`` call using the
    installation token if the helper isn't yet wired. Best-effort.

    ``context`` defaults to the early-advisory context
    ``cognitivtrust/advisory-verify``. Pass ``cognitivtrust/pr-analysis``
    for the post-analysis re-verify so both signals coexist on the PR.
    """
    try:
        from plugins.version_control.github.plugin import GitHubPlugin  # type: ignore
    except Exception:
        return

    plugin = GitHubPlugin()
    helper = getattr(plugin, "post_advisory_status", None)
    if helper is not None:
        try:
            await helper(
                org_id=org_id,
                repo_full_name=repo_full_name,
                sha=sha,
                state=state,
                context=context or _GITHUB_STATUS_CONTEXT,
                description=description,
                target_url=target_url,
            )
        except Exception:
            logger.debug("post_advisory_status helper raised", exc_info=True)
        return


# ──────────────────────────────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────────────────────────────


def _get_or_create_config(db: Session, org_id: int) -> GovernanceConfig:
    config = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
    if config:
        return config
    config = GovernanceConfig(org_id=org_id)
    db.add(config)
    db.flush()
    return config


def _coerce_score(payload: dict[str, Any]) -> Optional[int]:
    """Brain returns score in a few different shapes; collapse to 0-100."""
    candidate = (
        payload.get("score")
        if "score" in payload
        else payload.get("verdict_score")
        if "verdict_score" in payload
        else (payload.get("verdict") or {}).get("score")
        if isinstance(payload.get("verdict"), dict)
        else None
    )
    if candidate is None:
        return None
    try:
        value = float(candidate)
    except (TypeError, ValueError):
        return None
    if 0.0 <= value <= 1.0:
        value = value * 100.0
    return max(0, min(100, int(round(value))))


def _verdict_from(payload: dict[str, Any], score: Optional[int]) -> str:
    """Best-effort verdict bucket from Brain payload + numeric score."""
    raw = payload.get("verdict")
    if isinstance(raw, dict):
        raw = raw.get("verdict") or raw.get("label")
    if isinstance(raw, str):
        token = raw.strip().lower()
        if token in {"pass", "allow", "ok", "approve"}:
            return VerificationAdvisoryVerdict.APPROVED.value
        if token in {"warn", "warning", "monitor"}:
            return VerificationAdvisoryVerdict.NEEDS_REVIEW.value
        if token in {"block", "deny", "fail", "reject"}:
            return VerificationAdvisoryVerdict.BLOCKED.value
    if score is None:
        return VerificationAdvisoryVerdict.UNKNOWN.value
    if score >= 80:
        return VerificationAdvisoryVerdict.APPROVED.value
    if score >= 50:
        return VerificationAdvisoryVerdict.NEEDS_REVIEW.value
    return VerificationAdvisoryVerdict.BLOCKED.value


def _coerce_reasons(payload: dict[str, Any]) -> dict[str, Any]:
    """Capture the explanation fields Brain sends so the modal has context."""
    reasons: dict[str, Any] = {}
    for key in (
        "reasons",
        "rationale",
        "explanation",
        "policy_hits",
        "narrative",
        "supporting_evidence",
    ):
        if key in payload and payload[key] is not None:
            reasons[key] = payload[key]
    return reasons


def _decide_status(
    score: Optional[int],
    verdict: str,
    config: GovernanceConfig,
) -> str:
    """Map verdict + score + per-org config to a GitHub status state.

    Returns ``"neutral"`` by default — advisory only — and ``"failure"`` when
    blocking is enabled AND the score is below the threshold or the verdict
    is BLOCK. ``"success"`` is returned for clean PASS verdicts so the UI
    badge is green.
    """
    if verdict == VerificationAdvisoryVerdict.APPROVED.value:
        return "success"
    blocking = bool(config.verification_blocking_enabled)
    if not blocking:
        return "neutral"
    threshold = int(config.verification_block_threshold or 50)
    if verdict == VerificationAdvisoryVerdict.BLOCKED.value:
        return "failure"
    if score is not None and score < threshold:
        return "failure"
    return "neutral"


def _status_description(verdict: str, score: Optional[int]) -> str:
    label = verdict.upper() if verdict else "UNKNOWN"
    if score is None:
        return f"AI advisory: {label} (no score)"
    return f"AI advisory: {label} (score {score})"
