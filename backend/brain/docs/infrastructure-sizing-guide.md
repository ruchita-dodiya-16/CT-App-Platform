# Brain — Infrastructure Sizing Guide (Platform + DevOps)

**Audience:** Platform / DevOps / SRE — anyone provisioning VMs, K8s nodes, or
Docker hosts for the Context Brain stack.
**Goal:** Help you decide *how much CPU, RAM, and disk* to allocate for each
container, *why*, and *how to scale* it as load grows.
**Source of truth:**

- `backend/brain/docker-compose.brain.yml` — current container set and `deploy.resources.limits`.
- `backend/brain/PRODUCTION_READINESS.md` §4 — per-tier sizing.
- `backend/brain/RUNBOOK.md` — runtime ops + scaling triggers.

If a number in this doc disagrees with the compose file, the compose file
wins — please update this doc in the same PR.

---

## 1. TL;DR — host sizing by tier

| Tier  | Profile                    | Min host (vCPU / RAM / disk) | Recommended host           |
|-------|----------------------------|------------------------------|----------------------------|
| **Dev / local**       | One person, no real traffic        | 8 vCPU / 16 GB / 60 GB SSD   | 8 vCPU / 16 GB             |
| **S — 1 org, ≤5 repos**   | Pilot / staging                    | 8 vCPU / 16 GB / 100 GB SSD  | 8 vCPU / 24 GB             |
| **M — 1–5 orgs, ≤25 repos** | Small prod / shared staging        | 16 vCPU / 32 GB / 250 GB SSD | 16 vCPU / 48 GB            |
| **L — 5–20 orgs, ≤100 repos** | Real prod                          | 32 vCPU / 64 GB / 500 GB SSD | Multi-node / K8s, see §6   |
| **XL — 20+ orgs, 100+ repos** | Scale-out prod                     | Multi-node only              | K8s w/ managed PG + Neo4j cluster + Redpanda cluster |

These assume **one dedicated Brain stack per deployment** (multi-tenancy is
done inside Neo4j/Postgres by `org_id`, not by running multiple stacks).

> Rule of thumb: sum the container limits in §3, add ~25 % headroom for OS +
> Docker daemon + bursts. That's your host RAM target.

---

## 2. What each container is (one-liner)

The stack has four groups. Tags below match `docker-compose.brain.yml`.

### Group A — Storage (stateful, can't scale out trivially)

| Container        | What it is                                                                  |
|------------------|------------------------------------------------------------------------------|
| `neo4j-brain`    | Graph database. Holds every atom and edge. The Brain's long-term memory.     |
| `postgres-brain` | Postgres + pgvector. Holds embeddings, audit log (Merkle chain), feedback, review queue, generic-connector configs. |
| `redpanda`       | Kafka-compatible event log (`raw.*` and `atoms.*` topics). The bus.          |
| `minio`          | S3-compatible object store. Holds raw webhook payloads and large artifacts.  |

### Group B — Application services (stateless, scale horizontally)

| Container         | What it is                                                                 |
|-------------------|----------------------------------------------------------------------------|
| `brain-api`       | FastAPI HTTP service. The **only** read path into the graph. JWT-gated.   |
| `brain-assembler` | Builds context bundles (9-step pipeline, 7 strategies). Read-heavy.       |
| `brain-embedder`  | Wraps the embedding model (Voyage / BGE). Turns text into vectors.        |

### Group C — Workers (background, scale by replicas)

| Container                  | What it is                                                            |
|----------------------------|------------------------------------------------------------------------|
| `brain-extractor-realtime` | Celery worker. Processes synchronous webhook fan-outs.                 |
| `brain-extractor-stream`   | Long-running aiokafka consumer. Drains `raw.*` topics → Neo4j.         |
| `brain-extractor-polling`  | Celery beat + worker. Polls external feeds (NVD, GHSA, EPSS, …).       |
| `brain-extractor-generic`  | Runs the generic YAML-configured connectors.                            |
| `brain-linker-worker`      | Celery worker. Runs batch linkers (e.g. similarity, ownership).        |
| `brain-linker-runtime`     | Real-time aiokafka linkers (change_edge, decision, intel_overlay, …).  |
| `brain-linker-beat`        | Celery beat scheduler for linker batch jobs.                            |
| `brain-learning-worker`    | Celery worker for calibration / decay / fine-tune.                     |
| `brain-learning-beat`      | Celery beat for learning jobs.                                          |

