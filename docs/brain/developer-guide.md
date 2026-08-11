---
tags: [brain, development]
---

# Context Brain — Developer Guide

## Local dev setup

### First time

```bash
# 1. Clone and enter the repo
cd platform_brain

# 2. Start the platform core
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d

# 3. Copy env files
cp .env.example .env
cp backend/brain/.env.brain.example .env.brain

# 4. First Brain deploy (dirs + up + init)
make brain-up-init

# 5. Load demo data and run smoke tests
make brain-seed
make brain-smoke
```

### Daily workflow

```bash
make brain-up         # start Brain (platform should already be running)
make brain-ps         # check container status
make brain-logs       # tail all brain service logs
make brain-tail SVC=brain-api   # tail one service
```

---

## Environment files

| File | Purpose | Required |
|---|---|---|
| `.env` | Platform vars + `VITE_BRAIN_*` + `BRAIN_INGEST_*` | Always |
| `.env.brain` | Brain-internal vars (Neo4j, Redpanda, JWT secret, etc.) | Brain deployment |

Docker Compose loads `.env` automatically. `.env.brain` is loaded via:

- `--env-file .env.brain` on the CLI (Makefile appends this when the file exists)
- `env_file: [{path: .env.brain, required: false}]` at the service level — the `required: false` means containers start fine without the file (variables fall back to defaults or the `environment:` block)

All Brain env vars with their defaults are documented in `backend/brain/.env.brain.example`.

---

## Compose profiles

| Profile | What it starts | How to activate |
|---|---|---|
| `brain` | All 16 core Brain services | `COMPOSE_PROFILES=brain make brain-up` (default in Makefile) |
| `llm` | `litellm-proxy` | `COMPOSE_PROFILES=brain,llm make brain-up` |
| `observability` | `langfuse` | `COMPOSE_PROFILES=brain,observability make brain-up` |
| `mcp` | `brain-mcp` (stdio) | `make brain-mcp` |
| `neo4j-fresh` | Second Neo4j instance (no host ports) | `COMPOSE_PROFILES=brain,neo4j-fresh make brain-up` |

!!! note "Profile dependencies"
    `llm`, `observability`, and `mcp` are not usable without the `brain` profile. Always include `brain` when enabling optional profiles.

---

## Ingestion paths

Brain receives data from the platform via two paths. Understanding which to use matters for correctness.

### Path A — Kafka fork-emit (hot path, real-time)

The platform backend calls `fork_emit_*` functions from `services/brain_bridge/fork_emit.py`. These publish directly to Redpanda `raw.*` topics:

| Function | Topic | Source |
|---|---|---|
| `fork_emit_raw_git` | `raw.git` | GitHub PRs, commits, diffs |
| `fork_emit_raw_ado` | `raw.ado` | Azure DevOps PRs, commits |
| `fork_emit_raw_ide` | `raw.ide` | IDE prompts, governance verdicts from IDE |
| `fork_emit_raw_chat` | `raw.chat` | Slack messages |
| `fork_emit_governance_verdict` | `raw.governance` | Governance rule verdicts |
| `fork_emit_pa_atoms` | `raw.pa` | Project-analysis architecture atoms |
| `prewarm_pr` | `POST /v1/prewarm/pr/{id}` | Pre-warms assembler cache |

Events flow: `raw.*` → extractor → `atoms.*` → linker → Neo4j → brain-api.

**Use this path for** any event that must appear in the knowledge graph in real time.

### Path B — HTTP ingest outbox (reliable, async)

The platform backend calls `create_outbox_entry()`. A Celery task (`brain_bridge_tasks`) dispatches `POST /v1/ingest/events` to brain-api with JWT + HMAC authentication.

Brain-api normalises the envelope via `extractor_runtime` and persists to `brain_raw_events` in postgres-brain.

!!! warning "V1 staging limitation"
    Path B events land in `brain_raw_events` (Postgres) as staging artifacts. They are **not** re-published to Redpanda and do not flow through extractors or linkers to Neo4j. Path B provides reliable delivery guarantees but does not update the knowledge graph in V1. Use Path A for graph-affecting events.

### Platform feature flags

The platform has 10 granular flags in `.env` that gate bridge behaviour:

| Flag | Effect |
|---|---|
| `BRAIN_INGEST_ENABLED` | Enables the HTTP outbox path |
| `BRAIN_PR_ANALYSIS` | Enriches PR review with `pr_review` assembly |
| `BRAIN_IDE_GUIDANCE` | Returns `ide_guidance` bundles to IDE hooks |
| `BRAIN_PHASE3` | Enables Phase 3 drift detection |
| `BRAIN_GOVERNANCE` | Emits governance verdicts to Brain |
| `BRAIN_SLACK` | Fork-emits Slack events |
| `BRAIN_CHANGE_VIEW` | Enables change timeline view |
| `BRAIN_VERIFY_AGENT` | Enables agent-verify endpoint calls |
| `BRAIN_COMPLIANCE` | Enables compliance evidence collection |
| `BRAIN_PROVENANCE` | Enables provenance lineage queries |

