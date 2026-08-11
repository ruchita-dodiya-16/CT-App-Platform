# ADR-015: Readiness score is deterministic and reproducible; LLM does not influence the score

Status: Superseded by PRS v2 design

## Context

The per-Change production-readiness score (addendum §2) is a PM-facing
number. A regulator may someday ask "why 0.74?" and the answer cannot be
"the LLM said so".

## Decision

- The score is a **pure function** of graph state.
- PRS v2 uses the 9-dimension component model defined in
  `implementation_docs/Prod-Readiness-Score/DESIGN.md`:
  - `plan_check`
  - `ci`
  - `risk`
  - `human_review`
  - `precedent`
  - `rollback`
  - `antipattern`
  - `service_crit`
  - `agent_track`
- Bands:
  - `score >= 0.80` → `ready`
  - `0.60 <= score < 0.80` → `warn`
  - `score < 0.60` OR critical blocking conditions → `blocked`
- LLM does NOT influence the score. LLM may produce optional narratives in
  the explain path, but the number itself
  is deterministic.

## Consequences

- A PM (or a regulator) can recompute the score by hand from the graph.
- Per-org weight customization is supported via the PRS v2 weights history.
- Weights changes require an ADR amendment + a migration note.

## Alternatives considered

- LLM-judged score: rejected, see "regulator" above.
- Many weights, learned without auditability: rejected.