### Group D — Optional / profile-gated

| Container         | Profile           | What it is                                                       |
|-------------------|-------------------|------------------------------------------------------------------|
| `litellm-proxy`   | `llm`             | LLM router. Only path to provider APIs.                          |
| `langfuse`        | `observability`   | LLM tracing UI (Langfuse v2).                                    |
| `brain-mcp`       | `mcp`             | Node MCP stdio server for Cursor / Claude Code.                  |
| `neo4j-brain-fresh` | `neo4j-fresh`   | Spare Neo4j instance for backfill / recovery experiments.        |

---

## 3. Per-container resource requirements

Numbers below are the **current compose-file limits** (dev / S tier) and the
**recommended ceilings** for M / L tiers. They map 1:1 to Kubernetes
`resources.requests` / `limits`.

### 3.1 Storage tier

#### `neo4j-brain` — graph database

| Setting             | Dev / S | M           | L                    | Why                                                                 |
|---------------------|---------|-------------|----------------------|---------------------------------------------------------------------|
| RAM (limit)         | **3 GB**     | 6 GB        | 12 GB                | Heap + page cache + native memory. Page cache must fit hot subgraph. |
| CPU (limit)         | **2.0 vCPU** | 2.0 vCPU    | 4.0 vCPU             | Cypher query parallelism + APOC procs.                              |
| Heap (`-Xmx`)       | **1.5 GB**   | 3 GB        | 6 GB                 | Set in `NEO4J_dbms_memory_heap_max__size`. Half of RAM is a good start. |
| Page cache          | **0.5 GB**   | 2 GB        | 4 GB                 | Set in `NEO4J_dbms_memory_pagecache_size`. The bigger, the fewer disk reads. |
| Disk                | 20 GB SSD    | 80 GB SSD   | 200 GB SSD           | Growth ≈ 50–500 MB per active repo per month. SSD is required (random reads). |
| IOPS               | gp3 standard | 3 000+ IOPS | 6 000+ IOPS, NVMe   | Index lookups are random reads.                                     |

**Heads-up:** Neo4j Community Edition is single-instance (no clustering). For
L+ you scale **up**, not out. ADR-003 documents this choice.

#### `postgres-brain` — pgvector + audit + feedback

| Setting     | Dev / S      | M            | L           | Why                                                              |
|-------------|--------------|--------------|-------------|------------------------------------------------------------------|
| RAM         | **1 GB**     | 2 GB         | 4 GB        | Holds HNSW vector index hot pages + audit chain working set.     |
| CPU         | **1.0 vCPU** | 1.5 vCPU     | 2.0 vCPU    | Vector search is CPU-bound (HNSW traversal).                     |
| Disk        | 20 GB SSD    | 50 GB SSD    | 150 GB SSD  | Embeddings dominate. ~10–100 MB / org / month.                   |
| IOPS        | gp3 standard | 3 000+ IOPS  | 6 000+ IOPS | Random reads on vector index pages.                              |

For L+ consider a managed Postgres (RDS / Cloud SQL) and remove this container.

#### `redpanda` — event bus

| Setting        | Dev / S     | M            | L            | Why                                                                 |
|----------------|-------------|--------------|--------------|---------------------------------------------------------------------|
| RAM (limit)    | **1.5 GB**  | 4 GB         | 8 GB         | `--memory=1G` is configured at process level; container needs headroom for the broker + Wasm + admin. |
| CPU            | **1.5 vCPU**| 2 vCPU       | 4 vCPU       | `--smp=1` in compose (dev). Bump `--smp` per CPU you give it.       |
| Disk           | 10 GB SSD   | 100 GB SSD   | 300 GB SSD   | Log retention: 7 days `raw.*`, 30 days `atoms.*`. Sized in `infra/redpanda/topics.yaml`. |
| IOPS           | gp3         | 3 000+ IOPS  | 6 000+ IOPS  | Sequential writes / reads — favors throughput over IOPS.           |

