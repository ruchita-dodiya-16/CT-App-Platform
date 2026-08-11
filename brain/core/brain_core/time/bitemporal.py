"""Bi-temporal supersession helpers.

ADR-002: every atom is immutable. To "update" an atom you create a NEW atom
and point the old one at the new one. Two timestamps tell the story:

- `event_time`     — when the world event happened
- `ingest_time`    — when the bus saw it
- `valid_from`/`valid_to` — the window during which this version was the
                            current truth
- `superseded_by`  — id of the new atom that replaces this one

`supersede(old, new)` returns *both* updated atoms (new copies, since atoms
are frozen). The Neo4j writer is responsible for atomically writing both.
"""

from __future__ import annotations

from datetime import UTC, datetime

from brain_core.atoms.base import BaseAtom
from brain_core.errors import SupersessionError


def supersede(old: BaseAtom, new: BaseAtom) -> tuple[BaseAtom, BaseAtom]:
    """Mark `old` as superseded by `new`. Returns frozen copies.

    Validates:
    - both atoms have the same `org_id`
    - the new atom's `event_time >= old.event_time` (monotonic).
    """
    if old.org_id != new.org_id:
        raise SupersessionError(
            f"supersede() requires same org_id (old={old.org_id}, new={new.org_id})."
        )
    if new.event_time < old.event_time:
        raise SupersessionError(
            "supersede() requires new.event_time >= old.event_time (monotonic)."
        )
    if old.superseded_by is not None and old.superseded_by != new.id:
        raise SupersessionError(
            f"supersede() target already set: old.superseded_by={old.superseded_by}."
        )

    cutover = new.event_time
    closed_old = old.model_copy(update={"superseded_by": new.id, "valid_to": cutover})
    aligned_new = new.model_copy(update={"valid_from": cutover, "valid_to": None})
    return closed_old, aligned_new


def is_currently_valid(atom: BaseAtom, *, at: datetime | None = None) -> bool:
    """Return True if `atom` is the current truth at `at` (defaults to now-UTC)."""
    when = at or datetime.now(UTC)
    if atom.valid_from > when:
        return False
    if atom.valid_to is not None and atom.valid_to <= when:
        return False
    return atom.superseded_by is None
