"""Frontend thumbs-up / thumbs-down on Change View / Decision insight."""

from __future__ import annotations

from typing import Any, Literal

from learning.feedback._emit import emit_feedback


async def emit_frontend_vote(
    *,
    org_id: int,
    actor: str,
    thumbs_up: bool,
    atom_id: str | None,
    change_id: str | None,
    rationale: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    verdict: Literal["useful", "useless"] = "useful" if thumbs_up else "useless"
    return await emit_feedback(
        org_id=org_id,
        atom_id=atom_id,
        change_id=change_id,
        actor=actor,
        surface="frontend",
        verdict=verdict,
        rationale=rationale,
        extra=extra,
    )