For L+ run a 3-node Redpanda cluster (replication=3) and switch off `--mode dev-container`.

#### `minio` — object storage

| Setting | Dev / S      | M       | L                                       | Why                                                  |
|---------|--------------|---------|-----------------------------------------|------------------------------------------------------|
| RAM     | **512 MB**   | 1 GB    | Replace with S3 / GCS                   | MinIO is lightweight; the data is the cost.          |
| CPU     | **0.5 vCPU** | 1 vCPU  | Replace                                 |                                                      |
| Disk    | 10 GB        | 50 GB   | 200 GB+ (or S3)                         | Raw webhook payloads + external-feed archives.       |

For L+, swap MinIO for real S3 / GCS. Point `MINIO_ENDPOINT` at the S3 endpoint.

### 3.2 Application services

#### `brain-api` — FastAPI

| Setting | Dev / S      | M            | L                       |
|---------|--------------|--------------|--------------------------|
| RAM     | **1 GB**     | 1 GB / replica | 2 GB / replica         |
| CPU     | **1 vCPU**   | 1 vCPU / replica | 2 vCPU / replica     |
| Replicas | 1           | 2            | 3+ (behind a load balancer) |

**Notes:** stateless; scales horizontally. Mostly I/O-bound (Neo4j + Redis +
Redpanda producer). p95 latency targets in `ARCHITECTURE.md` §"Latency budgets".

#### `brain-assembler` — context pipeline

| Setting | Dev / S      | M            | L                |
|---------|--------------|--------------|-------------------|
| RAM     | **1.5 GB**   | 1.5 GB / replica | 3 GB / replica |
| CPU     | **1.5 vCPU** | 1.5 vCPU / replica | 2 vCPU / replica |
| Replicas | 1           | 1–2          | 3+                |

**Notes:** Read-heavy. Holds bundle cache in memory; bigger heap → fewer
Neo4j round-trips. Calls LiteLLM for rerank/critique — when LiteLLM is on,
factor its latency into the 5 s timeout (`BRAIN_ASSEMBLER_PR_TIMEOUT_MS`).

#### `brain-embedder` — embedding model wrapper

| Setting | Dev / S      | M            | L                                |
|---------|--------------|--------------|----------------------------------|
| RAM     | **1.5 GB**   | 2 GB         | 3 GB / replica                   |
| CPU     | **1.0 vCPU** | 2 vCPU       | 4 vCPU / replica (or 1 GPU)      |
| Replicas | 1           | 1            | 2+                                |

**Notes:** If using **Voyage / OpenAI** via LiteLLM, the embedder is a thin
HTTP wrapper — small RAM is fine. If running a **local sentence-transformer**
model in-process, allocate 2–4 GB and consider a GPU for L+.

### 3.3 Workers

All workers are stateless. Scale them by **adding replicas**, not by giving
one replica more CPU.

| Container                  | Dev / S            | M                  | L                          | Scaling signal                          |
|----------------------------|--------------------|--------------------|----------------------------|------------------------------------------|
| `brain-extractor-realtime` | 1 GB / 1 vCPU      | 1 GB / 1 vCPU × 2  | 1 GB × 3+                  | Celery queue depth `analysis`            |
| `brain-extractor-stream`   | 1 GB / 1 vCPU      | 1 GB / 1 vCPU × 1  | 1 GB × 2 (per partition group) | `rpk group describe` lag                  |
| `brain-extractor-polling`  | 1 GB / 1 vCPU      | 1 GB / 1 vCPU      | 1 GB × 2                   | Polling beat backlog                     |
| `brain-extractor-generic`  | 512 MB / 0.5 vCPU  | 1 GB / 1 vCPU      | 1 GB × 2                   | per-connector lag                        |
| `brain-linker-worker`      | 1 GB / 1 vCPU      | 1 GB / 1 vCPU × 2  | 1 GB × 4 (concurrency=8)   | Celery queue depth `default`/`brain_bridge` |
| `brain-linker-runtime`     | **512 MB / 0.5 vCPU** | 1 GB / 1 vCPU   | 1 GB × 2 (per partition)   | Kafka consumer lag on `atoms.*`           |
| `brain-linker-beat`        | 256 MB / 0.25 vCPU | 256 MB / 0.25 vCPU | 256 MB / 0.25 vCPU         | Singleton (never scale out).             |
| `brain-learning-worker`    | 768 MB / 0.5 vCPU  | 1 GB / 1 vCPU      | 1.5 GB × 2                 | Pending feedback batches                 |
| `brain-learning-beat`      | 256 MB / 0.25 vCPU | 256 MB / 0.25 vCPU | 256 MB / 0.25 vCPU         | Singleton.                                |

