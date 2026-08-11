# ADR-015: Readiness score is deterministic and reproducible; weights live in one constant; LLM does not influence the score

Status: Accepted (V1 addendum)

## Context

The per-Change production-readiness score (addendum §2) is a PM-facing
number. A regulator may someday ask "why 0.74?" and the answer cannot be
"the LLM said so".

## Decision

- The score is a **pure function** of graph state.
- Weights live in **one constant** in `brain/linkers/readiness_scorer.py`:
  - `0.40 * plan_check_pass_rate`
  - `0.25 * risk_score`
  - `0.20 * human_review_coverage`
  - `0.15 * precedent_safety`
- Bands:
  - `score >= 0.80` → `ready`
  - `0.60 <= score < 0.80` → `warn`
  - `score < 0.60` OR `risk_count_critical >= 1` → `blocked`
- LLM does NOT influence the score. LLM may produce optional narratives in
  V2 (a Slack `/ask-brain why-readiness chg_8a2f`), but the number itself
  is deterministic.

## Consequences

- A PM (or a regulator) can recompute the score by hand from the graph.
- Per-org weight customization is V2 (one customer formula in V1).
- Weights changes require an ADR amendment + a migration note.

## Alternatives considered

- LLM-judged score: rejected, see "regulator" above.
- Many weights, learned: rejected for V1; possibly V2 with audit trail.
