# Context Brain V1

A shared knowledge graph and retrieval layer for how software gets built and
secured. Centers everything on one primitive — the **`Change`** — a durable
ID stamped at first intent and carried through plan → decision → code → PR
→ deploy → incident.

> **The plans are the source of truth.** See:
> - [`.cursor/plans/context_brain_v1_355eb99b.plan.md`](../.cursor/plans/context_brain_v1_355eb99b.plan.md) — main 18-week plan
> - [`.cursor/plans/context_brain_v1_verify_and_readiness.plan.md`](../.cursor/plans/context_brain_v1_verify_and_readiness.plan.md) — verify + readiness addendum
> - [`.cursor/plans/context_brain_v1_overview.md`](../.cursor/plans/context_brain_v1_overview.md) — exec summary

## Quickstart

```bash
# 1. Copy + edit the env file
cp backend/brain/.env.brain.example .env.brain

# 2. Bring up Brain alongside the existing platform
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml --env-file .env.brain up -d

# 3. Smoke
curl -sf http://localhost:18080/health | jq
curl -sf http://localhost:18080/ready  | jq

# 4. Seed a demo Change (chg_8a2f) for the demo curls
python backend/brain/tools/seed_demo_change.py --org-id 1
curl -sf http://localhost:18080/changes/chg_8a2f/timeline \
  -H "Authorization: Bearer $BRAIN_DEMO_JWT" | jq
```

## Layout

```
brain/
├── README.md
├── ARCHITECTURE.md
├── RUNBOOK.md
├── docker-compose.brain.yml
├── .env.brain.example
├── core/                  # brain-core: atom + edge schemas, bi-temporal, confidence
├── api/                   # FastAPI: /atoms /query /context /changes /decisions /verify ...
├── assembler/             # 9-step pipeline; 7 strategies; cache / prewarm / rerank / budget
├── extractors/            # 24 extractors on BaseExtractor framework
├── linkers/               # 9 linkers + readiness_scorer + materialized_view_builder
├── embedder/              # Voyage code-3 / BGE-M3 wrapper
├── learning/              # FeedbackAtom, calibration, decay, finetune, active learning
├── mcp/                   # Brain MCP server (TS)
├── sdk_python/            # Python SDK (BrainClient)
├── eval/                  # Promptfoo, golden set, curator, champion-challenger
├── tests/                 # unit / integration / e2e / security
├── tools/                 # golden_set_generator, audit_chain_verifier, seed_demo_change
├── infra/                 # neo4j init, postgres migrations, redpanda topics, minio buckets, litellm
└── docs/adr/              # 15 ADRs
```

## The 5 invariants (don't break these)

1. Atoms immutable; only supersession.
2. All writes through Redpanda.
3. All reads through Brain API.
4. Multi-tenant by `org_id`.
5. No service talks to an LLM directly (LiteLLM only).

See [`ARCHITECTURE.md`](./ARCHITECTURE.md) for the full layer/invariant spec
and [`RUNBOOK.md`](./RUNBOOK.md) for ops procedures.