> **Beat singletons:** `brain-linker-beat` and `brain-learning-beat` must run
> as **exactly one** replica. Two of them double-fire scheduled jobs. Pin
> with K8s `replicas: 1` + `strategy: Recreate`.

### 3.4 Optional services

| Container        | RAM / CPU                                  | Notes                                                                 |
|------------------|--------------------------------------------|-----------------------------------------------------------------------|
| `litellm-proxy`  | 512 MB / 0.5 vCPU                          | Stateless. Only enable when LLM features are on.                      |
| `langfuse`       | 512 MB / 0.5 vCPU                          | Optional tracing UI. Needs its own Postgres DB (see compose comments). |
| `brain-mcp`      | 256 MB / 0.25 vCPU                         | Spawned on-demand by MCP host. Not "always on."                       |

---

## 4. Aggregate footprint — what does it add up to?

Sum of `deploy.resources.limits` from `docker-compose.brain.yml` for the
default (S-tier) profile:

| Group                              | RAM        | vCPU        |
|------------------------------------|------------|-------------|
| Storage (Neo4j + PG + Redpanda + MinIO) | **6.0 GB** | **5.0**     |
| Application (api + assembler + embedder) | **4.0 GB** | **3.5**     |
| Extractor workers (4 containers)   | **3.5 GB** | **3.5**     |
| Linker workers (3 containers)      | **1.75 GB**| **1.75**    |
| Learning workers (2 containers)    | **1.25 GB**| **0.75**    |
| **Total at S-tier limits**         | **~16.5 GB** | **~14.5**   |
| OS + Docker overhead (~25 %)       | ~4 GB      | ~3          |
| **Recommended host floor**         | **~20 GB** | **~16 vCPU**|

That's why **the dev / S host minimum is 16 GB + 8 vCPU** — most containers
sit well below their limits at idle, but bursts overlap. If you give the host
less, you'll see OOM-kills on Neo4j first.

For M tier, **double everything except `neo4j-brain` heap** (which you
quadruple — 1.5 GB → 6 GB heap, 6 GB total).

For L tier, **split**:

- Storage onto a separate host (or managed services).
- Application + workers across 2–3 worker nodes.

---

## 5. Disk and growth planning

### Volumes mounted by the compose file

```
volumes/brain/neo4j/data     ← graph data (the only irreplaceable volume)
volumes/brain/neo4j/logs
volumes/brain/postgres        ← embeddings, audit, feedback
volumes/brain/redpanda        ← bus log (replayable for 7–30 d)
volumes/brain/minio           ← raw payloads / artifacts
```

### Growth rates (order of magnitude, per org per month)

| Store          | Growth                                                  | Driver                                                  |
|----------------|---------------------------------------------------------|---------------------------------------------------------|
| Neo4j          | **50 – 500 MB** per active repo                         | Atom + edge density (more PRs / commits = more atoms)   |
| Postgres-brain | **10 – 100 MB**                                         | Embeddings table + audit Merkle chain                   |
| Redpanda       | **bounded** by retention (7 d raw + 30 d atoms)         | Configured in `infra/redpanda/topics.yaml`              |
| MinIO          | **0.5 – 5 GB**                                          | Raw GitHub payloads + external feed snapshots           |
| Backups        | Plan for **1.5×** total stateful disk                   | Off-host backups + retention                            |

**Backup what matters:**

