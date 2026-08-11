"""Slack reaction → FeedbackAtom mapping.

The `:white_check_mark:` reaction → `correct`.
The `:x:` reaction              → `false_positive`.
The `:hourglass_flowing_sand:`  → `stale`.
The `:thinking_face:`           → `useless`.
"""

from __future__ import annotations

from typing import Any, Literal

from learning.feedback._emit import emit_feedback

_REACTION_MAP: dict[str, Literal["correct", "false_positive", "stale", "useless"]] = {
    "white_check_mark": "correct",
    "heavy_check_mark": "correct",
    "x": "false_positive",
    "no_entry": "false_positive",
    "hourglass_flowing_sand": "stale",
    "thinking_face": "useless",
    "shrug": "useless",
}


async def emit_slack_reaction(
    *,
    org_id: int,
    actor: str,
    reaction: str,
    atom_id: str | None,
    change_id: str | None,
    rationale: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str | None:
    verdict = _REACTION_MAP.get(reaction)
    if not verdict:
        return None
    return await emit_feedback(
        org_id=org_id,
        atom_id=atom_id,
        change_id=change_id,
        actor=actor,
        surface="slack",
        verdict=verdict,
        rationale=rationale,
        extra=extra,
    )
