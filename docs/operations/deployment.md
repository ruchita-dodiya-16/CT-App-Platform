---
title: Deployment Guide
tags: [deployment, docker, ghcr, production, vm, cloud-sql, ssl, rolling-deploy]
---

# Deployment Guide

CognitivTrust is deployed as Docker containers managed by Docker Compose, with zero-downtime rolling updates via GitHub Actions CI/CD. All images are stored in GitHub Container Registry (GHCR).

---

## Environment Overview

| Environment | Branch | URLs | Compose mode |
|-------------|--------|------|-------------|
| **PRODUCTION** | `main-v2` | `app.cognitivtrust.com` · `api.cognitivtrust.com` · `mcp.cognitivtrust.com` | prod (CloudSQL) |
| **DEMO** | `develop-v2` | `dev-app.cognitivtrust.com` · `dev-api.cognitivtrust.com` · `dev-mcp.cognitivtrust.com` | prod (CloudSQL) |
| **LOCAL-DEV** | `local-develop-v2` | `<PUBLIC_IP>` (IP-based, set via `PUBLIC_IP` var) | dev (local postgres) |

---

## Registry Architecture

```
GitHub Push → CI/CD Pipeline
    │
    ├─ Test (backend, frontend, mcp-gateway)
    ├─ Build & tag images in parallel
    │     VITE_APP_BASE_PATH baked per env:
    │       PRODUCTION / DEMO  → /      (domain mode)
    │       LOCAL-DEV / others → /app/  (IP mode)
    ├─ Push to ghcr.io/cognitivtrust/*
    │
    └─ SSH into VM
        ├─ Write .env from GitHub environment secrets/variables
        ├─ Pull pre-built images (exact versioned tag)
        ├─ Rolling deploy (one service at a time)
        │   backend → celery-worker → celery-beat →
        │   mcp-gateway → frontend → website → proxy
        │   (each must pass Docker health check)
        ├─ Record in deploy-history.log
        └─ Smart prune (keep last 3 versions locally)
```

| Trigger | Branch | GHCR tags | Deploys To |
|---------|--------|-----------|-----------|
| Push + `PRODUCTION_VERSION` bumped | `main-v2` | `<versioned>`, `latest`, `main-v2` | PRODUCTION VM |
| Push + `DEMO_VERSION` bumped | `develop-v2` | `<versioned>`, `demo`, `develop-v2` | DEMO VM |
| Push + `LOCAL_DEV_VERSION` bumped | `local-develop-v2` | `<versioned>`, `local-dev` | LOCAL-DEV VM |
| Push (no version bump) | any deploy branch | `<versioned>`, mutable tag | Build + push only, **no deploy** |
| Commit msg `build:*` | Any | `<versioned>`, `<commit-slug>` | Preview only (no deploy) |
| Manual dispatch | Any | — | Always deploys the branch's environment |

### Images Built

| Image | Used By | Runtime role |
|-------|---------|--------------|
| `ghcr.io/cognitivtrust/backend` | backend, celery-worker, celery-beat | FastAPI API + Celery workers (shared image). |
| `ghcr.io/cognitivtrust/frontend` | frontend | Static Vite SPA behind a tiny nginx. |
| `ghcr.io/cognitivtrust/mcp-gateway` | mcp-gateway | Node MCP gateway. |
| `ghcr.io/cognitivtrust/website` | website | Next.js marketing site. |
| `ghcr.io/cognitivtrust/proxy` | proxy (nginx reverse proxy) | Single public entrypoint (ports 80/443), routes to everything else by path/host. |
| `ghcr.io/cognitivtrust/mkdocs` | mkdocs (dev compose only) | Authenticated internal docs (mkdocs-material + basic auth). |

---

## Image Build Arguments

Only **one** frontend configuration value is baked into the image at build time. Everything else is injected at container startup.

### Frontend (Vite) — `frontend/Dockerfile.prod`

| Variable | How set | Per-environment value | Purpose |
|----------|---------|----------------------|---------|
| `VITE_APP_BASE_PATH` | Computed in `prepare` job, passed as build arg | `/ ` (PRODUCTION/DEMO — domain mode) · `/app/` (LOCAL-DEV/preview — IP mode) | Vite `base` — URL prefix the SPA is served under. **Must match the proxy nginx config.** Wrong value → MIME-type errors loading CSS/JS. |
| `VITE_SENTRY_ENVIRONMENT` | Derived from branch in `prepare` job | `production` · `demo` · `local-dev` · `preview` | Sentry release environment tag |

