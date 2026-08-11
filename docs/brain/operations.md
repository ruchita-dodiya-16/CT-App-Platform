---
tags: [brain, operations, troubleshooting]
---

# Context Brain — Operations & Troubleshooting

All Brain services are internal to the `appnet` Docker network. **No host ports are exposed.** All commands below use `docker exec` for direct container access or the nginx proxy path (`http://localhost/brain-api/`) for HTTP calls.

---

## Service management

```bash
make brain-ps               # status of all brain containers
make brain-logs             # tail all brain service logs
make brain-tail SVC=brain-api  # tail one service
make brain-restart          # restart all brain services (no rebuild)
make brain-up               # bring up (idempotent, re-creates stopped containers)
make brain-down             # stop all brain containers (volumes preserved)
```

---

## Health checks

### brain-api (via nginx proxy)

```bash
# Liveness
curl -s http://localhost/brain-api/health | jq .
# Expected: {"status": "ok", "version": "..."}

# Readiness (Neo4j + Redis + Redpanda checked)
curl -s http://localhost/brain-api/ready | jq .
# Expected: {"status": "ok", "checks": {"neo4j": "ok", "redis": "ok", "redpanda": "ok"}}
```

### brain-assembler (internal only — use docker exec)

```bash
# brain-assembler has no proxy route; reach it directly inside its container
docker exec brain-assembler curl -sf http://localhost:8081/health | jq .
# Expected: {"status": "ok"}
```

### brain-embedder (internal only — use docker exec)

```bash
docker exec brain-embedder curl -sf http://localhost:9100/health | jq .
```

### Storage backends (docker exec)

```bash
# Neo4j bolt connectivity
docker exec neo4j-brain cypher-shell -u neo4j -p "${NEO4J_PASSWORD:-brain-neo4j-please-change}" \
  "RETURN 1 AS ok;"

# Postgres-brain
docker exec postgres-brain pg_isready -U brain -d brain

# Redpanda broker health
docker exec redpanda rpk cluster health --exit-when-healthy

# MinIO
docker exec minio curl -sf http://localhost:9000/minio/health/live
```

### Full end-to-end smoke test

```bash
make brain-smoke
# Expected: passed: 18  failed: 0  skipped: 0
```

The smoke test uses the nginx proxy for brain-api and `docker exec` for assembler health. It mints a JWT via `docker exec`, runs all API checks, seeds demo data, and verifies Neo4j + Redpanda backends.

---

## Troubleshooting

### `redpanda` fails with `Permission denied`

Docker auto-created the volume directory as root. Fix:

```bash
make brain-dirs     # re-creates dirs with correct permissions
make brain-up       # restart (brain-dirs runs automatically before up)
```

### `brain-api` fails with `ModuleNotFoundError`

A Python dependency is missing from the image. Rebuild:

```bash
make brain-build-restart
```

### `network appnet not found`

The platform core stack hasn't created the network yet:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
# or manually:
docker network create appnet
```

### `brain-api` returns 503 on `/ready`

One or more upstreams are unhealthy. Check which:

```bash
curl -s http://localhost/brain-api/ready | jq .checks
```

Common causes:

- **neo4j: fail** → `docker logs neo4j-brain --tail 50` — check memory (needs 3 GB), APOC plugin load
- **redis: fail** → is the platform `redis` container running?
- **redpanda: fail** → `docker logs redpanda --tail 50` — check disk space, PID lock permissions

### Changes list is empty after seeding

The stream extractor may not be consuming events:

```bash
docker logs brain-extractor-stream --tail 30
docker exec redpanda rpk topic consume raw.git --num 1
```

If messages are in the topic but not consumed, check consumer group lag:

```bash
docker exec redpanda rpk group describe brain-extractor.github_extractor
```

Then restart extractors and re-seed:

```bash
docker compose restart brain-extractor-stream brain-extractor-realtime
make brain-seed
```

### brain-api returns 404 for `/brain-api/` routes

The nginx proxy rule is not in place. Rebuild and restart the proxy:

```bash
docker compose build proxy && docker compose up -d --force-recreate proxy
```

### Assembler returns 504

Context assembly timed out. Increase the timeout:

```bash
# In .env.brain
BRAIN_ASSEMBLER_PR_TIMEOUT_MS=10000
```

Then restart:

```bash
docker compose restart brain-assembler
```

504 is also returned when a strategy is partially degraded (e.g. embedder unavailable). The `degraded` field in the response indicates which expansion steps failed.

### JWT errors

```bash
# Mint a fresh JWT
JWT=$(make brain-jwt)

