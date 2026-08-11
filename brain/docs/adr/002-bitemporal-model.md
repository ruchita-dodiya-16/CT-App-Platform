# ADR-002: Bi-temporal model (`event_time`, `ingest_time`, `valid_from`, `valid_to`)

Status: Accepted (V1, week 1)

## Context

Two clocks matter: when the world event happened, and when the bus saw it.
Conflating them makes "what did we know on T" un-answerable, breaks any
backfill, and makes audit forensically untrustworthy.

## Decision

Every atom carries four timestamps:

- `event_time`  — when the world event happened (e.g., GitHub PR opened at 14:32)
- `ingest_time` — when the bus received the event (e.g., 14:33)
- `valid_from`  — when this version of the atom became the current truth
- `valid_to`    — when this version stopped being the current truth (None for current)

Combined with `superseded_by`, the bi-temporal chain answers two distinct
questions:

- "What is true *as of now*?" → atoms where `valid_from <= now < valid_to`
  AND `superseded_by IS NULL`
- "What did we *know* at time T?" → atoms where `ingest_time <= T` and
  the version chain at T

## Consequences

- Storage cost: every supersession adds one row. Acceptable for V1; archival
  policy is a V2 concern.
- API contract: every read defaults to "current truth at now"; explicit
  `as_of=` opt-in for time-travel queries.
- All datetime fields are UTC-aware; naive datetimes are rejected at the
  boundary (`BaseAtom._utc_aware`).
