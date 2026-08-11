# Context Brain — Local Deployment & End-to-End Testing Guide

> **Audience**: Engineers who have the Cognitivtrust platform running locally
> from `local-develop-v2` (or `main`) and want to deploy Brain alongside it,
> then verify everything works end-to-end.
>
> **Last updated**: 2026-05-25

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Directory Setup](#2-directory-setup)
3. [Environment Configuration](#3-environment-configuration)
4. [Start Brain Services](#4-start-brain-services)
5. [Initialize Databases & Topics](#5-initialize-databases--topics)
6. [Verify Installation (Smoke Test)](#6-verify-installation-smoke-test)
7. [Enable Brain in the Platform](#7-enable-brain-in-the-platform)
8. [End-to-End Testing](#8-end-to-end-testing)
9. [Frontend (Browser) Testing](#9-frontend-browser-testing)
10. [MCP / Cursor Testing](#10-mcp--cursor-testing)
11. [What You Deployed (Architecture)](#11-what-you-deployed-architecture)
12. [Troubleshooting](#12-troubleshooting)
13. [Useful Commands Reference](#13-useful-commands-reference)
14. [Tearing Down / Restarting](#14-tearing-down--restarting)

---

## 1. Prerequisites

Before starting, confirm these are in place:


| Requirement                                  | How to check                                                                       |
| -------------------------------------------- | ---------------------------------------------------------------------------------- |
| Platform running from `local-develop-v2`     | `docker compose ps` shows `backend`, `frontend`, `redis`, `proxy` etc. all healthy |
| `appnet` Docker network exists               | `docker network ls | grep appnet`                                                  |
| Docker Engine >= 20.10 with Compose V2       | `docker compose version`                                                           |
| At least **8 GB RAM** allocated to Docker    | Docker Desktop → Settings → Resources                                              |
| At least **6 GB free disk** for Brain images | `docker system df`                                                                 |
| `curl` and `jq` installed on host            | `curl --version && jq --version`                                                   |


The platform's `docker-compose.yml` creates the `appnet` network automatically
(it has `name: appnet` to prevent project-prefix issues). If it doesn't exist
yet, start the platform first:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

---

## 2. Directory Setup

Brain source code lives only under `backend/brain/`. Compose overlays and scripts
reference `backend/brain/...` from the platform repo root — no symlink required.

```bash
ls backend/brain/docker-compose.brain.yml
ls backend/brain/infra/neo4j/init.cypher
ls backend/brain/.env.brain.example
```

---

## 3. Environment Configuration

### 3a. Brain environment file

```bash
cp backend/brain/.env.brain.example .env.brain
```

For **local development**, the defaults work out of the box. The only value
worth changing is the JWT secret (and you can skip even that for local dev):

```bash
# In .env.brain — edit if you want, but defaults work locally:
BRAIN_JWT_SECRET=change-me-to-a-real-32+byte-secret   # fine for local dev
NEO4J_PASSWORD=brain-neo4j-please-change               # fine for local dev
PGB_PASSWORD=brain-pg-please-change                     # fine for local dev
```

### 3b. Platform backend environment (add Brain flags)

Append these to your existing `.env` file at the platform root:

```bash
cat >> .env << 'EOF'

# ── Brain Bridge ──
BRAIN_ENABLED=true
BRAIN_REDPANDA_BOOTSTRAP=redpanda:9092
BRAIN_API_URL=http://brain-api:8080
BRAIN_ASSEMBLER_URL=http://brain-assembler:8081
BRAIN_TIMEOUT_S=2
BRAIN_GOVERNANCE=true
BRAIN_SLACK=true
BRAIN_CHANGE_VIEW=true
BRAIN_PR_ANALYSIS=false
BRAIN_IDE_GUIDANCE=false
BRAIN_VERIFY_AGENT=false
BRAIN_PHASE3=false
EOF
```

> Start with conservative flags (governance + slack + change_view). You can
> enable the rest after verifying the basics work.

---

## 4. Start Brain Services

From the platform root:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  --env-file .env.brain \
  up -d
```

> **Tip**: Save this as a shell alias to avoid retyping:
>
> ```bash
> alias dc-brain='docker compose -f docker-compose.yml -f docker-compose.dev.yml -f backend/brain/docker-compose.brain.yml --env-file .env.brain'
> ```
>
> Then just `dc-brain up -d`, `dc-brain ps`, `dc-brain logs -f brain-api`, etc.

### Wait for health checks

```bash
# Watch all containers come up (Ctrl-C when all show "healthy" or "running")
watch -n 2 'docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  ps --format "table {{.Name}}\t{{.Status}}"'
```

Key containers to watch (these take the longest):


| Container         | Typical startup      | Health check         |
| ----------------- | -------------------- | -------------------- |
| `neo4j-brain`     | 20–40s               | wget to port 7474    |
| `redpanda`        | 15–30s               | `rpk cluster health` |
| `postgres-brain`  | 5–10s                | `pg_isready`         |
| `brain-api`       | 10–20s (after Neo4j) | curl `/health`       |
| `brain-assembler` | 10–15s (after Neo4j) | curl `/health`       |


Once `brain-api` and `brain-assembler` show healthy, proceed to initialization.

### Quick health check from host

```bash
curl -s http://localhost:18080/health | jq .
# Expected: {"status": "ok", "version": "..."}

curl -s http://localhost:18081/health | jq .
# Expected: {"status": "ok", "version": "..."}
```

---

## 5. Initialize Databases & Topics

This step applies Neo4j schema/indexes, runs Postgres migrations, creates
Redpanda topics, and ensures MinIO buckets exist. **Idempotent** — safe to
re-run anytime.

```bash
bash backend/brain/tools/init_stack.sh
```

You should see output like:

```
▶ wait for healthy backends
  ✓ neo4j-brain healthy
  ✓ postgres-brain healthy
  ✓ redpanda healthy
▶ apply Neo4j init.cypher + materialized_views.cypher
  ✓ init.cypher applied
  ✓ materialized_views.cypher applied
▶ apply Postgres migrations
  ✓ 0001_init.sql
  ✓ 0002_learning.sql
▶ create Redpanda topics
  ✓ redpanda topics — created: 42, already-existed: 0
▶ ensure MinIO buckets
  ✓ ...
```

### What init creates


| Component    | What's applied                                                                                                                                                       |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Neo4j**    | Uniqueness constraint on `(Atom.org_id, Atom.id)`, composite indexes, vector index (1024-dim HNSW), full-text index, relationship indexes, materialized view indexes |
| **Postgres** | `embeddings`, `audit_log`, `feedback`, `calibration`, `generic_connector_config`, `review_queue` tables with pgvector HNSW index                                     |
| **Redpanda** | ~42 topics: `raw.git`, `raw.chat`, `raw.governance`, `raw.ide`, `raw.dlq`, `atoms.code`, `atoms.threat`, `atoms.decision`, `atoms.change`, etc.                      |
| **MinIO**    | Buckets: `brain-raw`, `brain-artifacts`, `brain-cache`, `brain-backups`, `brain-eval-fixtures`                                                                       |


### If MinIO bucket creation fails

The init script uses `--network platform_appnet` for MinIO, but the actual
network name is `appnet` (docker-compose.yml sets `name: appnet`). If this
step fails, create buckets manually:

```bash
docker run --rm --network appnet \
  -e MC_HOST_local="http://brainminio:brainminio-please-change@minio:9000" \
  minio/mc -- bash -c '
    for b in brain-raw brain-artifacts brain-cache brain-backups brain-eval-fixtures; do
      mc mb -p "local/$b" 2>/dev/null || true
    done
    mc ls local/
  '
```

---

## 6. Verify Installation (Smoke Test)

Run the full end-to-end smoke test (12+ checks across all architecture layers):

```bash
bash backend/brain/tools/smoke.sh
```

This tests:

1. **Liveness** — brain-api, brain-assembler health endpoints
2. **JWT** — mints a dev token, verifies 401 without auth
3. **Atoms** — `POST /v1/atoms` writes an atom, `GET /v1/atoms` reads it back
4. **Seed** — emits the demo Change `chg_8a2f` through the full pipeline
5. **Changes list** — verifies Kafka→extractor→Neo4j wrote a ChangeAtom
6. **Change view** — single-change endpoint with readiness score
7. **Graph** — Neo4j neighborhood subgraph for the change
8. **Timeline** — assembler `change_view` strategy
9. **Query** — free-form natural-language query
10. **Context** — `ide_guidance` strategy-driven context bundle
11. **Verify** — agent action verdict endpoint
12. **Cross-tenant** — org_id=2 JWT sees org_id=1's data as 404 (RBAC)
13. **Backend sanity** — Redpanda topic count, Neo4j atom count, Postgres rows

Expected output:

```
passed: 18  failed: 0  skipped: 0  elapsed: 25s
```

> `**failed: 0` is the only thing that matters.** Some checks may show warnings
> (yellow `!`) — those are informational, not failures.

---

## 7. Enable Brain in the Platform

At this point Brain is running and verified independently. Now wire it into
the existing platform services.

### 7a. Restart platform backend to pick up Brain env vars

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  --env-file .env.brain \
  restart backend celery-worker celery-beat
```

### 7b. Verify the bridge connection

```bash
docker exec backend python -c "
import os
print('BRAIN_ENABLED:', os.environ.get('BRAIN_ENABLED', 'not set'))
print('BRAIN_REDPANDA_BOOTSTRAP:', os.environ.get('BRAIN_REDPANDA_BOOTSTRAP', 'not set'))
"
```

Both should show the values you set in `.env`.

### 7c. Recommended flag rollout order

Enable features incrementally. After each change, restart backend services
and verify:


| Step | Flag to enable            | Risk                                 | What to verify                              |
| ---- | ------------------------- | ------------------------------------ | ------------------------------------------- |
| 1    | `BRAIN_ENABLED=true`      | None — just initializes producer     | Backend starts without errors               |
| 2    | `BRAIN_GOVERNANCE=true`   | Low — async fire-and-forget          | Governance API calls log brain emissions    |
| 3    | `BRAIN_SLACK=true`        | Low — fire-and-forget                | Slack messages appear in `raw.chat` topic   |
| 4    | `BRAIN_CHANGE_VIEW=true`  | Low — read-only UI                   | Browser shows Changes page                  |
| 5    | `BRAIN_PR_ANALYSIS=true`  | Medium — adds context to PR reviews  | PR analysis includes `brain_context`        |
| 6    | `BRAIN_IDE_GUIDANCE=true` | Medium — IDE hooks get Brain context | IDE guidance calls return enriched response |
| 7    | `BRAIN_VERIFY_AGENT=true` | High — gates agent actions           | Agent verify endpoint returns verdicts      |


---

## 8. End-to-End Testing

### 8a. Get a dev JWT

All Brain API calls require a JWT. Mint one:

```bash
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
echo "$JWT"
```

This creates a 1-hour token for `org_id=1, role=admin`.

### 8b. Health & Readiness

```bash
# Liveness (process is up)
curl -s http://localhost:18080/health | jq .

# Readiness (all upstreams reachable: Neo4j, Redis, Redpanda)
curl -s http://localhost:18080/ready | jq .
# Expected: {"status": "ok", "checks": {"neo4j": "ok", "redis": "ok", "redpanda": "ok"}}

# Assembler
curl -s http://localhost:18081/health | jq .
```

### 8c. Write an Atom (full pipeline test)

This sends an IntentAtom through: REST API → Kafka producer → Redpanda →
extractor → Neo4j.

```bash
curl -sX POST http://localhost:18080/v1/atoms \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "org_id": 1,
    "type": "intent",
    "source_system": "manual-test",
    "detection_method": "human",
    "confidence": 1.0,
    "payload": {
      "task": "harden /reset-password endpoint",
      "files_touched": ["backend/api/v1/routes/auth.py"]
    }
  }' | jq .
# Expected: {"accepted": true, ...}
```

Read it back:

```bash
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/atoms?type=intent&limit=5" | jq .
```

### 8d. Seed the Demo Change

This emits a complete Change lifecycle (`chg_8a2f`) with intent, PR, reviews,
merge, CI, and CVE atoms:

```bash
docker exec brain-api sh -c \
  'cd /app/tools && python seed_demo_change.py && python seed_postgres_demo.py'
```

Wait ~10 seconds for the pipeline (Kafka → extractors → linkers → Neo4j) to
process, then verify:

```bash
# List changes (should include chg_8a2f)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes?limit=10" | jq '.items[] | {id, status, readiness_band}'

# Single change view with readiness score
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f" | jq '{id, status, readiness_band, readiness_score}'

# Change graph (Neo4j neighborhood)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f/graph?limit=80" | jq '.nodes | length'

# Timeline (assembler change_view strategy)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f/timeline" | jq .
```

### 8e. Free-Form Query

```bash
curl -sX POST http://localhost:18080/v1/query \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"q": "What changed in /reset-password recently?", "org_id": 1, "top_k": 5}' | jq .
```

### 8f. Context Bundle (what the IDE uses)

```bash
curl -sX POST http://localhost:18080/v1/context \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "strategy": "ide_guidance",
    "org_id": 1,
    "inputs": {"files": ["backend/api/v1/routes/auth.py"]}
  }' | jq .
```

### 8g. Agent Verify (what gates Cursor/Claude edits)

```bash
curl -sX POST http://localhost:18080/v1/changes/chg_8a2f/verify \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "agent": {"id": "cli-tester", "kind": "cursor", "version": "4.6"},
    "proposed_action": {
      "kind": "code_edit",
      "summary": "add Secure cookie attribute on /reset-password",
      "files": ["backend/api/v1/routes/auth.py"]
    }
  }' | jq .
# Expected: {"verdict": "pass"|"warn"|"block", ...}
```

### 8h. Cross-Tenant Isolation

Verify that org_id=2 cannot see org_id=1's data:

```bash
JWT2=$(docker exec -i brain-api python -c "
import os, time, jwt
secret = os.environ.get('BRAIN_JWT_SECRET', 'change-me-to-a-real-32+byte-secret')
print(jwt.encode(
    {'sub':'test','org_id':2,'role':'admin',
     'aud':'cognitivtrust-platform','iss':'cognitivtrust-platform',
     'iat':int(time.time()), 'exp':int(time.time())+3600},
    secret, algorithm='HS256'
))
")

curl -s -o /dev/null -w "%{http_code}" \
  -H "Authorization: Bearer $JWT2" \
  "http://localhost:18080/v1/changes/chg_8a2f"
# Expected: 404 (not 200 — data is isolated by org_id)
```

### 8i. Review Queue & Admin Connectors (Postgres-backed)

```bash
# Review queue (atoms below confidence threshold)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/review-queue?org_id=1&status=pending&limit=10" | jq .

# Generic connector configs
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/admin/connectors?org_id=1" | jq .
```

### 8j. Verify Data in Storage Backends

```bash
# Neo4j: count atoms
docker exec neo4j-brain cypher-shell \
  -u neo4j -p 'brain-neo4j-please-change' \
  --format plain \
  "MATCH (n) RETURN labels(n)[0] AS label, count(*) AS cnt ORDER BY cnt DESC LIMIT 15;"

# Postgres: check tables have data
docker exec postgres-brain psql -U brain -d brain -c \
  "SELECT 'embeddings' AS t, count(*) FROM embeddings
   UNION ALL SELECT 'audit_log', count(*) FROM audit_log
   UNION ALL SELECT 'feedback', count(*) FROM feedback;"

# Redpanda: list topics and consumer groups
docker exec redpanda rpk topic list
docker exec redpanda rpk group list
```

---

## 9. Frontend (Browser) Testing

### 9a. Enable Brain in the frontend

Add to your `.env`:

```bash
VITE_BRAIN_ENABLED=true
VITE_BRAIN_CHANGE_VIEW=true
VITE_BRAIN_VERIFY_AGENT=true
# Leave VITE_BRAIN_API_URL empty for same-origin proxy (avoids mixed-content):
# VITE_BRAIN_API_URL=
```

Rebuild and restart the frontend:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  --env-file .env.brain \
  build frontend

docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  --env-file .env.brain \
  up -d frontend
```

### 9b. Set a JWT in the browser

If you don't have a real platform login flow set up, inject a dev JWT directly:

```bash
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
echo "Paste this into browser console (F12 → Console):"
echo "localStorage.setItem('ct_jwt', '$JWT'); location.reload();"
```

### 9c. Brain pages to test


| URL                                           | What it shows                                                      |
| --------------------------------------------- | ------------------------------------------------------------------ |
| `http://localhost/app/brain/changes`          | List of all Changes with readiness bands (`ready` / `warn` / `blocked`) |
| `http://localhost/app/brain/changes/chg_8a2f` | Rich Change view: timeline, readiness tile, reviewers, linked CVEs |
| `http://localhost/app/brain/graph`            | Cytoscape graph visualization for the selected Change              |
| `http://localhost/app/brain/review-queue`     | Atoms quarantined by confidence layer — admin can accept/reject    |
| `http://localhost/app/brain/admin/connectors` | Upload generic-connector YAML, dry-run, and promote                |


### 9d. Quick click-through

1. Open **Changes list** → should show `chg_8a2f` (run seed if empty)
2. Click `chg_8a2f` → see timeline (intent → PR → merge → CI → CVE) and readiness
3. Click **Graph** in nav → interactive node/edge visualization
4. Click **Review Queue** → approve/reject low-confidence atoms

### 9e. PRS v2 API smoke test

For the v2 Prod Readiness Score contract, validate the API surfaces directly:

```powershell
$jwt = docker exec brain-api python -c "import os,time,jwt; s=os.environ['BRAIN_JWT_SECRET']; print(jwt.encode({'sub':'dev','org_id':1,'role':'admin','aud':'cognitivtrust-platform','iss':'cognitivtrust-platform','iat':int(time.time()),'exp':int(time.time())+3600}, s, algorithm='HS256'))"

curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness/history?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness/explain?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/readiness/timeseries?org_id=1&from=2026-05-18&to=2026-05-20"
```

Pass criteria:

- `readiness` returns `schema_version = "readiness.v2"` and the 9-key v2 component breakdown.
- `history` returns recompute snapshots from `readiness_timeseries`.
- `explain` returns `200`; if the LLM backend is unavailable it degrades with `degraded_reason = "llm_unavailable"` instead of returning `500`.
- `timeseries` returns sprint/service/agent analytics even when the optional materialized views are not present.

---

## 10. MCP / Cursor Testing

### 10a. Build the MCP image

```bash
docker compose \
  -f docker-compose.yml \
  -f backend/brain/docker-compose.brain.yml \
  --profile mcp build brain-mcp
```

### 10b. Add to Cursor

Create or edit `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "cognitivtrust-brain": {
      "command": "docker",
      "args": [
        "compose",
        "-f", "<PLATFORM_ROOT>/docker-compose.yml",
        "-f", "<PLATFORM_ROOT>/backend/brain/docker-compose.brain.yml",
        "--profile", "mcp",
        "run", "--rm", "-T", "brain-mcp"
      ],
      "env": {
        "BRAIN_API_INTERNAL_URL": "http://localhost:18080",
        "BRAIN_JWT": "<paste output of: bash backend/brain/tools/print_dev_jwt.sh>"
      }
    }
  }
}
```

Replace `<PLATFORM_ROOT>` with the absolute path to your platform repo.

Restart Cursor. New tools appear: `brain.query`, `brain.context`,
`brain.verify`, `brain.list_changes`.

Test by asking: *"What did the Brain say about backend/api/v1/routes/auth.py?"*

---

## 11. What You Deployed (Architecture)

### Containers


| Container                  | Role                                          | Port (host)                         |
| -------------------------- | --------------------------------------------- | ----------------------------------- |
| `brain-api`                | FastAPI REST API — the only read surface      | **18080** → 8080                    |
| `brain-assembler`          | 9-step context retrieval pipeline             | **18081** → 8081                    |
| `brain-embedder`           | Voyage/BGE embedding wrapper                  | 9100 (internal)                     |
| `brain-extractor-realtime` | Celery worker for real-time extraction        | internal                            |
| `brain-extractor-stream`   | Stream-mode Kafka consumer → Neo4j            | internal                            |
| `brain-extractor-polling`  | Cron pollers for NVD, GHSA, EPSS, etc.        | internal                            |
| `brain-extractor-generic`  | Generic connector framework extractors        | internal                            |
| `brain-linker-worker`      | Celery worker for batch linkers               | internal                            |
| `brain-linker-runtime`     | Real-time Kafka consumer linker               | internal                            |
| `brain-linker-beat`        | Celery beat scheduler for linkers             | internal                            |
| `brain-learning-worker`    | Calibration, decay, finetune jobs             | internal                            |
| `brain-learning-beat`      | Learning scheduler                            | internal                            |
| `neo4j-brain`              | Knowledge graph (atoms + edges)               | **7474** (browser), **7687** (bolt) |
| `postgres-brain`           | Embeddings, audit log, feedback, review queue | internal                            |
| `redpanda`                 | Kafka-compatible event bus                    | 9092 (internal)                     |
| `minio`                    | Object storage for raw payloads/artifacts     | 9000 (internal)                     |


### Optional (profile-gated)

```bash
# LLM router (for GCR narratives — only when needed):
dc-brain --profile llm up -d litellm-proxy

# LLM tracing UI (Langfuse v2):
dc-brain --profile observability up -d langfuse

# MCP server for Cursor/Claude Code:
dc-brain --profile mcp build brain-mcp
```

### Data flow

```
Platform (GitHub/Slack/Governance/IDE webhooks)
  → brain_bridge (aiokafka producer)
  → Redpanda (raw.git, raw.chat, raw.governance, raw.ide)
  → Extractors (normalize raw events into typed Atoms)
  → Redpanda (atoms.code, atoms.threat, atoms.decision, atoms.change, ...)
  → Linkers (create edges: ADDRESSES, DETECTED_IN, MAPS_TO, ...)
  → Neo4j (full knowledge graph)
  → Brain API / Assembler (query + context bundle retrieval)
  → Platform (PR enrichment, IDE guidance, agent verify, Slack Q&A)
```

---

## 12. Troubleshooting

### Container won't start

```bash
# Check logs for the failing container
docker logs brain-api --tail 50
docker logs brain-extractor-realtime --tail 50
```

### `network appnet declared as external but could not be found`

The platform's `docker-compose.yml` hasn't created the network yet. Start the
platform first:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

Or create it manually: `docker network create appnet`

### brain-api returns 503 on `/ready`

One or more upstreams are unhealthy. Check which:

```bash
curl -s http://localhost:18080/ready | jq .checks
```

Common causes:

- **neo4j: fail** → `docker logs neo4j-brain` (check memory limits, APOC plugin)
- **redis: fail** → Is the platform's `redis` container running?
- **redpanda: fail** → `docker logs redpanda` (check disk space)

### `POST /v1/atoms` hangs for ~10s

spaCy is auto-downloading `en_core_web_lg`. The Dockerfiles bake
`en_core_web_sm` but not the large model. Rebuild:

```bash
dc-brain build brain-api && dc-brain up -d brain-api
```

### Changes list is empty after seeding

The stream extractor may not be processing events. Check:

```bash
docker logs brain-extractor-stream --tail 30
docker exec redpanda rpk topic consume raw.git --num 1
```

If there are messages in the topic but the extractor isn't consuming, restart it:

```bash
dc-brain restart brain-extractor-stream brain-extractor-realtime
```

Then re-seed:

```bash
docker exec brain-api sh -c 'cd /app/tools && python seed_demo_change.py'
sleep 10
curl -s -H "Authorization: Bearer $JWT" "http://localhost:18080/v1/changes?limit=10" | jq .
```

### Assembler returning 504

The context assembly strategy timed out. Check:

- Neo4j query performance: `docker logs brain-assembler --tail 30`
- Increase timeout: set `BRAIN_ASSEMBLER_PR_TIMEOUT_MS=10000` in `.env.brain`

### Embeddings/vector search not working

The embedder runs in "stub mode" without a Voyage API key — vectors are
deterministic hashes (functional for testing but not semantically meaningful).
For real embeddings, set `VOYAGE_API_KEY` in `.env.brain`.

### JWT errors

```bash
# Mint a fresh JWT
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)

# Verify it works
curl -s -H "Authorization: Bearer $JWT" http://localhost:18080/v1/changes | jq .status
```

---

## 13. Useful Commands Reference

### Alias (save typing)

```bash
alias dc-brain='docker compose -f docker-compose.yml -f docker-compose.dev.yml -f backend/brain/docker-compose.brain.yml --env-file .env.brain'
```

### Service management

```bash
dc-brain ps                            # Status of all containers
dc-brain logs -f brain-api             # Tail specific service logs
dc-brain logs -f --tail=50             # Tail all logs (last 50 lines each)
dc-brain restart brain-api             # Restart one service
dc-brain up -d --build brain-api       # Rebuild + restart one service
```

### JWT

```bash
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
```

### Initialization & testing

```bash
bash backend/brain/tools/init_stack.sh         # Apply schema, migrations, topics (idempotent)
bash backend/brain/tools/smoke.sh              # Full 12-check end-to-end smoke test
bash backend/brain/tools/smoke.sh --skip-seed  # Smoke without re-seeding demo data
bash backend/brain/tools/smoke.sh --only liveness,jwt  # Run only specific checks
```

### Seeding demo data

```bash
docker exec brain-api sh -c 'cd /app/tools && python seed_demo_change.py'
docker exec brain-api sh -c 'cd /app/tools && python seed_postgres_demo.py'
```

### Neo4j shell

```bash
docker exec -it neo4j-brain cypher-shell -u neo4j -p 'brain-neo4j-please-change'
```

```cypher
-- Count atoms by type
MATCH (n) RETURN labels(n)[0] AS type, count(*) ORDER BY count(*) DESC;

-- Find a specific change
MATCH (c:ChangeAtom {change_id: "chg_8a2f"}) RETURN c;

-- Show all edges for a change
MATCH (c:ChangeAtom {change_id: "chg_8a2f"})-[r]-(n) RETURN type(r), labels(n), n.id LIMIT 50;
```

### Postgres shell

```bash
docker exec -it postgres-brain psql -U brain -d brain
```

```sql
SELECT count(*) FROM embeddings;
SELECT count(*) FROM audit_log;
SELECT * FROM feedback ORDER BY created_at DESC LIMIT 10;
SELECT * FROM review_queue WHERE status = 'pending' LIMIT 10;
```

### Redpanda

```bash
docker exec redpanda rpk topic list                             # All topics
docker exec redpanda rpk group list                             # Consumer groups
docker exec redpanda rpk topic consume raw.git --num 3          # Peek at messages
docker exec redpanda rpk group describe brain-extractor.github_extractor  # Consumer lag
```

---

## 14. Tearing Down / Restarting

### Stop Brain only (keep platform running)

```bash
dc-brain stop neo4j-brain postgres-brain redpanda minio \
  brain-api brain-assembler brain-embedder \
  brain-extractor-realtime brain-extractor-stream brain-extractor-polling brain-extractor-generic \
  brain-linker-worker brain-linker-runtime brain-linker-beat \
  brain-learning-worker brain-learning-beat
```

### Stop everything

```bash
dc-brain down
```

### Full reset (delete all Brain data)

```bash
dc-brain down
rm -rf volumes/brain/       # Neo4j data, Postgres data, Redpanda data, MinIO data
dc-brain up -d
bash backend/brain/tools/init_stack.sh
bash backend/brain/tools/smoke.sh
```

### Rebuild all Brain images from scratch

```bash
dc-brain build --no-cache
dc-brain up -d
```

---

## Quick Start Summary (TL;DR)

```bash
# From platform root (one-time setup)
cp backend/brain/.env.brain.example .env.brain

# Add BRAIN_ENABLED=true (+ other flags) to your .env

# Start everything
docker compose -f docker-compose.yml -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml --env-file .env.brain up -d

# Initialize databases, topics, indexes
bash backend/brain/tools/init_stack.sh

# Run full end-to-end smoke test
bash backend/brain/tools/smoke.sh

# Get a JWT for manual testing
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)

# Test the API
curl -s -H "Authorization: Bearer $JWT" http://localhost:18080/v1/changes?limit=10 | jq .
```

---

## PRS v2 Rollout Flags

MkDocs reference (full rollout guide): `docs/features/governance/prs-v2-rollout.md`.

| Flag | `brain-api` default | `.env.example` (platform root) | Notes |
| --- | --- | --- | --- |
| `PRS_V2_ENABLED` | `true` | `true` | Master switch for `/v2` readiness routes; disable only with explicit `false`. |
| `PRS_PROJECT_ROLLUP_ENABLED` | `true` | `true` | Project-level readiness rollups; disable only with explicit `false`. |
| `PRS_PROJECTION_ENABLED` | `true` | `true` | If-merged projection responses; disable only with explicit `false`. |
| `PRS_GATE_RECOMMENDATION_ENABLED` | `true` | `true` | Deterministic merge verdicts; disable only with explicit `false`. |
| `PRS_LLM_EXPLAIN_ENABLED` | `false` | `false` | Requires `PRS_LLM_PROVIDER` + `PRS_LLM_MODEL` when true. |
| `PRS_LLM_PROVIDER` | empty | empty | Required only when LLM explain enabled. |
| `PRS_LLM_MODEL` | empty | empty | Required only when LLM explain enabled. |
| `PRS_LLM_MAX_TOKENS` | `800` | `800` | Explainer token budget. |
| `PRS_LLM_TIMEOUT_MS` | `15000` | `15000` | Explainer timeout. |
| `PRS_LLM_RETRY_BUDGET` | `1` | `1` | Retries before deterministic fallback. |
| `PRS_BROKER_ENABLED` | `true` | `true` | `POST /v2/prs/presentation`; disable only with explicit `false`. |
| `PRS_SURFACE_UI_ENABLED` | `true` | `true` | UI presentation adapter; disable only with explicit `false`. |
| `PRS_SURFACE_PR_COMMENT_ENABLED` | `true` | `true` | PR comment surface; disable only with explicit `false`. |
| `PRS_SURFACE_SLACK_ENABLED` | `true` | `true` | Slack surface; disable only with explicit `false`. |
| `PRS_SURFACE_CI_ENABLED` | `true` | `true` | CI surface; disable only with explicit `false`. |
| `PRS_SURFACE_MCP_ENABLED` | `true` | `true` | MCP surface; disable only with explicit `false`. |
| `PRS_SIGNAL_SINK_ENABLED` | `true` | `true` | Usage-event collection after broker; disable only with explicit `false`. |
| `PRS_SIGNAL_PROJECTOR_ENABLED` | `true` | `true` | Mostly v3-oriented; disable only with explicit `false`. |
| `PRS_OUTCOME_JOINER_ENABLED` | `true` | `true` | Mostly v3-oriented; disable only with explicit `false`. |
| `PRS_OUTCOME_JOIN_INTERVAL_S` | `300` | `300` | Outcome joiner interval. |
| `PRS_ACTIVE_LEARNING_ENABLED` | `true` | `true` | Active learning; disable only with explicit `false`. |
| `PRS_WEIGHTS_CALIBRATION_ENABLED` | `true` | `true` | Weights calibration; disable only with explicit `false`. |
| `PRS_WEIGHTS_PROMOTION_ENABLED` | `true` | `true` | Weights promotion; disable only with explicit `false`. |
| `BRAIN_INTERNAL_DB_DSN` | empty | empty | Optional signal writer DSN. |
| `VITE_PRS_V2_ENABLED` | — (`true` in Docker entrypoint) | `true` | Frontend master switch; disable only with explicit `false`. |
| `VITE_PRS_PROJECT_TAB_ENABLED` | — (`true` in Docker entrypoint) | `true` | Project Readiness tab; disable only with explicit `false`. |

Platform read proxy: set `BRAIN_API_USER_JWT_SECRET` to match `BRAIN_JWT_SECRET` on brain-api. Ingest JWT: align `BRAIN_INGEST_JWT_HS256_SECRET` with `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT`.
