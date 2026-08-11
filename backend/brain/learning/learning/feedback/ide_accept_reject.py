"""IDE accept/reject signal → FeedbackAtom.

Driven by a small Cursor / Claude Code hook that posts to the brain-api
`/feedback` endpoint each time a Brain-suggested context block is accepted
or rejected. The route in turn calls this function via the FeedbackAtom bus.
"""

from __future__ import annotations

from typing import Any, Literal

from learning.feedback._emit import emit_feedback


async def emit_ide_event(
    *,
    org_id: int,
    actor: str,
    accepted: bool,
    atom_id: str | None,
    change_id: str | None,
    extra: dict[str, Any] | None = None,
) -> str:
    verdict: Literal["useful", "useless"] = "useful" if accepted else "useless"
    return await emit_feedback(
        org_id=org_id,
        atom_id=atom_id,
        change_id=change_id,
        actor=actor,
        surface="ide",
        verdict=verdict,
        extra=extra,
    )