---

## brain-api endpoints

All endpoints require a JWT (`Authorization: Bearer <token>`). Mint a dev token with `make brain-jwt`.

All endpoints are reached via the nginx proxy. No host port is exposed.

```bash
JWT=$(make brain-jwt)
BASE=http://localhost/brain-api
```

### Health (no auth)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness — returns `{"status":"ok","version":"..."}` |
| `GET` | `/ready` | Readiness — checks Neo4j, Redis, Redpanda; 503 if degraded |
| `GET` | `/metrics` | Prometheus metrics |

### Atoms

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/atoms` | Emit atom → `atoms.<type>` on Redpanda; PII redaction; audit chain |
| `GET` | `/v1/atoms` | Paginated list (filters: `type`, `change_id`, cursor) |
| `GET` | `/v1/atoms/{id}` | Single atom from Neo4j |
| `GET` | `/v1/atoms/{id}/evidence` | Evidence + supersession history |

### Changes

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/changes` | Paginated `ChangeAtom` list (filters: `status`, `owner`, `band`) |
| `GET` | `/v1/changes/{id}` | Single change + readiness fields |
| `GET` | `/v1/changes/{id}/graph` | Change neighborhood for graph UI |
| `GET` | `/v1/changes/{id}/timeline` | Delegates to assembler `change_view` strategy |
| `GET` | `/v1/changes/{id}/provenance` | Provenance lineage Cypher |
| `POST` | `/v1/changes/{id}/verify` | Rate-limited agent-verify; emits verification + provenance atoms |

### Context assembly

| Method | Path | Strategies |
|---|---|---|
| `POST` | `/v1/context` | `pr_review`, `ide_guidance`, `phase3_drift`, `governance`, `slack_qa`, `change_view`, `agent_verify` |

### Query

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/query` | `structured` (compiled Cypher) or `raw_cypher` (admin) with org RBAC |

### Decisions, agent actions

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/decisions` | Decision ledger (filters: `service`, `topic`, `actor`, `repo`, `change_id`, `since_iso`) |
| `GET` | `/v1/agent-actions` | Changes with `PRODUCED_BY_AGENT` edge |
| `GET` | `/v1/agent-actions/{agent_id}/lineage` | Per-agent `ProvenanceAtom` trail |

### Compliance

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/compliance/evidence` | Control-scoped evidence mapping (SOC2, ISO, EU AI Act) |
| `POST` | `/v1/compliance/export` | Render + sign evidence package (JSON/CSV/HTML) |
| `GET` | `/v1/compliance/coverage` | Per-control coverage + gaps |
| `POST` | `/v1/compliance/ask` | NL query via `compliance_evidence` strategy |

### Review queue, feedback, prewarm

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/review-queue` | Pending low-confidence atoms from active-learning sampler |
| `POST` | `/v1/review-queue/{atom_id}/decide` | Accept/reject/flag a queued atom |
| `POST` | `/v1/feedback` | Emit feedback atom → `atoms.feedback` |
| `POST` | `/v1/prewarm/pr/{pr_id}` | Publish to `brain.prewarm` (assembler pre-warms cache) |

### Admin

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/admin/connectors` | List generic connector configs |
| `POST` | `/v1/admin/connectors` | Upload YAML connector definition |
| `POST` | `/v1/admin/connectors/{id}/promote` | Promote connector to live |

### Ingest (platform → Brain)

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/ingest/events` | Reliable HTTP ingest (Path B — stages to Postgres, not graph) |

---

## Code changes and rebuild

### Changed brain-api or assembler

```bash
make brain-build-restart
# rebuilds brain-api, brain-assembler, extractors, linkers + force-recreates containers
```

### Changed extractors or linkers only

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml \
  -f docker-compose.brain.yml --env-file .env.brain \
  build brain-extractor-realtime brain-extractor-stream brain-linker-worker brain-linker-runtime
make brain-restart
```

### Changed frontend Brain UI

```bash
make brain-build-restart
# frontend is included in the build target
```

### Full rebuild from scratch

```bash
make brain-rebuild
```

---

## Running tests

```bash
make brain-test-unit           # unit tests (no live deps needed)
make brain-test-integration    # needs live neo4j + redpanda
make brain-test-e2e            # full pipeline (seed → assert)
make brain-test-security       # cross-tenant + PII + audit chain
```

Tests run inside the `brain-api` container via `pytest`.

---

## Dev utilities

```bash
# Fresh JWT for API testing (org_id=1, role=admin, 1h expiry)
JWT=$(make brain-jwt)

