# Context Brain — End-to-End Local Setup

> **Read this if you have the Cognitivtrust platform running locally but have
> never touched the Brain before.** This is the end-to-end path: start the Brain
> stack, wire the existing platform to it, then prove real GitHub, Slack,
> governance/policy, project-analysis, and external-intel data reaches the graph.
>
> Companion docs (deeper, optional):
>
> - `[ARCHITECTURE.md](./ARCHITECTURE.md)` — the 9 layers + 5 invariants spec
> - `[INTEGRATIONS.md](./INTEGRATIONS.md)` — flag-by-flag wiring matrix
> - `[RUNBOOK.md](./RUNBOOK.md)` — ops procedures + commands
> - `[USER_TESTING.md](./USER_TESTING.md)` — user-flow specifics
>
> If you only want one chapter:
>
> - "I just want it on" → § 2 (Local setup checklist) + § 3 (Verify it).
> - "I want to use it in the browser" → § 5 (Normal-user walkthrough).
> - "I want to test real GitHub / Slack / policies" → § 6 (Real-source testing).
> - "What does it actually do?" → § 1 (What the Brain is).

---

## Table of contents

1. [What Context Brain is — in plain English](#1-what-context-brain-is)
2. [Local setup checklist](#2-local-setup-checklist) — you have the platform, you don't have the Brain
3. [Verify the install](#3-verify-the-install) — one command
4. [Turn the Brain on inside the existing platform](#4-turn-the-brain-on-inside-the-existing-platform) — flags + restart
5. [Use it as a normal user (browser)](#5-use-it-as-a-normal-user-browser)
6. [Real-source testing](#6-real-source-testing)
7. [What's wired today vs. what's still a gap](#7-whats-wired-today-vs-whats-still-a-gap)
8. [Watching what's happening (logs, dashboards, where data lives)](#8-watching-whats-happening)
9. [Troubleshooting](#9-troubleshooting)
10. [Reference: every Make target, every URL, every flag](#10-reference)

---

## 1. What Context Brain is

**One-line definition:** Context Brain is a knowledge graph of "what's
changing in your codebase, who decided to do it, what depends on it, what
it threatens" — and a fast retrieval layer on top so the rest of the
platform (PR analyzer, IDE assistant, governance dashboard, Slack bot, MCP
agent) can ask it questions and get accurate, scoped answers in
milliseconds.

### The one primitive: a `Change`

Every commit, every PR, every governance decision, every CVE that affects
your code, every Slack message about "should we ship this?" — they're all
attached to a single durable identifier: a **Change ID** (e.g.
`chg_8a2f...`). A Change is born when an intent is expressed ("we want to
harden /reset-password") and carries through the rest of the lifecycle:

```
intent  →  plan  →  decision  →  code  →  PR  →  merge  →  deploy  →  incident
   └──── all share the same Change ID; the Brain knits them together ────┘
```

Anything you ask the Brain ("show me everything about Change X", "is it
safe to merge?", "what CVEs touch this PR?") collapses to a graph
traversal scoped to a Change.

### What it stores: atoms + edges

- **Atoms** — immutable nodes in Neo4j. Every fact in the system is an
atom: `IntentAtom`, `CodeAtom`, `DecisionAtom`, `ChangeAtom`,
`ThreatAtom`, `PolicyAtom`, `ExternalIntelAtom` (e.g. CVE), and ~20 more.
Atoms are NEVER mutated; updates create a new atom that supersedes the
old one (bi-temporal). This is invariant #1.
- **Edges** — typed relationships: `(Change)-[:HAS_DECISION]->(Decision)`,
`(Code)-[:INTRODUCES_RISK]->(Cve)`, `(Person)-[:OWNS]->(Service)`, etc.

### What it does for you


| User                         | The Brain helps with…                                                                                             |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| PR reviewer                  | "What did past similar PRs touch? Any CVE risk in the deps changed?" — bundle attached to the PR analysis result. |
| IDE / Cursor user            | "What context should I know before editing this file?" — a 4-KB context bundle in <500 ms.                        |
| Governance dashboard         | "Is this Change ready to merge?" — deterministic readiness score with green/yellow/red band + reasons.            |
| Slack                        | "/ask-brain Why was the auth refactor rejected?" — natural-language Q&A grounded in atoms.                        |
| Agent (Cursor / Claude Code) | "Should I make this edit?" — `verify` endpoint returns deterministic `pass / warn / block` verdict.               |
| You / SRE                    | Single graph view of every Change in flight, with timeline + readiness + reviewers.                               |


### The 5 invariants (don't ever break these)

1. **Atoms immutable.** Updates supersede; never PATCH.
2. **All writes via Redpanda.** Only extractors hold Neo4j write creds.
3. **All reads via Brain API.** Frontend / SDK / MCP / Slack go through it.
4. **Multi-tenant by `org_id`.** Every Cypher query is scoped; cross-tenant
  reads return 404 by design (verified in the smoke test).
5. **No service calls an LLM directly.** Only `litellm-proxy` holds keys.

### The architecture in one picture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  GitHub / ADO / Slack / Cursor / Project Analysis / Governance UI / Agents   │  L9 Distribution
└─────┬───────────────┬──────────────────┬──────────────────┬──────────────────┘
      │               │                  │                  │
      ▼               ▼                  ▼                  ▼
┌──────────┐  ┌────────────────┐  ┌──────────────┐  ┌──────────────┐
│ raw.git  │  │ raw.ide /      │  │ raw.chat /   │  │ HTTP →       │           L1 Bus (Redpanda)
│ raw.ado  │  │ raw.governance │  │ raw.pa       │  │ brain-api    │
└────┬─────┘  └────────┬───────┘  └──────┬───────┘  └──────┬───────┘
     │ (24 extractors normalize raw.* into typed Atoms)    │                    L2 Extractors
     ▼                  ▼                  ▼               │
┌──────────────────────────────────────────────────┐       │
│  Neo4j 5 (atoms + edges)  +  pgvector (embeds)   │       │                    L3 Storage
│  +  MinIO (raw)  +  Redis (hot cache)            │       │
└──────────────────────────────────────────────────┘       │
            ▲                          ▲                   │
            │                          │                   │
   ┌────────┴─────────┐      ┌─────────┴─────────┐         │
   │ 9 linkers        │      │ embedder          │         │                    L4
   │ (change_edge,    │      │ (Voyage code-3 /  │         │
   │  intel_overlay,  │      │  BGE-M3, 1024-d)  │         │
   │  readiness, …)   │      └───────────────────┘         │
   └──────────────────┘                                    │
            ▲                                              │
            │                                              ▼
   ┌────────┴────────────────────────────────────────────────────┐
   │ brain-assembler   ─ 9-step pipeline, 7 strategies           │             L5
   │ (pr_review, ide_guidance, change_view, agent_verify, …)     │
   └─────────────────────────────────────────────────────────────┘
            ▲
            │
   ┌────────┴────────────────────────────────────────────────────┐
   │ brain-api  ─ FastAPI                                        │             L6
   │ /v1/atoms  /v1/changes  /v1/query  /v1/context              │
   │ /v1/changes/{id}/verify  /v1/feedback  /v1/review-queue     │
   └─────────────────────────────────────────────────────────────┘
            ▲
            │
   ┌────────┴────────────────────────────────────────────────────┐
   │ PII gate │ RBAC │ Merkle audit chain │ Promptfoo+Langfuse   │             L7-8
   │ continuous learning (calibration, decay, finetune)          │
   └─────────────────────────────────────────────────────────────┘
```

That's it. Nine layers, five invariants, one primitive. Now let's bring it up.

---

## 2. Local setup checklist

**Audience:** you have the Cognitivtrust platform up (`docker compose up -d`
works, you can log into the UI), you have the Brain directory in your platform
checkout (`brain/` or `backend/brain/`), and you've never run the Brain before.

You'll add the Brain containers alongside the existing platform. Total time:
~5 minutes on a warm Docker, ~12 on cold.

### 2a. Prerequisites

- Docker Desktop running with at least 8 GB RAM allocated.
- Disk: 5–6 GB free for images.
- The platform is already healthy locally: backend, frontend, Redis, Postgres,
  workers, and login all work before Brain is added.
- The platform's `appnet` Docker network exists. It is auto-created after the
  first normal platform `docker compose up -d`.
- You know which local org you will test with. Most dev helpers default to
  `org_id=1`; use the real Cognitivtrust org id when testing live GitHub or
  Slack data.

You do **not** need Node, Python, or any other host-side tool. Everything
runs in containers, except optional helpers like `ngrok`.

### 2b. Know your checkout layout

Most Brain scripts assume you run commands from the platform root and that the
Brain directory is available as `brain/`. In this checkout the guide lives at
`backend/brain/`; if your tree is the same, use the matching paths below:

| Thing | Common docs path | If Brain lives under `backend/brain` |
| ----- | ---------------- | ------------------------------------ |
| Env template | `brain/.env.brain.example` | `backend/brain/.env.brain.example` |
| Compose overlay | `brain/docker-compose.brain.yml` | `backend/brain/docker-compose.brain.yml` |
| Init script | `brain/tools/init_stack.sh` | `backend/brain/tools/init_stack.sh` |
| Smoke script | `brain/tools/smoke.sh` | `backend/brain/tools/smoke.sh` |
| JWT helper | `brain/tools/print_dev_jwt.sh` | `backend/brain/tools/print_dev_jwt.sh` |

If your repo has `make brain-*` targets, use them; they are just wrappers around
the direct commands shown here. If the Make targets are not present in your
checkout, run the direct commands. In every command below, replace `brain/` with
`backend/brain/` if that is how your checkout is laid out.

### 2c. One-time bootstrap

```bash
cd <your-platform-repo>

# 1. Copy the Brain env template (one-time; edit the JWT secret).
# Use backend/brain/.env.brain.example if that is where Brain lives in your tree.
cp backend/brain/.env.brain.example .env.brain
# Edit .env.brain → set BRAIN_JWT_SECRET to a real 32+ byte value
# (you can leave the rest at defaults for local dev)

# 2. Bring everything up — platform + Brain overlay together
make brain-up
#    ↑ same as: docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml up -d

# 3. Apply Neo4j schema, Postgres migrations, create Redpanda topics, ensure MinIO buckets
make brain-init
#    Idempotent. Safe to re-run anytime you pull schema changes.

# 4. End-to-end smoke (~12 checks). Exits non-zero if anything is wrong.
make brain-smoke
```

Then bring up the Brain overlay:

```bash
# Preferred, if Make targets exist:
make brain-up

# Direct equivalent:
docker compose \
  -f docker-compose.yml \
  -f brain/docker-compose.brain.yml \
  --env-file .env.brain \
  up -d
```

Initialize Brain storage and topics:

```bash
# Preferred, if Make targets exist:
make brain-init

# Direct equivalent:
bash brain/tools/init_stack.sh
```

Run the smoke test:

```bash
# Preferred, if Make targets exist:
make brain-smoke

# Direct equivalent:
bash brain/tools/smoke.sh
```

Expected summary line (exact pass/skip counts vary by machine; `failed:` must be `0`):

```
passed: …  failed: 0  skipped: …  elapsed: …s
```

If you get that, the Brain is correctly installed and reachable.

### 2d. What you just stood up


| Container                                       | Purpose                                             | Port (host → container)     |
| ----------------------------------------------- | --------------------------------------------------- | --------------------------- |
| `brain-api`                                     | FastAPI; the only read surface                      | **18080** → 8080            |
| `brain-assembler`                               | 9-step retrieval pipeline                           | 18081 → 8081                |
| `brain-embedder`                                | Voyage / BGE wrapper for embeddings                 | 9100 (internal)             |
| `brain-extractor-realtime`                      | Celery worker; runs polling extractors today        | internal                    |
| `brain-extractor-polling`                       | Celery worker for cron pollers (NVD, GHSA, EPSS, …) | internal                    |
| `brain-linker-worker` + `brain-linker-beat`     | Linker tasks + scheduler                            | internal                    |
| `brain-learning-worker` + `brain-learning-beat` | Calibration, decay, finetune jobs                   | internal                    |
| `neo4j-brain`                                   | Atoms + edges graph                                 | 7474 (browser), 7687 (bolt) |
| `postgres-brain`                                | Embeddings, audit log, feedback, review queue       | 5433 (host)                 |
| `redpanda`                                      | Bus (raw.*, atoms.*) — shared with platform         | 9092                        |
| `minio`                                         | Raw artifact storage                                | 9000 / 9001                 |
| `redis`                                         | Hot cache + rate limiting                           | shared                      |


Optional (behind Docker Compose profiles):

From repo root, use the **same** `-f` files as `make brain-up` (platform + Brain overlay). Example:

```bash
DC="docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml"

# Cost-controlled LLM router (only when you need it):
$DC --profile llm up -d litellm-proxy

# LLM tracing UI (Langfuse v2):
$DC --profile observability up -d langfuse

# MCP server for Cursor/Claude Code (stdio; on-demand):
$DC --profile mcp build brain-mcp
```

Do **not** type literal `...` in place of compose flags — the shell treats that as invalid (you may see `unknown docker command: "compose ..."`).

---

## 3. Verify the install

`make brain-smoke` walks every architecture layer:


| Step         | What it proves                                                                                                        |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| liveness     | brain-api, brain-assembler, brain-embedder respond on `/health`                                                       |
| jwt          | Dev JWT mints, unauth call returns 401                                                                                |
| atoms        | `POST /v1/atoms` writes an Intent atom (REST → producer → bus) and `GET /v1/atoms` reads it back                      |
| seed         | The full demo Change `chg_8a2f` event sequence (intent → PR → merge → CI → CVE) is emitted                            |
| change_list  | `GET /v1/changes?limit=10` includes `chg_8a2f` (proves Kafka → `brain-extractor-stream` → Neo4j wrote a `ChangeAtom`) |
| change_view  | Single-Change endpoint returns 200 (or warns 404 if the stream path still has not materialised the row)               |
| timeline     | Assembler `change_view` strategy returns a bundle                                                                     |
| query        | Free-form `POST /v1/query` returns 200                                                                                |
| context      | `POST /v1/context` with `strategy=ide_guidance` returns 200                                                           |
| verify       | `POST /v1/changes/{id}/verify` returns a verdict                                                                      |
| cross_tenant | A JWT for org 2 sees org 1's Change as 404 — invariant #4 holds                                                       |
| backend      | Redpanda topics list; Neo4j node count; Postgres `embeddings` + `audit_log` sanity                                    |


Re-run anytime; nothing is left dirty.

---

## 4. Turn the Brain on inside the existing platform

The Brain stack is now up but the **existing Cognitivtrust platform doesn't
know about it yet**. The platform calls Brain through `brain_bridge` (in
`backend/services/brain_bridge/`) and every call is gated by a flag —
default off — so flipping flags is the safe, reversible toggle.

### 4a. Backend flags (Python)

Add to your top-level platform `.env` used by `backend`, `celery-worker`, and
`celery-beat`:

```bash
# Master switch. Off → bridge is a no-op everywhere.
BRAIN_ENABLED=true

# Platform → brain-api HTTP. Use container DNS inside compose.
BRAIN_API_URL=http://brain-api:8080

# Platform → Redpanda raw.* fork-emits.
BRAIN_REDPANDA_BOOTSTRAP=redpanda:9092

# Durable platform outbox → brain-api ingest endpoint.
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080
BRAIN_INGEST_PATH=/v1/ingest/events
BRAIN_INGEST_PRODUCER_ID=backend
BRAIN_INGEST_SHARED_SECRET_CURRENT=dev-shared-secret
BRAIN_INGEST_ALLOWED_PRODUCERS=backend

# Per-surface enables (turn on one at a time as you trust each)
BRAIN_PR_ANALYSIS=true       # GitHub/ADO PR analyzer enriched with Brain bundle
BRAIN_IDE_GUIDANCE=true      # Governance check responses include IDE-grade context
BRAIN_GOVERNANCE=true        # Governance verdicts also published to the bus
BRAIN_PHASE3=true            # Phase-3 baseline pulled from the Brain
BRAIN_SLACK=true             # Slack messages forwarded as raw.chat
BRAIN_VERIFY_AGENT=true      # /verify endpoint usable as an agent action gate
BRAIN_CHANGE_VIEW=true       # default true; the Change view UI
```

Keep `BRAIN_INGEST_SHARED_SECRET_CURRENT` exactly the same in platform `.env`
and Brain `.env.brain`. In local Docker, use `http://brain-api:8080`; do not
use `https://brain-api:8080` unless you have explicitly put TLS in front of the
container.

Restart the platform processes that consume these flags (use your project’s compose files if they differ):

```bash
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml restart backend celery-worker celery-beat
```

> Service names use hyphens, not underscores. Run `docker compose ps` to
> see the live list if anything is renamed in your fork.

Each integration point is a try/except around a try-import — if Brain is
off or down, the platform continues exactly as before. See
`brain/INTEGRATIONS.md` for the per-flag wiring map.

### 4a.1. Code-level platform changes to verify

If you are bringing this into a platform branch that does not already contain
the Brain bridge, these code paths must exist. If they are already present, you
do not need to edit code; only set env and restart.

| Platform area | File / module | Required behavior |
| ------------- | ------------- | ----------------- |
| Bridge package | `backend/services/brain_bridge/` | Exposes flags, HTTP client, and fork-emit helpers. All helpers swallow/log errors so Brain cannot break platform requests. |
| GitHub plugin | `backend/plugins/version_control/github/plugin.py` | On GitHub webhook and PR analysis, emits `raw.git` and optionally prewarms `pr_review` context when `BRAIN_ENABLED=true`. |
| ADO plugin | `backend/plugins/version_control/azure_devops/plugin.py` | Emits `raw.ado` for Azure DevOps events under the same PR-analysis flag. |
| Slack plugin | `backend/plugins/chat/slack/plugin.py` | Emits `raw.chat` and can call Brain Q&A when `BRAIN_SLACK=true`. |
| Governance API | `backend/api/v1/routes/governance.py` | Emits `raw.ide` / `raw.governance` and enriches responses when `BRAIN_GOVERNANCE` or `BRAIN_IDE_GUIDANCE` are enabled. |
| PR analysis task | `backend/tasks/pr_analysis_tasks.py` | Calls `pr_review_bundle()` and adds a `brain_context` key to the PR analysis result. |
| Phase 3 baseline | `backend/ai_engine/phase3/wrappers/baseline_wrapper.py` | Calls Brain for IDE-grade context when `BRAIN_PHASE3=true`. |
| Policy engine | `backend/services/governance/policy_engine.py` | Uses Brain verify hooks when `BRAIN_VERIFY_AGENT=true`. |
| Compose env | `docker-compose.yml` | Passes `BRAIN_INGEST_*` values into backend and worker containers. |
| Frontend routes | `frontend/src/pages/brain/*` and `frontend/src/App.jsx` | Mounts Brain pages behind `VITE_BRAIN_ENABLED=true`. |
| Nginx proxy | `frontend/nginx.conf` | Proxies `/app/brain-api/` to `brain-api:8080` for same-origin browser calls. |

The key platform rule: **no platform hot path should fail because Brain is down**.
Bridge calls should be additive, flag-gated, and non-blocking.

### 4b. Frontend flags (browser)

The platform's `frontend` container injects environment variables into
`window._env_` at startup, so flag flips don't require an image rebuild.
Add to `.env`:

```bash
VITE_BRAIN_ENABLED=true
# Leave empty for same-origin proxy (recommended for https://localhost + Brave):
# VITE_BRAIN_API_URL=
VITE_BRAIN_CHANGE_VIEW=true
VITE_BRAIN_VERIFY_AGENT=true
```

When `VITE_BRAIN_API_URL` is **unset or empty**, the SPA calls
`https://<host>/app/brain-api/...` (see `frontend/nginx.conf`), which nginx
reverse-proxies to `brain-api:8080`. That avoids **HTTPS → HTTP mixed
content** blocks in Brave, Chrome, and Safari.

If you still set `VITE_BRAIN_API_URL=http://localhost:18080`, the browser
must load the platform over **plain HTTP** or the Brain requests will be
blocked.

…then rebuild and restart the frontend container (one-time if the bundle changed):

```bash
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml build frontend
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml up -d frontend
```

Verify the runtime config:

```bash
docker exec frontend cat /usr/share/nginx/html/env.js | grep -i brain
# expect: VITE_BRAIN_ENABLED: "true", VITE_BRAIN_API_URL: "" (or omitted), …
```

If the four lines appear, the Brain UI is live in your browser.

---

## 5. Use it as a normal user (browser)

Once flags are flipped, log into the platform as you normally do. A new
**Brain** nav item appears.

### 5a. The five Brain pages


| URL (proxy mode)                              | What you see                                                                                                                                                 |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `http://localhost/app/brain/changes`          | List of every Change in flight, with status (`open`, `merged`, `blocked`), readiness band (green/yellow/red), primary owner. Click a row to open the Change. |
| `http://localhost/app/brain/changes/chg_8a2f` | The "rich Change view": intent → PRs → reviews → merges → CI → CVE timeline; `Readiness` tile with reasons; reviewers; "explain why yellow" panel.           |
| `http://localhost/app/brain/graph`            | Cytoscape-rendered atom graph for the currently-selected Change — code touched, threats introduced, decisions made, people involved.                         |
| `http://localhost/app/brain/review-queue`     | Atoms quarantined by the confidence layer (low corroboration). Admin reviewer accepts / rejects → fixes the model.                                           |
| `http://localhost/app/brain/admin/connectors` | Upload a generic-connector YAML, dry-run it against the bus, then promote when satisfied.                                                                    |


### 5b. The 60-second click-through

1. **Open the Changes list** → `http://localhost/app/brain/changes`.
  - You should see at least `chg_8a2f` (the demo Change). If empty, run
   `make brain-seed` and refresh.
  - Note the readiness band on the right of each row.
2. **Click `chg_8a2f`** → opens ChangeView.
  - Top tile: **Readiness**. The number is computed deterministically
   from CI status + policy match + threat coverage + reviewer approvals
   (see `brain/linkers/readiness_scorer.py`). Hover for breakdown.
  - Middle: **Timeline**. Every atom (intent → discussion → decision →
  code → review → merge → CI → CVE) on a vertical line.
  - Right rail: **People + Owners** + **Linked external intel** (CVEs,
  KEV entries, EPSS scores).
3. **Click `Graph`** in the side nav → renders the same Change as a node
  subgraph. Pan / zoom. Edge colors map to relation type.
4. **Click `Review Queue`** → if any atoms came in below the
  corroboration threshold, they wait here. Click "approve" to mark
   `human_verified=true` on the atom (writes a `FeedbackAtom` that the
   learning loop uses to recalibrate the model).

### 5c. JWT note (the only "gotcha" for first-time users)

The browser pulls your JWT from `localStorage.ct_jwt` (set when you log
into the platform). For local dev where you may not have a real
platform-login flow yet, you can drop a dev JWT in directly:

```bash
# Mint a 24h JWT for org_id=1, role=admin
make brain-jwt
```

Then in the browser console (F12 → Console):

```js
localStorage.setItem("ct_jwt", "<paste JWT here>");
location.reload();
```

The Brain pages now have a valid identity. (For prod, the platform's
normal login flow puts the JWT there automatically.)

---

## 6. Real-source testing

Use this section after `make brain-smoke` passes. Smoke proves the plumbing; the
steps below prove real platform events create Brain graph data.

### 6a. Smoke baseline (every layer, in ~8–15 seconds)

```bash
make brain-smoke
```

That's it. Re-runnable, color-coded, exits non-zero on real failure.
What it proves is documented in § 3 and inline at the top of
`brain/tools/smoke.sh`.

### 6a2. After you change extractor / Neo4j writer / linker code

`make brain-build` **only builds images**. Containers keep running the old
image until they are recreated.

```bash
make brain-build-restart   # build + force-recreate stream, realtime, linkers, frontend
make brain-seed            # re-emit demo events (Kafka offsets may already be past old messages)
```

To restart **only** the streaming extractors without a full rebuild:

```bash
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml restart brain-extractor-stream brain-extractor-realtime
```

Never paste placeholder ellipses (`docker compose ... restart ...`) into the
shell; always use real `-f` paths or stick to `make` targets.

### 6b. Manual REST tour (curl, 6 calls)

```bash
# Make target, if available:
JWT=$(make brain-jwt)

# Direct equivalent:
JWT=$(bash brain/tools/print_dev_jwt.sh)

# 1. List recent Changes for org_id=1
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes?limit=10" | jq

# 2. Single Change view (denormalized counts + readiness)
curl -s -H "Authorization: Bearer $JWT" \
  http://localhost:18080/v1/changes/chg_8a2f | jq

# 3. Submit your own Intent atom (REST → producer → bus → linker → Neo4j)
curl -sX POST http://localhost:18080/v1/atoms \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{
    "org_id": 1,
    "type": "intent",
    "source_system": "manual",
    "payload": {"task": "harden /reset-password", "files_touched": ["backend/api/v1/routes/auth.py"]}
  }' | jq

# 4. Free-form natural-language query (assembler picks the right strategy)
curl -sX POST http://localhost:18080/v1/query \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"q":"What changed in /reset-password recently?","org_id":1,"top_k":5}' | jq

# 5. Strategy-driven context bundle (this is what the IDE plugin calls)
curl -sX POST http://localhost:18080/v1/context \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"strategy":"ide_guidance","org_id":1,"inputs":{"files":["backend/api/v1/routes/auth.py"]}}' | jq

# 6. Agent-action verify (this is what /verify gates Cursor edits with)
curl -sX POST http://localhost:18080/v1/changes/chg_8a2f/verify \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{
    "agent": {"id":"cli-tester","kind":"custom","version":"1.0"},
    "proposed_action": {
      "kind":"code_edit",
      "summary":"add Secure cookie attribute on /reset-password",
      "files":["backend/api/v1/routes/auth.py"]
    }
  }' | jq
```

### 6c. Real GitHub PR end-to-end

There are two GitHub concepts. Do not mix them up:

| GitHub setup | Credential | Why it matters |
| ------------ | ---------- | -------------- |
| Login with GitHub | GitHub OAuth App, `GH_CLIENT_ID` / `GH_CLIENT_SECRET` | Lets a user sign in. It does **not** connect repos to Brain. |
| Repository integration | GitHub App, `GH_APP_ID`, private key, webhook secret, app slug | Sends repo, PR, push, and review webhooks to the platform. This is required for real Brain testing. |

```bash
# Make sure flags are set (see § 4a)
grep BRAIN_PR_ANALYSIS .env             # → BRAIN_PR_ANALYSIS=true
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml restart backend celery-worker celery-beat
```

Configure the GitHub App webhook URL to your public platform backend URL:

```text
https://<your-public-platform-url>/v1/plugins/github/webhooks
```

If your local stack routes API requests under `/api`, use:

```text
https://<your-ngrok-host>.ngrok-free.app/api/v1/plugins/github/webhooks
```

Localhost is not reachable from GitHub, so use `ngrok` or an equivalent tunnel:

```bash
# Terminal 1: platform is already running locally.
docker compose up -d

# Terminal 2: expose the local HTTPS/HTTP entrypoint GitHub should call.
ngrok http https://localhost:443
```

Then run the real PR test:

```bash
# 1. Confirm platform flags and restart workers.
grep -E "BRAIN_ENABLED|BRAIN_PR_ANALYSIS|BRAIN_INGEST_ENABLED" .env
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml restart backend celery-worker celery-beat

# 2. Connect GitHub in the product:
# Settings -> Integrations -> GitHub -> install the GitHub App on a test repo.

# 3. Mint a clean Change id and put it in the PR body.
docker exec brain-api python -c "from ulid import ULID; print(f'chg_{ULID()}')"
```

Add the generated id to the PR description:

```text
<!-- change-id: chg_01ARZ3NDEKTSV4RRFFQ69G5FAV -->
```

Open, update, or push to the PR so GitHub sends a webhook. Then verify in order:

```bash
# GitHub App -> Advanced -> Recent Deliveries should show 200.

# Platform received and bridge code ran.
docker logs --tail 200 celery-worker | grep -i brain

# Brain stream extractor consumed raw.git and wrote atoms.
docker logs --tail 200 brain-extractor-stream | grep -Ei "raw.git|github|change"

# Brain API can now see the Change and graph.
JWT=$(bash brain/tools/print_dev_jwt.sh)
CHANGE_ID=chg_01ARZ3NDEKTSV4RRFFQ69G5FAV

curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes?limit=50" | jq

curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes/$CHANGE_ID" | jq

curl -sX POST http://localhost:18080/v1/query \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d "{\"org_id\":1,\"mode\":\"structured\",\"filter\":{\"change_id\":\"$CHANGE_ID\",\"limit\":80}}" | jq

curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/changes/$CHANGE_ID/graph?limit=200" | jq
```

Expected result:

- `GET /v1/changes` includes your `CHANGE_ID`.
- `POST /v1/query` returns atoms with types like `code`, `review`,
  `decision`, `merge`, or `person`.
- `GET /graph` returns multiple nodes and edges. `CHANGE_SCOPE` edges mean the
  atoms share the same `change_id`; other edge types are linker-created Neo4j
  relationships.
- The platform PR analysis result includes `brain_context` when
  `BRAIN_PR_ANALYSIS=true`.

If the dev JWT defaults to `org_id=1` but your GitHub installation belongs to a
different local org, mint or use a token with the real org id. Org mismatch is
the most common reason live data appears to be missing.

### 6d. Real Slack end-to-end

Slack requires a Slack App installed into a workspace and a public webhook URL
to the platform. Configure Slack Event Subscriptions to the platform route used
by your branch, commonly:

```text
https://<your-ngrok-host>.ngrok-free.app/api/webhooks/slack/events
```

Platform requirements:

```bash
BRAIN_ENABLED=true
BRAIN_SLACK=true
BRAIN_SLACK_LLM_ENABLED=true      # optional; only needed for LLM-backed Q&A
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080
```

Test flow:

1. Install the Slack app into a test workspace/channel connected to your local
   platform org.
2. Send a message that references the same `change_id`, for example
   `Decision: approve rollout for chg_01ARZ3NDEKTSV4RRFFQ69G5FAV after auth tests pass`.
3. Wait 15–60 seconds.
4. Check `docker logs --tail 200 brain-extractor-stream | grep -Ei "raw.chat|slack"`.
5. Query the same `change_id`; expect `discussion` and possibly `decision`
   atoms from `slack_extractor`.

### 6e. Governance and policy end-to-end

This proves platform-side policies and governance checks feed the Brain:

```bash
BRAIN_ENABLED=true
BRAIN_GOVERNANCE=true
BRAIN_IDE_GUIDANCE=true
BRAIN_VERIFY_AGENT=true
```

Trigger whichever governance flow your local platform already uses, usually a
request to `POST /api/v1/governance/check` or a policy-engine check from the
UI. Then verify:

```bash
docker logs --tail 200 backend | grep -i brain
docker logs --tail 200 brain-extractor-stream | grep -Ei "raw.governance|raw.ide|governance"

JWT=$(bash brain/tools/print_dev_jwt.sh)
curl -sX POST http://localhost:18080/v1/context \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"strategy":"ide_guidance","org_id":1,"inputs":{"files":["backend/api/v1/routes/auth.py"]}}' | jq

curl -sX POST http://localhost:18080/v1/changes/chg_8a2f/verify \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"agent":{"id":"local-policy-test","kind":"custom","version":"1.0"},"proposed_action":{"kind":"code_edit","summary":"policy verification smoke","files":["backend/api/v1/routes/auth.py"]}}' | jq
```

Expected result: governance checks emit `governance_trace`, `decision`, or
`ide_prompt` atoms, and `/verify` returns `pass`, `warn`, or `block` with
reasons instead of a transport error.

### 6f. Project Analysis and external intel

Project Analysis emits code, function, dependency, and threat facts into
`raw.pa` when `BRAIN_ENABLED=true`. Run the normal platform project-analysis
flow against a test repo, then check:

```bash
docker logs --tail 200 brain-extractor-stream | grep -Ei "raw.pa|project_analysis|dependency|threat"

JWT=$(bash brain/tools/print_dev_jwt.sh)
curl -sX POST http://localhost:18080/v1/query \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"org_id":1,"mode":"structured","filter":{"types":["code","function","dependency","threat","external_intel"],"limit":80}}' | jq
```

For real vulnerability/intel overlays, set provider tokens in `.env.brain` when
available:

```bash
NVD_API_KEY=
GITHUB_API_TOKEN=
GHSA_TOKEN=
OSV_API_BASE=https://api.osv.dev
EPSS_BASE=https://api.first.org/data/v1/epss
CISA_KEV_URL=https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json
```

Restart polling workers after changing these values:

```bash
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml restart brain-extractor-polling brain-linker-worker brain-linker-beat
```

Expected result: `external_intel`, `cwe`, `exploitability`, or
`known_exploited` atoms appear, and the graph links them to affected code or
dependency atoms when the linker has enough evidence.

### 6g. Postman and browser graph verification

Import `brain/docs/postman/Brain-API.postman_collection.json`, set:

```text
brain_base = http://localhost:18080
brain_jwt = <output of bash brain/tools/print_dev_jwt.sh>
demo_change_id = <your real chg_... id>
sample_atom_id = <set after query returns atoms>
```

Run folder **12 — After PR / analysis** in order:

| Step | What it proves |
| ---- | -------------- |
| `12a GET /v1/changes` | Your real Change exists for the JWT org. |
| `12c POST /v1/query` and `12d GET /v1/atoms` | Extractors created atoms for the change. |
| `12e GET /graph` | Graph payload has nodes and edges for UI rendering. |
| `12f GET /timeline` | Assembler can narrate the change. |
| `12j POST /context pr_review` | PR review strategy works for your real repo/PR. |
| `12k POST /verify` | Agent/policy gate returns a deterministic verdict. |
| `12m POST /feedback` | Human feedback writes back to the learning stream. |

For the product UI:

1. Set `VITE_BRAIN_ENABLED=true` and leave `VITE_BRAIN_API_URL` empty for the
   same-origin `/app/brain-api` proxy.
2. Rebuild/restart frontend if needed.
3. Log into the same org that owns the GitHub/Slack installation.
4. Open `/app/brain/graph`, enter your `chg_...` id, and press Enter.
5. In DevTools Network, confirm `GET /app/brain-api/v1/changes/<id>/graph`
   returns `200` and non-empty `nodes`.

### 6h. Cursor / Claude Code (MCP)

```bash
# Build the MCP image (once)
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml --profile mcp build brain-mcp

# Add to ~/.cursor/mcp.json
# Replace PLATFORM_ROOT with the absolute path to your platform checkout
{
  "mcpServers": {
    "cognitivtrust-brain": {
      "command": "docker",
      "args": [
        "compose",
        "-f", "${PLATFORM_ROOT}/docker-compose.yml",
        "-f", "${PLATFORM_ROOT}/backend/brain/docker-compose.brain.yml",
        "--profile", "mcp", "run", "--rm", "-T", "brain-mcp"
      ],
      "env": {
        "BRAIN_API_INTERNAL_URL": "http://localhost:18080",
        "BRAIN_JWT": "<paste output of `make brain-jwt`>"
      }
    }
  }
}
```

Restart Cursor. The new tools (`brain.query`, `brain.context`,
`brain.verify`, `brain.list_changes`) appear in the MCP icon. Ask
"What did the Brain say about backend/api/v1/routes/auth.py?" and watch
Cursor call `brain.context` under the hood.

---

## 7. What's wired today vs. what's still a gap

**Honest status table** (also in `brain/INTEGRATIONS.md`):


| Surface                                            | Path                                                                                  | Status       |
| -------------------------------------------------- | ------------------------------------------------------------------------------------- | ------------ |
| PR analysis (Celery task → brain-api HTTP)         | `backend/tasks/pr_analysis_tasks.py` → `pr_review_bundle()`                           | wired        |
| GitHub webhook fork-emit + prewarm                 | `backend/plugins/version_control/github/plugin.py` → `fork_emit_raw_git()`            | wired        |
| Azure DevOps webhook fork-emit                     | `backend/plugins/version_control/azure_devops/plugin.py`                              | wired        |
| Slack fork-emit + Q&A                              | `backend/plugins/chat/slack/plugin.py`                                                | wired        |
| Governance API enrich                              | `backend/api/v1/routes/governance.py` → `enrich_governance_response()`                | wired        |
| IDE / Phase-3 baseline                             | `backend/ai_engine/phase3/wrappers/baseline_wrapper.py` → `request_phase3_baseline()` | wired        |
| Project Analysis fork-emit                         | `backend/project_analysis/meta_orchestrator_agent.py` → `fork_emit_pa_atoms()`        | wired        |
| Policy engine verify hook                          | `backend/services/governance/policy_engine.py`                                        | wired        |
| Brain frontend pages                               | `frontend/src/pages/brain/*` mounted in `App.jsx`                                     | wired        |
| **Streaming `raw.* → Neo4j` (webhook extractors)** | `brain-extractor-stream` → `extractors._framework.stream_runner`                      | wired        |
| **Real-time linkers (edges + readiness)**          | `brain-linker-runtime` → `python -m linkers.runtime`                                  | wired        |
| MCP gateway in Cursor                              | manual `~/.cursor/mcp.json` snippet                                                   | manual setup |
| LiteLLM proxy / Langfuse                           | optional, behind compose profiles                                                     | opt-in       |


`brain-extractor-realtime` still runs **Celery** (polling + generic task queues
only). `brain-extractor-stream` is the long-lived asyncio process that
runs every `WebhookExtractor.consume_loop()` so `make brain-seed` and live
GitHub fork-emits materialise into Neo4j. `brain-linker-runtime` consumes
`atoms.*` and writes graph edges (including `change_edge_linker` readiness)
once atoms land in the graph.

`POST /v1/atoms` still publishes canonical atoms to the bus for ad-hoc tests;
downstream linkers behave the same as for extractor-emitted atoms.

---

## 8. Watching what's happening

### 8a. Logs (Make targets)

```bash
make brain-ps                 # status of every Brain container
make brain-logs               # tail all Brain services
make brain-tail SVC=brain-api # tail one service
```

### 8b. The data, where it lives


| You want to inspect…                          | Run this                                                                                  |
| --------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Atoms + edges (Neo4j)                         | `make brain-shell-neo4j` then `MATCH (n) RETURN labels(n), count(n);`                     |
| Embeddings, audit log, feedback, review queue | `make brain-shell-pg` then `\dt`                                                          |
| Topics on the bus                             | `docker exec redpanda rpk topic list`                                                     |
| What's on `raw.git` right now                 | `docker exec redpanda rpk topic consume raw.git -n 5 -o end`                              |
| Raw artifact blobs                            | MinIO console at [http://localhost:9001](http://localhost:9001) (creds from `.env.brain`) |
| HTTP traces / latency / verdicts              | `curl http://localhost:18080/metrics` (Prometheus)                                        |
| LLM call traces (if Langfuse profile is up)   | [http://localhost:3000](http://localhost:3000)                                            |


### 8c. Browser dev-tools (UI debugging)

When you load `/app/brain/changes`:

1. Network tab → look for `GET …/app/brain-api/v1/changes?…` (same-origin) **or**
  your explicit `VITE_BRAIN_API_URL` host.
2. If 401 → `localStorage.ct_jwt` is missing or expired (re-mint with
  `make brain-jwt`, set in console).
3. If CORS error → you are probably calling `http://localhost:18080` from an
  HTTPS page; clear `VITE_BRAIN_API_URL` and use the `/app/brain-api` proxy.
4. If 200 but page is empty → no Changes for your org_id, or
  `brain-extractor-stream` is still on an old image / not consuming.
   Run `make brain-ps`, then `make brain-build-restart && make brain-seed`,
   and refresh.

---

## 9. Troubleshooting

### Webhooks via ngrok (Slack + GitHub)

Local webhooks need a public URL. **ngrok is user-managed** (not started by compose):

```bash
# Terminal 1 — platform HTTPS (nginx on 443)
docker compose up -d

# Terminal 2 — expose localhost
ngrok http https://localhost:443
```

Copy the `https://….ngrok-free.app` URL from the ngrok UI or `curl -s http://127.0.0.1:4040/api/tunnels`.

| Provider | Webhook URL |
| -------- | ----------- |
| GitHub App / repo webhook | `{NGROK_URL}/v1/plugins/github/webhooks` or `{NGROK_URL}/api/v1/plugins/github/webhooks` if your local edge uses `/api` |
| Slack Event Subscriptions | `{NGROK_URL}/api/webhooks/slack/events` |

Platform `.env` must include (then restart `backend`, `celery-worker`, `celery-beat`):

```bash
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080
BRAIN_INGEST_SHARED_SECRET_CURRENT=dev-shared-secret
BRAIN_SLACK=true
```

`.env.brain` should set `NEO4J_URI=bolt://neo4j-brain-fresh:7687` when using the fresh graph.

Quick pipeline check: `bash scripts/brain-pipeline-check.sh`

Flow: `plugins.py` → `webhook_events` + `brain_outbox_events` → Celery beat dispatch → `brain-api` `/v1/ingest/events` → Redpanda `raw.git` / `raw.chat` → `brain-extractor-stream` → Neo4j.


| Symptom                                                               | Cause                                                                                                                                          | Fix                                                                                                                                                            |
| --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `no such service: brain-linker` when running `docker compose build …` | The Docker **service** names are `brain-linker-worker`, `brain-linker-runtime`, and `brain-linker-beat` (the **image** is `brain-linker`).     | Use `make brain-build` or list those service names explicitly.                                                                                                 |
| `make brain-up` says `network appnet declared as external …`          | Platform compose hasn't created `platform_appnet` yet                                                                                          | Run `docker compose up -d` (no `-f` overlay) once first, then `make brain-up`.                                                                                 |
| `POST /v1/atoms` hangs ~10 s on a fresh image                         | spaCy `en_core_web_lg` auto-download                                                                                                           | Rebuild: `make brain-rebuild`. Image bakes the small model.                                                                                                    |
| `GET /v1/changes` empty after seed                                    | `ChangeCorrelator` skipped `secure_intent` (e.g. unknown `source`), or PR markers used short demo id `chg_8a2f` while regex expected ULID-only | Fixed in extractors: mint when `change_id` is preset or `source` is IDE-ish; markers accept short ids. Rebuild: `make brain-build-restart && make brain-seed`. |
| `unknown docker command: "compose ..."`                               | Literal `...` was pasted from a doc placeholder                                                                                                | Use real flags: `docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml …` or `make brain-build-restart`.                              |
| `GET /v1/changes/chg_8a2f` → 404 right after `make brain-seed`        | `brain-extractor-stream` or `brain-linker-runtime` not running / unhealthy / old image                                                         | `make brain-ps`; `make brain-build-restart`; wait a few seconds; `make brain-seed`.                                                                            |
| Brain nav doesn't appear in browser after `VITE_BRAIN_ENABLED=true`   | Frontend image still has old bundle that didn't read `window._env_`                                                                            | `docker compose build frontend && docker compose up -d frontend`. Then check `docker exec frontend cat /usr/share/nginx/html/env.js`.                          |
| `litellm-proxy` restart-loops                                         | It's behind `--profile llm` and only starts when explicitly enabled                                                                            | Either ignore (Brain works without it) or `docker compose --profile llm up -d litellm-proxy`.                                                                  |
| Cursor doesn't see Brain tools                                        | `~/.cursor/mcp.json` snippet not added                                                                                                         | See § 6h.                                                                                                                                                      |
| 401 on every call from Postman / curl                                 | JWT expired or wrong `BRAIN_JWT_SECRET`                                                                                                        | Mint a fresh one with `make brain-jwt`. Restart `brain-api` if you changed the secret.                                                                         |
| `make brain-init` warns about "errors" in Neo4j                       | Constraints already exist (idempotent re-run)                                                                                                  | Safe to ignore. To verify: `make brain-shell-neo4j` then `SHOW INDEXES;`.                                                                                      |


---

## 10. Reference

### 10a. Make targets (run `make help` for the live list)


| Target                                            | What it does                                                                                               |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `make brain-up`                                   | `docker compose up -d` for platform + Brain overlay                                                        |
| `make brain-up-init`                              | Up + run `init_stack.sh` (first-time bootstrap)                                                            |
| `make brain-init`                                 | Idempotent: Neo4j schema + Postgres migrations + Redpanda topics                                           |
| `make brain-down`                                 | Stop containers (volumes preserved)                                                                        |
| `make brain-restart`                              | Restart all `brain-`* services                                                                             |
| `make brain-rebuild`                              | Rebuild all `brain-*` images then restart                                                                  |
| `make brain-build`                                | Rebuild stream + linker + extractor + frontend images only (**does not** restart containers)               |
| `make brain-build-restart`                        | Same images as `brain-build`, then **force-recreate** those services so new code runs                      |
| `make brain-ps`                                   | Status of every Brain + dependency container                                                               |
| `make brain-logs`                                 | Tail logs of all Brain services                                                                            |
| `make brain-tail SVC=brain-api`                   | Tail logs of one service                                                                                   |
| `make brain-seed`                                 | Emit the demo Change `chg_8a2f` event sequence                                                             |
| `make brain-smoke`                                | End-to-end smoke (`init_stack` + health + REST + seed + **changes list** + verify + RBAC + backend sanity) |
| `make brain-jwt`                                  | Print a fresh dev JWT for `org_id=1, role=admin` (24h)                                                     |
| `make brain-mcp`                                  | Run `brain-mcp` once (stdio) for piping JSONRPC                                                            |
| `make brain-shell-api`                            | Bash inside `brain-api`                                                                                    |
| `make brain-shell-neo4j`                          | cypher-shell against `neo4j-brain`                                                                         |
| `make brain-shell-pg`                             | psql against `postgres-brain`                                                                              |
| `make brain-test-{unit,integration,e2e,security}` | Run that pytest suite inside `brain-api`                                                                   |


### 10b. URLs


| URL                                                                      | What it is                              |
| ------------------------------------------------------------------------ | --------------------------------------- |
| [http://localhost:18080/health](http://localhost:18080/health)           | brain-api liveness                      |
| [http://localhost:18080/ready](http://localhost:18080/ready)             | brain-api readiness (deps connected)    |
| [http://localhost:18080/docs](http://localhost:18080/docs)               | OpenAPI / Swagger UI                    |
| [http://localhost:18080/metrics](http://localhost:18080/metrics)         | Prometheus metrics                      |
| [http://localhost:18081/health](http://localhost:18081/health)           | brain-assembler liveness                |
| [http://localhost:7474/](http://localhost:7474/)                         | Neo4j browser (creds from `.env.brain`) |
| [http://localhost:9001/](http://localhost:9001/)                         | MinIO console                           |
| [http://localhost/app/brain/changes](http://localhost/app/brain/changes) | Browser UI (with proxy)                 |


### 10c. Backend flags


| Flag                 | Surface                                          |
| -------------------- | ------------------------------------------------ |
| `BRAIN_ENABLED`      | master switch; off → no-op everywhere            |
| `BRAIN_PR_ANALYSIS`  | PR analyzer enrichment + GitHub/ADO fork-emit    |
| `BRAIN_IDE_GUIDANCE` | Governance check responses get IDE-grade context |
| `BRAIN_GOVERNANCE`   | Governance verdicts published to bus             |
| `BRAIN_PHASE3`       | Phase-3 baseline pulled from Brain               |
| `BRAIN_SLACK`        | Slack messages forwarded as `raw.chat`           |
| `BRAIN_VERIFY_AGENT` | `/verify` endpoint accessible as agent gate      |
| `BRAIN_CHANGE_VIEW`  | Change-view UI (default true)                    |


### 10d. Frontend flags


| Flag                           | Effect                                                                                                                                                                                                               |
| ------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_BRAIN_ENABLED=true`      | Mounts the 5 Brain pages and shows the nav                                                                                                                                                                           |
| `VITE_BRAIN_API_URL`           | Optional override. **Leave unset** in Docker so the SPA uses `/app/brain-api` (same-origin; works with HTTPS + Brave). Set `http://localhost:18080` only when the UI is served over plain HTTP or for `npm run dev`. |
| `VITE_BRAIN_CHANGE_VIEW=true`  | Show ChangeView (default true)                                                                                                                                                                                       |
| `VITE_BRAIN_VERIFY_AGENT=true` | Show the verify panel inside ChangeView                                                                                                                                                                              |


---

## You're done

If you got here by following sections 2 → 3 → 4 → 5 in order, you now have:

- A live Brain stack with 11 new containers, 49 topics, and a populated graph.
- A platform that calls into it on every PR / governance check / IDE hook /
Slack message — all reversible by flipping `BRAIN_ENABLED=false`.
- A browser UI showing every Change in flight, with readiness scores and
graph views.
- One reproducible smoke (`make brain-smoke`) that proves all of the above
in one run (typically well under a minute on a warm laptop).

For deeper reading, the plans in `.cursor/plans/context_brain_v1_*.md` are
the source of truth for design decisions; the ADRs in `brain/docs/adr/`
explain the irreversible ones.