- `volumes/brain/neo4j/data` — **must back up** (no rebuild possible if lost beyond bus retention window)
- `volumes/brain/postgres` — **must back up** (audit chain integrity)
- `volumes/brain/redpanda` — recoverable from upstream sources, but losing it forces a slow rebuild
- `volumes/brain/minio` — recoverable from upstream webhooks within source retention

---

## 6. Scaling — when to do what

### Vertical (give one container more)

| Symptom                                           | Action                                          |
|---------------------------------------------------|-------------------------------------------------|
| Neo4j query p95 > 500 ms at low load              | Raise `pagecache` size, then heap.              |
| Neo4j OOM-killed                                  | Raise container limit and `-Xmx` together.      |
| Postgres vector search slow                       | Raise RAM (HNSW index needs hot pages).         |
| Redpanda consumer lag with low CPU                | Raise `--smp` and container CPU.                |

### Horizontal (add replicas)

| Symptom                                           | Action                                          |
|---------------------------------------------------|-------------------------------------------------|
| `brain-api` CPU > 70 % sustained                  | Add replicas. It's stateless.                   |
| `brain-assembler` p95 > target                    | Add replicas; check LiteLLM latency first.      |
| `brain-extractor-stream` consumer lag growing     | Add replica per Redpanda partition.             |
| `brain-linker-runtime` lag on `atoms.*`           | Add replica (Kafka group rebalances).           |
| Celery queue depth growing                        | Add `brain-linker-worker` or `brain-extractor-realtime` replicas. |

### Things you **cannot** scale horizontally

- `neo4j-brain` — Community Edition is single-instance. Scale up only. For HA, plan a V2 migration to Neo4j Enterprise or AuraDB.
- `brain-linker-beat` and `brain-learning-beat` — Celery beat singletons. Two of them double-fire scheduled jobs.

---

## 7. Network and ports

Internal traffic only (all on the `appnet` Docker network) unless a host
port is listed below.

| Port (host) | Container     | Why exposed                                  |
|-------------|---------------|----------------------------------------------|
| **18080**   | `brain-api`   | Public REST API. Should be behind your ingress / LB. |
| **18081**   | `brain-assembler` | Internal-only in prod; map only for debugging. |
| **7474**    | `neo4j-brain` | Browser UI. Block in prod.                   |
| **7687**    | `neo4j-brain` | Bolt driver. Internal only.                  |
| **9001**    | `minio`       | Console. Block in prod.                      |

**Open egress (outbound) Brain needs:**

- LLM provider endpoints (Anthropic, OpenAI, Voyage) — only from `litellm-proxy`.
- GitHub / ADO / Slack / Jira APIs — from `brain-extractor-polling` and `brain-extractor-generic`.
- External feeds (NVD, GHSA, EPSS, CISA KEV, MITRE) — from `brain-extractor-polling`.

Everything else is internal.

---

## 8. Quick reference (paste-into-runbook table)

This is the canonical sizing table. Reproduce in Terraform / Helm values /
K8s manifests.

