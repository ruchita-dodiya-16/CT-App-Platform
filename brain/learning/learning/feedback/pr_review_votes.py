"""PR review vote → FeedbackAtom (approve/reject of a PR-Analysis insight)."""

from __future__ import annotations

from typing import Any, Literal

from learning.feedback._emit import emit_feedback


async def emit_pr_review_vote(
    *,
    org_id: int,
    actor: str,
    approved: bool,
    atom_id: str | None,
    change_id: str | None,
    rationale: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    verdict: Literal["approve", "reject"] = "approve" if approved else "reject"
    return await emit_feedback(
        org_id=org_id,
        atom_id=atom_id,
        change_id=change_id,
        actor=actor,
        surface="pr_review",
        verdict=verdict,
        rationale=rationale,
        extra=extra,
    )