All other `VITE_*` variables (`VITE_API_BASE_URL`, `VITE_SENTRY_DSN`, `VITE_POSTHOG_API_KEY`, etc.) are **runtime-only** — set them as container environment variables and the image picks them up on every start **without a rebuild**. See [Frontend Runtime Variables](../development/environment-variables.md#frontend-runtime-variables-vite) for the full list.

#### How runtime injection works

`frontend/docker-entrypoint.sh` runs once when the container starts. It writes a small JS file at `/usr/share/nginx/html/env.js`:

```js
window._env_ = {
  VITE_API_BASE_URL: "https://api.yourdomain.com",
  VITE_SENTRY_DSN: "...",
  ...
};
```

`index.html` loads this file before the app bundle, so `window._env_` is always populated by the time the React app initialises. The app reads `window._env_` first, falling back to Vite's build-time values only during `npm run dev` (where the Docker entrypoint never runs).

#### Domain mode: when you DO need a rebuild

The proxy routes `/app/*` → strips `/app` → `frontend:80` in IP mode. In **domain mode** (`DOMAIN_PLATFORM=app.yourdomain.com`), the proxy creates a dedicated virtual host and routes `/` directly to `frontend:80` with **no prefix stripping**. This means `VITE_APP_BASE_PATH` must be `/` instead of `/app/`.

To build a domain-mode image:

```bash
# One-off rebuild with base path = /
VITE_APP_BASE_PATH=/ docker compose build frontend

# Raw docker build
docker build \
  -f frontend/Dockerfile.prod \
  --build-arg VITE_APP_BASE_PATH=/ \
  -t ghcr.io/cognitivtrust/frontend:domain \
  frontend/
```

> All other `VITE_*` variables (`VITE_API_BASE_URL`, Sentry, PostHog) still require **no rebuild** regardless of deployment mode — pass them as runtime env vars.

### Website (Next.js) — `website/Dockerfile`

The website image still uses build-time args (Next.js exports static HTML):

| Build arg | Compose default | CI value |
|-----------|----------------|----------|
| `NEXT_PUBLIC_API_URL` | `/api` | `${{ secrets.API_BASE }}` |
| `NEXT_PUBLIC_PLATFORM_URL` | `/app` | `${{ secrets.FRONTEND_URL }}` |

---

## Building Images Locally

CI is the normal path, but you'll want local builds in two scenarios:

1. **You changed `VITE_APP_BASE_PATH`** (e.g. switching to domain mode) — this is the only frontend value that requires a rebuild.
2. **You want a fresh image without waiting for CI** (e.g. after fixing a `docker compose pull` 404).

### Standard dev build

```bash
# Builds everything (VITE_APP_BASE_PATH=/app/ is hardcoded in Dockerfile.prod)
docker compose -f docker-compose.yml -f docker-compose.dev.yml build

# Build just the frontend
docker compose -f docker-compose.yml -f docker-compose.dev.yml build frontend
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --no-deps frontend
```

### Prod-shaped locally (Cloud SQL-ready topology, no Postgres container)

```bash
export COMPOSE_PROFILES=prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml build
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

### Domain-mode frontend build

When switching from IP-based to domain-based deployment, rebuild the frontend with base path `/`:

```bash
# Compose one-liner
VITE_APP_BASE_PATH=/ docker compose build frontend

# Raw docker build
docker build \
  -f frontend/Dockerfile.prod \
  --build-arg VITE_APP_BASE_PATH=/ \
  -t ghcr.io/cognitivtrust/frontend:domain \
  frontend/
```

No other build args are needed — `VITE_API_BASE_URL` and all `VITE_SENTRY_*` / `VITE_POSTHOG_*` values are passed at runtime via environment variables.

> **Tip:** `docker compose pull` **never** applies build args — it downloads the image as CI pushed it. If you need a different `VITE_APP_BASE_PATH`, rebuild locally or push a `build:` commit to trigger CI.

---

## Production Setup (GCP VM)

The reference target is a **GCP Compute Engine VM** with **Cloud SQL PostgreSQL** accessed via `cloudsql-proxy`. The CI `deploy` (PRODUCTION) and `deploy-demo` (DEMO) jobs SSH into this VM, pull the images built in the same run from GHCR, and perform a rolling update. The `deploy-local-dev` job deploys to a separate VM using a local Postgres container instead of Cloud SQL.

### 1. Provision the VM

- Ubuntu 22.04+ or Debian 12+
- Minimum 4 vCPU, 8 GB RAM
- Docker Engine 27.x+
- GCP firewall: allow **80/tcp** and **443/tcp** from anywhere (all traffic routes through the proxy). Leave 22 scoped to your admin IPs or use IAP.
- Attach a service account with `roles/cloudsql.client` so `cloudsql-proxy` can auth.

```bash
sudo ./deploy/vm-bootstrap.sh
```

### 2. Clone and Configure

```bash
git clone <repo-url> ~/platform
cd ~/platform
cp .env.example .env
# Edit .env with production values
# Set: IMAGE_REGISTRY=ghcr.io/cognitivtrust
```

Minimum `.env` for a GCP + domain deploy. CI also writes this same set from GitHub secrets during each deploy — your on-disk copy is only used for manual runs.

```bash
# Compose
COMPOSE_PROFILES=prod
COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml

# Images — always pin a tag, never rely on :latest in prod
IMAGE_REGISTRY=ghcr.io/cognitivtrust
IMAGE_TAG=20260421-080112-abc1234

# Domain mode → real certs via Let's Encrypt
DOMAIN_WEBSITE=yourdomain.com
DOMAIN_PLATFORM=app.yourdomain.com
DOMAIN_API=api.yourdomain.com
DOMAIN_MCP=mcp.yourdomain.com
SSL_EMAIL=admin@yourdomain.com

# Public URLs — used for CORS, OAuth redirects, SPA env baking
API_BASE=https://api.yourdomain.com
FRONTEND_URL=https://app.yourdomain.com
VITE_API_BASE_URL=https://api.yourdomain.com

# Cloud SQL via cloudsql-proxy sidecar (profile=prod)
INSTANCE_CONNECTION_NAME=project:region:instance
DB_HOST=cloudsql-proxy
DB_PORT=5432
DB_NAME=cognitivtrust
DB_USER=ct_user
DB_PASSWORD=<strong>

# Stable secrets — never rotate without a migration plan
# JWT_SECRET / SESSION_SECRET: python -c "import secrets; print(secrets.token_hex(32))"
JWT_SECRET=<64-hex>
SESSION_SECRET=<64-hex>
# ENCRYPTION_KEY: must be Fernet URL-safe base64, NOT hex
# python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
ENCRYPTION_KEY=<fernet-base64>

# Observability
OBSERVABILITY_BACKEND=logfire
LOGFIRE_TOKEN=<token>
SENTRY_DSN=<backend DSN>
SENTRY_ENVIRONMENT=production

LOG_FORMAT=json
LOG_LEVEL=INFO
```

> **Runtime injection:** `VITE_API_BASE_URL`, `VITE_SENTRY_DSN`, and all other `VITE_*` values in the `.env` above are injected at **container startup** by `frontend/docker-entrypoint.sh` — no rebuild needed. Simply set them in `.env` and restart the frontend container. The only value that requires a rebuild is `VITE_APP_BASE_PATH` (if switching between IP mode `/app/` and domain mode `/`). See [Image Build Arguments](#image-build-arguments) above.

### 3. Start Services

```bash
export COMPOSE_PROFILES=prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend alembic upgrade head
```

The `prod` profile enables the `cloudsql-proxy` sidecar (for GCP Cloud SQL). Omit it when using local PostgreSQL.

### 4. SSL

SSL is handled by the **proxy container** (nginx + certbot). No host-level nginx needed.

- **Domain mode**: Set `DOMAIN_*` env vars → proxy auto-obtains Let's Encrypt certs
- **IP mode**: Leave `DOMAIN_*` empty → proxy generates a self-signed cert

See [SSL Setup](ssl-setup.md) for full configuration.

### 5. Granting CI access (first-time only)

The CI deploy jobs SSH as `${{ secrets.GCP_USER }}@${{ secrets.GCP_HOST }}`. Each GitHub environment (`PRODUCTION`, `DEMO`, `LOCAL-DEV`) has its own `GCP_HOST`, `GCP_USER`, and `GCP_SSH_KEY` secrets pointing at the respective VM. On each VM:

```bash
# Add the CI public key to the deploy user's authorized_keys
mkdir -p ~/.ssh && chmod 700 ~/.ssh
cat <<'KEY' >> ~/.ssh/authorized_keys
<paste CI public key>
KEY
chmod 600 ~/.ssh/authorized_keys

# GHCR read access for the pulls the deploy job runs remotely
echo "$GH_TOKEN" | docker login ghcr.io -u "$GH_USER" --password-stdin
```

Required deployment secrets (set per environment — **not** in `.env` files): `GCP_HOST`, `GCP_USER`, `GCP_SSH_KEY`. See [CI/CD Setup — Required GitHub Secrets](cicd.md#required-github-secrets) for the full list.

---

## Persistent Volumes

| Path | Service | Data |
|------|---------|------|
| `volumes/proxy/certs/` | proxy | Self-signed certificates |
| `volumes/proxy/letsencrypt/` | proxy | Let's Encrypt certs + renewal |
| `volumes/proxy/logs/` | proxy | Nginx access/error logs |
| `volumes/redis/` | redis | Redis AOF persistence |
| `volumes/rabbitmq/` | rabbitmq | RabbitMQ queues, exchanges |
| `volumes/backend/` | backend / celery-worker | Backend working data |
| `volumes/celerybeat/` | celery-beat | Beat schedule |

**CRITICAL**: Never use `docker compose down -v` in production — this destroys all volumes.

---

## Rollback

### Instant Rollback (previous version cached locally, ~10 seconds)

```bash
cd ~/platform
export COMPOSE_PROFILES=prod
export IMAGE_TAG="$(tail -n 2 deploy-history.log | head -1 | awk -F'|' '{print $3}' | tr -d ' ')"
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --wait \
  backend celery-worker celery-beat mcp-gateway frontend website proxy
```

### Historical Rollback (any previous version from GHCR, ~60 seconds)

```bash
echo "$GH_TOKEN" | docker login ghcr.io -u "$GH_USER" --password-stdin
export COMPOSE_PROFILES=prod
export IMAGE_REGISTRY=ghcr.io/cognitivtrust
export IMAGE_TAG="20260315-091501-b2c3d4e"
docker compose -f docker-compose.yml -f docker-compose.prod.yml pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --wait \
  backend celery-worker celery-beat mcp-gateway frontend website proxy
```

### Deploy History

```bash
tail -10 ~/platform/deploy-history.log
# Format: timestamp | v<version> | image_tag | git_sha | status | branch | registry
```

---

## Preview Builds

To build and push images without deploying, prefix the commit message with `build:`:

```bash
git commit -m "build: test new auth flow"
git push
```

Images appear at:
- `ghcr.io/cognitivtrust/backend:test-new-auth-flow`
- `ghcr.io/cognitivtrust/frontend:test-new-auth-flow`
- etc.

Pull and run locally:

```bash
echo $GITHUB_PAT | docker login ghcr.io -u USERNAME --password-stdin
export IMAGE_REGISTRY=ghcr.io/cognitivtrust
export IMAGE_TAG=test-new-auth-flow
docker compose -f docker-compose.yml -f docker-compose.dev.yml pull
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

---

## Docker Storage Management

### Why Docker 27.x

- BuildKit default (no overlay2 layer leaks)
- `docker builder prune --keep-storage` for cache management
- `docker compose up --wait` for health-gated deploys

### Ongoing Cleanup (runs automatically in CI/CD)

```bash
docker builder prune -f --keep-storage 5g
docker image prune -f
docker container prune -f --filter "until=24h"
```

### GHCR Cleanup

The CI/CD `cleanup-ghcr` job runs on every `main-v2` push:
- Keeps 50 most recent versions per package
- Deletes untagged/orphaned versions
- Covers all 5 packages

---

## Production Hardening

The following reliability improvements are in place (see `alembic/versions/010_production_hardening.py`):

| Area | Change |
|------|--------|
| Race conditions | Redis distributed lock on PR analysis tasks |
| Webhook dedup | `payload_hash` partial unique index — 1-hour window |
| Webhook signature | GitHub HMAC-SHA256 strictly enforced |
| Celery retries | `max_retries` + `default_retry_delay` on critical tasks |
| DB locking | `SELECT ... FOR UPDATE` on critical write paths |
| Trace buffer | `LRANGE` + `LTRIM` — traces never lost on commit failure |
| Rate limit middleware | Async-safe Redis calls in FastAPI event loop |
| Governance auto-create | Every new org gets a `GovernanceConfig` on connect |
| Redis pool shutdown | Clean drain via `close_async_pool()` on FastAPI shutdown |

---

## Rollback Procedures

### Instant Rollback (Previous Version Cached Locally)

**Time**: ~10 seconds. Requires the previous image to still be cached on the VM.

```bash
cd ~/platform
export COMPOSE_PROFILES=prod

# Read the second-to-last tag from deploy history
export IMAGE_TAG="$(tail -n 2 deploy-history.log | head -1 | awk -F'|' '{print $3}' | tr -d ' ')"

docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --wait \
  backend celery-worker celery-beat mcp-gateway frontend website proxy
```

### Historical Rollback (Any Version from GHCR)

**Time**: ~60 seconds (image pull required).

```bash
# Authenticate with GHCR
echo "$GH_TOKEN" | docker login ghcr.io -u "$GH_USER" --password-stdin

export COMPOSE_PROFILES=prod
export IMAGE_REGISTRY=ghcr.io/cognitivtrust

# Set the exact versioned tag to restore
export IMAGE_TAG="20260315-091501-b2c3d4e"

docker compose -f docker-compose.yml -f docker-compose.prod.yml pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --wait \
  backend celery-worker celery-beat mcp-gateway frontend website proxy
```

### Rolling Back a Single Service

```bash
export IMAGE_TAG="20260315-091501-b2c3d4e"
export IMAGE_REGISTRY=ghcr.io/cognitivtrust
export COMPOSE_PROFILES=prod

# Pull and restart only the backend
docker compose -f docker-compose.yml -f docker-compose.prod.yml pull backend
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --no-deps --wait backend
```

### Viewing Deploy History

```bash
tail -20 ~/platform/deploy-history.log
```

Format: `timestamp | v<version> | image_tag | git_sha | status | branch | registry`

### Browsing Available Images in GHCR

```bash
gh api /orgs/cognitivtrust/packages/container/backend/versions \
  --jq '.[].metadata.container.tags[]' | head -20
```

Or browse at `https://github.com/orgs/cognitivtrust/packages`.

---

## Context Brain & PRS

The Brain overlay (`backend/brain/docker-compose.brain.yml`) deploys alongside the platform on the shared `appnet` network. PRS (Production Readiness Score) v2 is served by `brain-api` and consumed by the platform UI through `/api/v2/*` proxy routes.

### Compose invocation

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.dev.yml \
  -f backend/brain/docker-compose.brain.yml \
  --env-file .env.brain \
  up -d
```

After containers are healthy:

```bash
bash backend/brain/tools/init_stack.sh
```

!!! warning "Migrations"
    Treat any migration **FAILED** warning from `init_stack.sh` as blocking. See [Bug: init_stack migration errors](../bugs/init-stack-migration-errors.md).

### Minimum platform `.env` for Brain + PRS

```bash
BRAIN_ENABLED=true
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080   # or https in prod
BRAIN_INGEST_SHARED_SECRET_CURRENT=<shared-with-brain-api>
BRAIN_INGEST_JWT_HS256_SECRET=<same-as-brain-api-current>
BRAIN_API_URL=http://brain-api:8080
BRAIN_JWT_SECRET=<32+ byte secret shared with brain-api>
BRAIN_API_USER_JWT_SECRET=<same as BRAIN_JWT_SECRET unless rotating separately>

PRS_V2_ENABLED=true
PRS_PLATFORM_ENABLED=true
PRS_PLATFORM_UI_ENABLED=true
PRS_PLATFORM_TASKS_ENABLED=true
PRS_PLATFORM_PR_COMMENT_ENABLED=true
PRS_PLATFORM_MCP_ENABLED=true
PRS_PLATFORM_CI_ENABLED=true
PRS_PLATFORM_BASELINE_SYNC_ENABLED=true
VITE_PRS_V2_ENABLED=true
VITE_PRS_PROJECT_TAB_ENABLED=true
# Leave empty for same-origin /api proxy:
VITE_API_BASE_URL=
```

Leave PRS flags unset if you want the default-enabled behavior. Set a PRS flag explicitly to `false` only when you need to disable that capability.

Rollout flag matrix and demo-vs-prod defaults: [PRS v2 Rollout & Migration](../features/governance/prs-v2-rollout.md).

Detailed Brain-only steps live in `backend/brain/DEPLOYMENT.md` (repository path).

### PRS validation after deploy

```bash
curl -s http://localhost:18080/ready | jq .
curl -s -H "Authorization: Bearer $PLATFORM_JWT" \
  "https://<your-api>/v2/projects/<project_id>/readiness?window=14d" | jq .schema_version
```

Expect `readiness.v2` and healthy `apoc` / `readiness_data` checks.

---

## See Also

- [CI/CD Setup](cicd.md)
- [Scaling](scaling.md)
- [SSL Setup](ssl-setup.md)
- [Troubleshooting](troubleshooting.md)
- [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md)
- [Bug fixes index](../bugs/README.md)