| Service                    | dev/S RAM | dev/S CPU | M RAM | M CPU | L RAM | L CPU | Scale-out? |
|----------------------------|-----------|-----------|-------|-------|-------|-------|-------------|
| `neo4j-brain`              | 3 GB      | 2.0       | 6 GB  | 2.0   | 12 GB | 4.0   | No (vertical only) |
| `postgres-brain`           | 1 GB      | 1.0       | 2 GB  | 1.5   | 4 GB  | 2.0   | Managed PG for L+ |
| `redpanda`                 | 1.5 GB    | 1.5       | 4 GB  | 2.0   | 8 GB  | 4.0   | Cluster for L+ |
| `minio`                    | 512 MB    | 0.5       | 1 GB  | 1.0   | S3    | —     | Replace with S3 for L+ |
| `brain-api`                | 1 GB      | 1.0       | 1 GB × 2 | 1 × 2 | 2 GB × 3+ | 2 × 3+ | Yes |
| `brain-assembler`          | 1.5 GB    | 1.5       | 1.5 GB × 2 | 1.5 × 2 | 3 GB × 3+ | 2 × 3+ | Yes |
| `brain-embedder`           | 1.5 GB    | 1.0       | 2 GB  | 2.0   | 3 GB × 2 | 4 × 2 | Yes |
| `brain-extractor-realtime` | 1 GB      | 1.0       | 1 GB × 2 | 1 × 2 | 1 GB × 3+ | 1 × 3+ | Yes |
| `brain-extractor-stream`   | 1 GB      | 1.0       | 1 GB  | 1.0   | 1 GB × 2 | 1 × 2 | Yes (per Kafka partition) |
| `brain-extractor-polling`  | 1 GB      | 1.0       | 1 GB  | 1.0   | 1 GB × 2 | 1 × 2 | Yes |
| `brain-extractor-generic`  | 512 MB    | 0.5       | 1 GB  | 1.0   | 1 GB × 2 | 1 × 2 | Yes |
| `brain-linker-worker`      | 1 GB      | 1.0       | 1 GB × 2 | 1 × 2 | 1 GB × 4 | 1 × 4 | Yes |
| `brain-linker-runtime`     | 512 MB    | 0.5       | 1 GB  | 1.0   | 1 GB × 2 | 1 × 2 | Yes |
| `brain-linker-beat`        | 256 MB    | 0.25      | 256 MB | 0.25 | 256 MB | 0.25 | **No (singleton)** |
| `brain-learning-worker`    | 768 MB    | 0.5       | 1 GB  | 1.0   | 1.5 GB × 2 | 1 × 2 | Yes |
| `brain-learning-beat`      | 256 MB    | 0.25      | 256 MB | 0.25 | 256 MB | 0.25 | **No (singleton)** |
| `litellm-proxy` (opt.)     | 512 MB    | 0.5       | 512 MB | 0.5  | 1 GB × 2 | 1 × 2 | Yes |
| `langfuse` (opt.)          | 512 MB    | 0.5       | 1 GB  | 1.0   | 2 GB  | 1.0   | No (needs own DB) |

---

## 9. Monitoring and autoscaling triggers

What Platform / DevOps should put dashboards and alerts on:

| Metric                                             | Where it lives                          | Alert when                                                  |
|----------------------------------------------------|------------------------------------------|--------------------------------------------------------------|
| `brain-api` p95 latency on `/v1/context`           | Prometheus (`/metrics`) → Grafana       | > 5 s (or strategy-specific target — see ADR-004)            |
| Container RSS vs limit                             | cAdvisor / Docker stats                 | RSS > 80 % of limit for 5 min                                |
| `neo4j-brain` heap usage                           | Neo4j metrics endpoint                  | Heap > 80 % for 5 min → bump `-Xmx`                          |
| Redpanda consumer lag on `atoms.*`                 | `rpk group describe brain-linker.*`     | Lag > 10 k messages or growing for 5 min                     |
| Celery queue depth (RabbitMQ for platform; Celery for Brain workers) | RabbitMQ mgmt UI / Celery flower        | Depth > 1 000 for 5 min                                      |
| Outbox dispatch DLQ rate                           | Platform `brain_outbox_events` table    | DLQ rate > 0.1 % over 1 h                                    |
| Neo4j disk usage                                   | Node exporter                           | > 75 % full → plan disk expansion                            |
| Postgres disk usage                                | Node exporter                           | > 75 % full                                                  |
| Embedder p95                                       | `/metrics` on `brain-embedder`          | > 1 s for 5 min → add replica                                |

K8s HPA-friendly autoscaling signals:

- `brain-api` / `brain-assembler` / `brain-embedder` → CPU utilization (60–70 % target).
- `brain-extractor-stream` / `brain-linker-runtime` → Kafka consumer lag (KEDA / Keda scaler).
- `brain-extractor-realtime` / `brain-linker-worker` / `brain-learning-worker` → Celery queue depth (KEDA RabbitMQ scaler if you route them via RabbitMQ; otherwise custom metric).

---

## 10. Initial provisioning checklist (for the platform/DevOps person reading this)

Use this as a literal checklist when bringing up a new environment.

