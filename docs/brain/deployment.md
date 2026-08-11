---
tags: [brain, deployment, operations]
---

# Context Brain — Deployment Guide

## Prerequisites

| Requirement | Check |
|---|---|
| Platform core stack running | `docker compose ps` shows `backend`, `frontend`, `proxy` healthy |
| `appnet` Docker network exists | `docker network ls \| grep appnet` |
| Docker Engine ≥ 20.10, Compose V2 | `docker compose version` |
| ≥ 8 GB RAM allocated to Docker | Docker Desktop → Resources |
| ≥ 6 GB free disk | `docker system df` |
| `curl` and `jq` on the host | `curl --version && jq --version` |

If `appnet` doesn't exist yet, start the platform first:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

---

## File layout

```
/                               ← project root (run all commands from here)
├── docker-compose.yml          platform core services
├── docker-compose.dev.yml      dev overrides (local postgres, mkdocs)
├── docker-compose.brain.yml    Brain overlay  ← canonical compose file
├── .env                        platform env vars (copy from .env.example)
├── .env.brain                  Brain env vars  (copy from backend/brain/.env.brain.example)
└── backend/brain/              Brain source code
    └── tools/                  init_stack.sh · smoke.sh · print_dev_jwt.sh
```

!!! note "Source vs compose"
    Brain source code lives in `backend/brain/`.
    The compose overlay (`docker-compose.brain.yml`) lives at the project root
    alongside the platform files — no symlinks, no path hacks.

---

## Step 1 — Environment files

### 1a. Brain env file

```bash
cp backend/brain/.env.brain.example .env.brain
```

Minimum values to change for production (defaults work for local dev):

```bash
# .env.brain
BRAIN_JWT_SECRET=<random 32+ byte string>
NEO4J_PASSWORD=<strong password>
PGB_PASSWORD=<strong password>
MINIO_SECRET_KEY=<strong password>
BRAIN_AUDIT_HMAC_KEY=<random string>
```

### 1b. Platform env file (add Brain flags)

Append to your `.env`:

```bash
cat >> .env << 'EOF'

# ── Brain bridge ──────────────────────────────────────────────────────────
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080
BRAIN_INGEST_SHARED_SECRET_CURRENT=<same value as in .env.brain>

# ── Frontend Brain UI ─────────────────────────────────────────────────────
VITE_BRAIN_ENABLED=true
VITE_BRAIN_CHANGE_VIEW=true
VITE_BRAIN_API_URL=/brain-api
EOF
```

---

## Step 2 — First deploy

```bash
make brain-up-init
```

This single command:

1. Pre-creates volume directories with correct permissions (`brain-dirs`)
2. Starts all Brain services (`docker compose up -d` with `COMPOSE_PROFILES=brain`)
3. Waits for health checks, then applies Neo4j schema/indexes, Postgres migrations, Redpanda topics, and MinIO buckets (`init_stack.sh`)

Expected output:

```
brain volume dirs ready
[+] Running 14/14
 ✓ Container neo4j-brain       Started
 ✓ Container postgres-brain    Started
 ✓ Container redpanda          Started
 ...
▶ wait for healthy backends
  ✓ neo4j-brain healthy
  ✓ postgres-brain healthy
  ✓ redpanda healthy
▶ apply Neo4j init.cypher + materialized_views.cypher
  ✓ init.cypher applied
▶ apply Postgres migrations
  ✓ 0001_init.sql
▶ create Redpanda topics
  ✓ redpanda topics — created: 42, already-existed: 0
▶ ensure MinIO buckets
  ✓ [brain-raw] [brain-artifacts] [brain-cache] ...
```

---

## Step 3 — Restart platform backend

For the platform to start sending events to Brain:

```bash
docker compose up -d backend celery-worker celery-beat
```

---

## Step 4 — Rebuild proxy (once)

The nginx proxy needs the `/brain-api/` route baked in (done in `deploy/proxy/docker-entrypoint.sh`). If you haven't rebuilt the proxy since adding Brain:

```bash
docker compose build proxy && docker compose up -d proxy
```

---

## Step 5 — Restart frontend

The brain sidebar tab is controlled by `VITE_BRAIN_ENABLED` (runtime-injected — no rebuild needed):

```bash
docker compose restart frontend
```

---

## Step 6 — Smoke test

```bash
make brain-smoke
```

Expected: `passed: 18  failed: 0  skipped: 0`

---

## Subsequent starts

After the first deploy, just:

```bash
make brain-up
```

---

## Optional stacks

### LLM-backed narrative extraction

```bash
COMPOSE_PROFILES=brain,llm make brain-up
```

Requires `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in `.env.brain`.

### Langfuse tracing UI

```bash
# 1. Create the database inside postgres-brain
docker exec -it postgres-brain psql -U brain -c "CREATE DATABASE langfuse;"

# 2. Start with observability profile
COMPOSE_PROFILES=brain,observability make brain-up
```

### MCP server (Cursor / Claude Code)

```bash
make brain-mcp     # runs brain-mcp once via stdio
```

Or add to `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "cognitivtrust-brain": {
      "command": "docker",
      "args": [
        "compose",
        "-f", "<REPO_ROOT>/docker-compose.yml",
        "-f", "<REPO_ROOT>/docker-compose.brain.yml",
        "--profile", "mcp",
        "--env-file", "<REPO_ROOT>/.env.brain",
        "run", "--rm", "-T", "brain-mcp"
      ],
      "env": {
        "BRAIN_API_INTERNAL_URL": "http://brain-api:8080",
        "BRAIN_JWT": "<output of: make brain-jwt>"
      }
    }
  }
}
```

---

## Port access

No brain service exposes a host port by default — everything is internal to `appnet` and accessed via the nginx proxy.

| Service | Internal address | How to reach from browser |
|---|---|---|
| brain-api | `brain-api:8080` | `https://your-host/brain-api/` |
| brain-assembler | `brain-assembler:8081` | internal only |
| neo4j | `neo4j-brain:7687` | SSH tunnel (see below) |
| postgres-brain | `postgres-brain:5432` | SSH tunnel (see below) |

**Dev SSH tunnel** (to access Neo4j Browser directly from a local browser):

```bash
# Forward the proxy (port 80) and Neo4j bolt+browser to your laptop
ssh -L 8080:localhost:80 \
    -L 7474:localhost:7474 \
    -L 7687:localhost:7687 \
    user@your-server
# Then:
#   Neo4j Browser:  http://localhost:7474
#                   (only works if you also publish 7474 from neo4j-brain for dev)
#   brain-api:      http://localhost:8080/brain-api/health
#                   (through the platform nginx proxy)
```

For brain-api on the same host (no tunnel), the proxy is already reachable:

```bash
curl -sk https://your-server/brain-api/health | jq .
```

---

## CI/CD

```yaml
# Example GitHub Actions step
- name: Deploy Brain
  run: |
    cp backend/brain/.env.brain.example .env.brain
    # Override secrets via env
    echo "BRAIN_JWT_SECRET=${{ secrets.BRAIN_JWT_SECRET }}" >> .env.brain
    echo "BRAIN_INGEST_SHARED_SECRET_CURRENT=${{ secrets.BRAIN_SHARED_SECRET }}" >> .env.brain
    make brain-up-init
    make brain-smoke
```

CI can inject env vars via the environment instead of `.env.brain` —
the Makefile only appends `--env-file .env.brain` when the file exists.

---

## Tearing down

```bash
# Stop Brain only (keep platform running)
make brain-down

# Full reset — delete all Brain data
make brain-down
rm -rf volumes/brain/
make brain-up-init
```
