# ADR-010: Continuous learning is bounded — Layer A real-time + Layer B online statistical + Layer C reranker-only fine-tune

Status: Accepted (V1, week 1)

## Context

The "AI continuous training" claims in the security industry are routinely
exaggerated. We will not be one of those vendors. We will say exactly what
we do and exactly what we do NOT do.

## Decision

V1 includes:

- **Layer A — real-time graph + vector**: every event becomes structure in
  <2s; embeddings in <5s; relationships in <30s. Always-on.
- **Layer B — online statistical**: weekly temperature scaling of confidence;
  false-positive decay; stale-atom decay; active-learning queue. Bounded;
  no model weights touched.
- **Layer C — offline reranker fine-tune**: monthly LoRA adapter on
  `bge-reranker-v2-m3` per org, gated by before/after eval (+2% precision
  required to promote).

V1 explicitly does NOT do:

- Frontier LLM (Claude / GPT) fine-tuning.
- Embedder fine-tuning.
- Federated learning across orgs.
- Online RLHF on agent outputs.

## Consequences

- We can ship V1 in 18 weeks instead of 18 months.
- We have a clear V2 backlog if a customer demands one of the above.
- Marketing copy must match this; a checklist is in `RUNBOOK.md`.

## Alternatives considered

- Doing more: rejected on schedule grounds and on epistemic grounds (frontier
  models change every 3 months — fine-tuning them is a depreciating asset).