# Verify it works
curl -s -H "Authorization: Bearer $JWT" http://localhost/brain-api/v1/changes | jq .status
```

JWT claims are HS256 with `BRAIN_JWT_SECRET`. The secret must match between brain-api (`.env.brain`) and the platform backend (`BRAIN_INGEST_SHARED_SECRET_CURRENT` in `.env`).

### Vector search not returning semantic results

Without a Voyage API key, Brain runs in stub mode — vectors are deterministic SHA256-based hashes (functional, not semantic). For real embeddings:

```bash
# In .env.brain
VOYAGE_API_KEY=your-key-here
# Then enable llm profile:
COMPOSE_PROFILES=brain,llm make brain-up
```

### `raw.governance`, `brain.prewarm`, or `atoms.provenance` topics missing

These topics are used in code but absent from `infra/redpanda/topics.yaml`. Create them manually:

```bash
docker exec redpanda rpk topic create raw.governance --partitions 3 --replicas 1
docker exec redpanda rpk topic create brain.prewarm --partitions 1 --replicas 1
docker exec redpanda rpk topic create atoms.provenance --partitions 3 --replicas 1
```

Or add them to `backend/brain/infra/redpanda/topics.yaml` and re-run `make brain-init`.

### Similarity edges (`SIMILAR_TO`) not appearing in graph

The `similarity_linker` is implemented but not scheduled. Run it manually:

```bash
docker exec brain-linker-worker celery -A brain_linkers call brain_linkers.similarity_linker.run
```

Or add a beat schedule entry in `backend/brain/linkers/celery_app.py`.

### `policy_match_linker` fails silently

This linker uses Neo4j APOC procedures for inverse-path matching. If APOC is not loaded in the `neo4j-brain` container:

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p "${NEO4J_PASSWORD:-brain-neo4j-please-change}" \
  "CALL apoc.version() YIELD version RETURN version;"
```

If that returns an error, APOC is not available. The `neo4j-brain` image should include APOC via `NEO4JLABS_PLUGINS=["apoc"]` in the compose file. Check the Neo4j logs on startup for plugin load errors.

---

## Storage inspection

### Neo4j

```bash
make brain-shell-neo4j
```

```cypher
-- Count atoms by type
MATCH (n) RETURN labels(n)[0] AS type, count(*) ORDER BY count(*) DESC;

-- Find a specific change
MATCH (c:ChangeAtom {change_id: "chg_8a2f"}) RETURN c;

-- Show all edges for a change
MATCH (c:ChangeAtom {change_id: "chg_8a2f"})-[r]-(n)
RETURN type(r), labels(n), n.id LIMIT 50;

-- Check readiness score
MATCH (c:ChangeAtom {change_id: "chg_8a2f"})
RETURN c.readiness_score, c.readiness_band;

-- Count edges by type
MATCH ()-[r]-() RETURN type(r) AS edge, count(*) ORDER BY count(*) DESC LIMIT 20;
```

### Postgres-brain

```bash
make brain-shell-pg
```

```sql
SELECT count(*) FROM embeddings;
SELECT count(*) FROM audit_log;
SELECT count(*) FROM review_queue WHERE status = 'pending';
SELECT count(*) FROM brain_raw_events;            -- HTTP ingest staging
SELECT * FROM review_queue WHERE status = 'pending' LIMIT 10;
```

### Redpanda

```bash
docker exec redpanda rpk topic list
docker exec redpanda rpk group list
docker exec redpanda rpk topic consume raw.git --num 3
docker exec redpanda rpk group describe brain-extractor.github_extractor
# Check consumer lag across all groups
docker exec redpanda rpk group list | while read g; do
  echo "=== $g ==="; docker exec redpanda rpk group describe "$g"; done
```

### MinIO

```bash
# List Brain buckets
docker exec minio mc ls local/
# Check a specific bucket
docker exec minio mc ls local/brain-raw/ | head -20
```

---

## Backup and restore

Brain uses bind mounts under `./volumes/brain/` — back up the whole directory:

```bash
# Backup
tar -czf brain-backup-$(date +%Y%m%d).tar.gz volumes/brain/

# Restore
tar -xzf brain-backup-20260101.tar.gz
make brain-up
```

---

## Full reset

```bash
make brain-down
rm -rf volumes/brain/
make brain-up-init
make brain-smoke
```

---

## Resource limits

Default limits (configurable in `docker-compose.brain.yml`):

| Container | Memory | CPU | Notes |
|---|---|---|---|
| `neo4j-brain` | 3 GB | 2.0 | Needs heap for vector index + APOC |
| `brain-api` | 1 GB | 1.0 | |
| `brain-assembler` | 1.5 GB | 1.5 | Parallel pipeline fan-out |
| `brain-embedder` | 1.5 GB | 1.0 | Batched embedding requests |
| `brain-extractor-*` | 1 GB each | 1.0 each | 4 extractor containers |
| `brain-linker-*` | 1 GB each | 1.0 each | 3 linker containers |
| `brain-learning-*` | 512 MB each | 0.5 each | 2 learning containers |
| `redpanda` | 1.5 GB | 1.5 | `--memory=1G` flag in command |
| `postgres-brain` | 1 GB | 1.0 | |
| `minio` | 512 MB | 0.5 | |

**Total minimum:** ~15 GB RAM. **Recommended host:** 32 GB RAM, 8 CPUs.

---

## Logs and observability

Brain services emit structured JSON logs via `structlog`. To ship to an OTEL collector:

```bash
# In .env.brain
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
```

Then start with the otel compose file:

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f docker-compose.brain.yml \
  -f docker-compose.otel.yml \
  --env-file .env.brain \
  up -d
```

### Prometheus metrics

brain-api, brain-assembler, and brain-embedder expose `GET /metrics` (Prometheus format) on their container ports. Scrape via `docker exec` or a Prometheus container on `appnet`:

```bash
# Sample brain-api metrics
docker exec brain-api curl -sf http://localhost:8080/metrics | grep brain_
```

### Langfuse LLM tracing

```bash
# Create the Langfuse database first
docker exec -it postgres-brain psql -U brain -c "CREATE DATABASE langfuse;"

# Start with observability profile
COMPOSE_PROFILES=brain,observability make brain-up
```

Langfuse UI is internal only (no host port). Access via SSH tunnel or connect from a container on `appnet`.