- [ ] Pick a tier from §1 and a host (or K8s node pool) that meets §4 totals.
- [ ] Provision **SSD** disks: Neo4j 20 GB +, Postgres 20 GB +, Redpanda 10 GB + (sized per §3).
- [ ] Open egress for: LLM providers, GitHub / ADO / Slack / Jira, external feeds (NVD, GHSA, EPSS, CISA KEV, MITRE).
- [ ] Open ingress for `brain-api` on **18080** behind your LB. Block `7474`, `9001`, `18081`, `7687` from public.
- [ ] Provision secrets in your secret manager (not `.env`):
  - `BRAIN_JWT_SECRET`, `NEO4J_PASSWORD`, `PGB_PASSWORD`
  - `BRAIN_INGEST_SHARED_SECRET_CURRENT` (+ `_NEXT` for rotation)
  - `BRAIN_AUDIT_HMAC_KEY`
  - `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`
  - LLM provider keys (only mounted into `litellm-proxy`)
- [ ] Configure backups:
  - Neo4j: nightly `neo4j-admin dump` → off-host store (S3 / GCS).
  - Postgres: `pg_dump` nightly + WAL archiving for PITR.
  - MinIO / S3: lifecycle rules for raw artifact retention.
  - Redpanda: recoverable from upstream; back-ups optional.
- [ ] Set resource limits in your orchestrator (Docker `deploy.resources.limits` or K8s `requests`/`limits`) per §3 / §8.
- [ ] Singleton enforcement: `brain-linker-beat` and `brain-learning-beat` must be **replicas: 1** with `strategy: Recreate`.
- [ ] Wire monitoring per §9. Alerts go to the on-call rotation.
- [ ] Run `backend/brain/tools/init_stack.sh` after first boot to apply Neo4j schema, Postgres migrations, Redpanda topics, MinIO buckets.
- [ ] Run `backend/brain/tools/smoke.sh` — expect `failed: 0`.
- [ ] Follow `PRODUCTION_READINESS.md` §3 (release checklist) for the rest.

---

## 11. FAQ

**Q: Can I run the whole Brain on a single 8 GB host?**
Not safely. Neo4j alone wants 3 GB and will be the first to OOM. 16 GB is the floor; 24 GB is comfortable for S-tier.

**Q: Do I need GPUs?**
Only if you self-host the embedding model in `brain-embedder` instead of calling Voyage / OpenAI via LiteLLM. The default config uses an external embedding API → no GPU needed.

**Q: Can I share `redpanda` with other workloads?**
You can, but please don't. Brain's retention policy assumes the cluster is dedicated. If you share, increase RAM and disk proportionally, and pin partition counts in `infra/redpanda/topics.yaml`.

**Q: Can I use AWS MSK / Confluent Cloud instead of self-hosted Redpanda?**
Yes — point `REDPANDA_BOOTSTRAP` at the managed cluster. Recommended for L+. Drop the `redpanda` container from compose.

**Q: Why is `neo4j-brain` single-node?**
ADR-003: Community Edition is free and sufficient for V1. V2 will move to clustered Neo4j (Enterprise or AuraDB) when HA is needed.

**Q: Why is `brain-mcp` not always running?**
It's a stdio process invoked on-demand by the MCP host (Cursor / Claude). No persistent listener needed.

**Q: Can I run multiple Brain stacks?**
You shouldn't. Multi-tenancy is done **inside** the stack via `org_id` (invariant #4). Running two stacks duplicates infra without isolating anything new.

---

## References

- `backend/brain/docker-compose.brain.yml` — current per-container limits (source of truth).
- `backend/brain/PRODUCTION_READINESS.md` §4 — per-org tier table (this doc expands on it).
- `backend/brain/RUNBOOK.md` — runtime operations.
- `backend/brain/DEPLOYMENT.md` — local + staging deployment walkthrough.
- `backend/brain/ARCHITECTURE.md` — 9-layer model and latency budgets.
- `backend/brain/docs/adr/004-redpanda-single-broker.md` — bus sizing and retention.
- `backend/brain/docs/adr/003-neo4j-community.md` — single-instance Neo4j rationale.
- `backend/brain/docs/bus-choice-redpanda-vs-rabbitmq.md` — why we run both messaging systems.
