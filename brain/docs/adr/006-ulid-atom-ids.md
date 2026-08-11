# ADR-006: Atom IDs are ULIDs

Status: Accepted (V1, week 1)

## Context

We need globally-unique IDs that:

1. Sort by creation time (so range scans + cursor pagination are cheap)
2. Are short enough to put in URLs and Slack messages
3. Survive cross-tool propagation (git trailers, branch names)

UUIDv4 fails (1); UUIDv7 satisfies (1)+(3) but is younger ecosystem-wise
than ULID; auto-incrementing IDs leak ordering and ownership.

## Decision

**ULIDs (Crockford-base32, 26 chars, 48-bit timestamp + 80-bit random).**

- All atoms — `python-ulid` library.
- `change_id` is also a ULID, prefixed `chg_<ulid>` in human-facing surfaces
  (PR descriptions, branch names) so it is greppable.
- Uniqueness constraint in Neo4j on `(org_id, id)`; collision in test suite.

## Consequences

- 26-char strings; mild storage overhead vs UUID binary; acceptable.
- `change_id` is greppable across diverse tools (`git log --grep chg_`).
- Sort by id == sort by time within an org, no separate index needed for
  recency queries.

## Alternatives considered

- UUIDv7: shape similar to ULID but ecosystem still maturing.
- Snowflake: needs a coordinator; we are coordinator-free.
