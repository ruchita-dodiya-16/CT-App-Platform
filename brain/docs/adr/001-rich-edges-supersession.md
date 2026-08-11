# ADR-001: Rich edges + immutable atom supersession

Status: Accepted (V1, week 1)

## Context

The Brain stores append-only knowledge from many sources. Mutating a node in
place loses the why (provenance), the when (history), and the who (source).
At the same time, the relationships between nodes carry as much meaning as
the nodes themselves — a "DETECTED_IN" with confidence 0.92 from semgrep is
a different fact than the same edge from an LLM at 0.55.

## Decision

1. **Atoms are immutable.** Once written, an atom is never updated. To "edit"
   an atom, write a NEW atom and link the old one via `superseded_by` (and
   close its `valid_to`).
2. **Edges are first-class and rich.** Every edge carries the 6 mandatory
   properties (`org_id`, `source_system`, `source_run_id`, `evidence`,
   `confidence`, `detection_method`, `event_time`, `ingest_time`).
3. **The edge is the contract** — implemented as `EdgeContract` in
   `brain_core/edges/contract.py`, validated at every write site.
4. **`superseded_by` is also an edge** of type `REPLACED_BY`, so the audit
   chain is queryable in one Cypher pattern.

## Consequences

- The graph is large by design (we keep history). Compaction is a separate,
  later concern; storage is cheap, audit is not.
- Every consumer must reason in terms of "current truth at time T", which
  the bi-temporal helpers (ADR-002) make ergonomic.
- Tooling that wants "show me the latest" goes through the API which hides
  the supersession chain; tooling that wants the full history reads it.

## Alternatives considered

- Mutable nodes with version columns: rejected — loses cross-row provenance.
- Event-sourced log + projection: still needed for Redpanda; the graph is
  the projection. We just keep the history in the projection too.