# List changes via proxy
curl -s -H "Authorization: Bearer $JWT" http://localhost/brain-api/v1/changes | jq .

# Shell into brain-api
make brain-shell-api

# Cypher shell
make brain-shell-neo4j

# Postgres shell
make brain-shell-pg

# Redpanda CLI
docker exec -it redpanda rpk topic list
docker exec -it redpanda rpk topic consume raw.git --num 3
docker exec -it redpanda rpk group list
```

---

## Writing an extractor

Extractors live in `backend/brain/extractors/`. Each extractor:

1. Consumes from a Redpanda topic (e.g. `raw.git`)
2. Normalises the payload into one or more typed **Atoms** (from `brain_core.atoms`)
3. Writes atoms to a downstream topic (e.g. `atoms.code`) or directly to Neo4j

The `_framework/` base classes handle Kafka consumer lifecycle, PII gating, DLQ routing, and metrics.

Minimal extractor skeleton:

```python
# backend/brain/extractors/my_source/extractor.py
from brain_core.atoms import IntentAtom
from extractors._framework.base import BaseExtractor

class MyExtractor(BaseExtractor):
    topic_in  = "raw.my_source"
    topic_out = "atoms.intent"

    async def extract(self, raw: dict) -> list[IntentAtom]:
        return [IntentAtom(
            org_id=raw["org_id"],
            source_system="my_source",
            detection_method="automated",
            confidence=0.9,
            payload={"task": raw["description"]},
        )]
```

Register in `extractors/_framework/registry.py`, add the topic to `infra/redpanda/topics.yaml`, then rebuild:

```bash
make brain-build-restart
```

---

## Writing a linker

Linkers live in `backend/brain/linkers/`. Each linker:

1. Consumes atom events from `atoms.*`
2. Queries Neo4j for related nodes
3. Creates typed edges (`ADDRESSES`, `DETECTED_IN`, `MAPS_TO`, …)

See `linkers/change_edge_linker.py` for the canonical example, which also shows how to call `readiness_scorer.compute_for_change` after edge creation.

To add a new batch linker to the Celery schedule, register it in `linkers/celery_app.py` beat schedule.

---

## Extending the assembler

To add a new context strategy:

1. Create a strategy class in `assembler/strategies/my_strategy.py` inheriting from `BaseStrategy`
2. Register it in `assembler/strategies/__init__.py` `REGISTRY`
3. Add the strategy literal to `api/routes/context.py` `Strategy` type
4. Document it in the strategies table in [overview.md](overview.md)

---

## Schema changes

### Neo4j

Edit `backend/brain/infra/neo4j/init.cypher`, then apply:

```bash
make brain-init
```

`init.cypher` uses `IF NOT EXISTS` everywhere — safe to re-run.

### Postgres-brain

Add a migration file to `backend/brain/infra/postgres/migrations/`:

```
0003_my_change.sql
```

Then:

```bash
make brain-init    # picks up new migrations automatically
```

### Redpanda topics

Edit `backend/brain/infra/redpanda/topics.yaml` then:

```bash
make brain-init
```

!!! warning "Currently missing topics"
    `raw.governance`, `brain.prewarm`, and `atoms.provenance` are used in code but not in `topics.yaml`. If you need them, add them to the YAML before running `brain-init`. Or create them manually:
    ```bash
    docker exec redpanda rpk topic create raw.governance --partitions 3
    docker exec redpanda rpk topic create brain.prewarm --partitions 1
    docker exec redpanda rpk topic create atoms.provenance --partitions 3
    ```

---

## Adding a new compose profile

1. Add `profiles: [my-profile]` to the service(s) in `docker-compose.brain.yml`
2. Add `env_file: *brain-env-file` to the service (consistency with other brain services)
3. Document it in the profiles table in this file and in `deployment.md`
4. Add a Makefile target comment if it needs special handling

---

## Dependency management

Brain packages use [hatchling](https://hatch.pypa.io/) with `pyproject.toml`.

| Package | Location |
|---|---|
| `brain-core` | `backend/brain/core/pyproject.toml` |
| `brain-api` | `backend/brain/api/pyproject.toml` |
| `brain-assembler` | `backend/brain/assembler/pyproject.toml` |
| `brain-extractor-*` | `backend/brain/extractors/pyproject.toml` |
| `brain-linker` | `backend/brain/linkers/pyproject.toml` |
| `brain-embedder` | `backend/brain/embedder/pyproject.toml` |
| `brain-learning` | `backend/brain/learning/pyproject.toml` |

To add a dependency to brain-api:

```bash
# Edit backend/brain/api/pyproject.toml
# Add to dependencies = [ ... ]
# Then rebuild
make brain-build-restart
```

---

## Linting and formatting

```bash
cd backend/brain/api
pip install -e ".[dev]"
ruff check .
ruff format .
mypy brain_api/
```
