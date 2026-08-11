---
title: Quick Start — Local Development
tags: [quick-start, local-dev, docker, setup, environment, migrations, ssl, proxy, self-signed, ngrok, cors, oauth]
---

# Quick Start — Local Development

Get the CognitivTrust platform running locally. This guide covers all deployment modes from the simplest (services on host ports) to the full proxy stack with self-signed certificates.

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| Docker Engine | **27.x+** | Required for health checks and `--wait` |
| Docker Compose | v2 (plugin) | Included with Docker 27.x |
| Node.js | 20+ | MCP Gateway, frontend dev server |
| Python | 3.12+ | Backend API, Celery workers — see [Python setup](python-setup.md) |
| Git | Any | Source control |

---

## Step 1 — Clone the Repository

```bash
git clone <repo-url> platform
cd platform
```

---

## Step 2 — Configure Environment Variables

```bash
cp .env.example .env
```

Open `.env` and fill in the required values. The sections below explain what to set for each deployment mode. See [Environment Variables Reference](environment-variables.md) for a complete description of every variable.

### Required Secrets (all modes)

Generate these once and keep them stable — rotating them breaks sessions and encrypted credentials:

```bash
# JWT_SECRET and SESSION_SECRET — any 64-char hex string
python -c "import secrets; print(secrets.token_hex(32))"  # run twice

# ENCRYPTION_KEY — must be Fernet URL-safe base64 (NOT hex)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

```bash
JWT_SECRET=<hex output 1>
SESSION_SECRET=<hex output 2>
ENCRYPTION_KEY=<fernet output — 44 chars ending in '='>
```

> **Important:** `ENCRYPTION_KEY` must be URL-safe base64, not hex. Using a hex string causes
> `Fernet key must be 32 url-safe base64-encoded bytes` on startup and skips token encryption
> during migrations. Always use `Fernet.generate_key()` to generate it.

### OAuth — at least one provider needed for login

| Provider | Variables needed | Redirect URI to register |
|----------|-----------------|--------------------------|
| GitHub | `GH_CLIENT_ID`, `GH_CLIENT_SECRET` | `{API_BASE}/v1/auth/oauth/github/callback` |
| Google | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | `{API_BASE}/v1/auth/oauth/google/callback` |
| Azure DevOps | `AZURE_DEVOPS_CLIENT_ID`, `AZURE_DEVOPS_CLIENT_SECRET` | `{API_BASE}/v1/auth/oauth/azure_devops/callback` |

`{API_BASE}` depends on your deployment mode — see the next section.

### Deployment Mode URL Configuration

Choose the mode that matches how you want to run the stack. Set the URL group **before** adding OAuth apps — the OAuth redirect URIs you register must match exactly.

#### Mode 1 — Local Direct (recommended for most dev work)

Services are exposed directly on host ports. No proxy involved.

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml

API_BASE=http://localhost/api
FRONTEND_URL=http://localhost:8080
VITE_API_BASE_URL=http://localhost/api
MCP_GATEWAY_URL=https://localhost/mcp
```

Access points:

| Service | URL |
|---------|-----|
| Frontend | http://localhost:8080 |
| Backend API | http://localhost/api |
| Swagger UI | http://localhost/api/docs |
| MCP Gateway | https://localhost/mcp |
| RabbitMQ Mgmt | http://localhost:15672 |

#### Mode 2 — Local Proxy (nginx + self-signed cert at `https://localhost`)

All services sit behind the nginx proxy container. The proxy generates a self-signed TLS certificate automatically (stored in `volumes/proxy/certs/`).

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml

API_BASE=https://localhost/api
FRONTEND_URL=https://localhost/app
MCP_GATEWAY_URL=https://localhost/mcp
VITE_API_BASE_URL=https://localhost/api

# Leave DOMAIN_* empty → proxy uses self-signed cert
```

Access points (all HTTPS):

| Service | URL |
|---------|-----|
| Frontend | https://localhost/app |
| Backend API | https://localhost/api |
| MCP Gateway | https://localhost/mcp |

> **Note:** `VITE_API_BASE_URL` is baked into the frontend SPA at build time. If you switch modes, rebuild the frontend: `docker compose build frontend`.

---

## Step 3 — Start the Stack

### Option A: Pull pre-built images from GHCR (fastest)

Use this when you don't need to change any application code, or when testing a specific release.

```bash
# Set in .env
IMAGE_REGISTRY=ghcr.io/cognitivtrust
IMAGE_TAG=develop        # or: latest, main, or a versioned tag

# Authenticate with GHCR (one-time)
echo "$GITHUB_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin

# Pull and start
docker compose pull
docker compose up -d
```

### Option B: Build images locally from source

Use this when you've changed backend, frontend, or mcp-gateway code and need to test the built result.

```bash
# Build all images
docker compose build

# Or build a specific service only
docker compose build backend
docker compose build frontend
docker compose build mcp-gateway

# Start with locally built images
docker compose up -d
```

> **Tip:** The `--no-cache` flag forces a full rebuild without using Docker's layer cache:
> ```bash
> docker compose build --no-cache backend
> ```

### Option C: Build and start in one command

```bash
docker compose up --build -d
```

### Services started

| Service | Description | Exposed Port |
|---------|-------------|-------------|
| `proxy` | Nginx TLS entry (path-based routes) | 80, 443 |
| `postgres` | PostgreSQL 16 | 5432 (with `docker-compose.dev.yml`) |
| `redis` | Cache + Celery result backend | _(internal only)_ |
| `rabbitmq` | Celery message broker | _(internal only)_ |
| `backend` | FastAPI REST API | _(internal; use `https://localhost/api` or exec into container)_ |
| `celery-worker` | Async task execution | _(internal)_ |
| `celery-beat` | Periodic task scheduler | _(internal)_ |
| `mcp-gateway` | MCP protocol bridge | _(internal; use `https://localhost/mcp/…` via proxy)_ |
| `frontend` | React SPA via nginx | _(internal; use `https://localhost/app`)_ |
| `website` | Marketing site | _(internal)_ |

---

## Step 4 — Run Database Migrations

```bash
docker compose exec backend alembic upgrade head
```

Check current state:

```bash
docker compose exec backend alembic current
```

---

## Step 5 — Bootstrap a Superuser

```bash
docker compose exec backend python manage.py create-superuser \
  --email admin@example.com \
  --password "YourSecurePass123!" \
  --name "Admin" \
  --org-name "My Organization" \
  --org-slug "my-org"
```

Creates a `CTAdmin` user and owner organization. The command is idempotent.

---

## Step 6 — Verify All Services

```bash
docker compose ps    # all should be "healthy" or "running"
```

### Mode 1 — Local Direct health checks

```bash
curl http://localhost/api/health
# {"ok": true}

curl -k https://localhost/health/mcp
# {"ok": true}
```

### Mode 2 — Local Proxy (self-signed cert)

Self-signed certificates are not trusted by your OS by default. Use `curl -k` (skip verification) or trust the cert manually.

```bash
# Skip cert verification — safe for local dev
curl -k https://localhost/api/health
# {"ok": true}

curl -k https://localhost/health/mcp
# {"ok": true}
```

**To trust the cert in your browser:**

The proxy writes its self-signed CA to `volumes/proxy/certs/ca.crt`. Add it as a trusted CA:

- **macOS:** `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain volumes/proxy/certs/ca.crt`
- **Linux (Debian/Ubuntu):** `sudo cp volumes/proxy/certs/ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates`
- **Browser only (Chrome/Firefox):** Import `volumes/proxy/certs/ca.crt` in Settings → Privacy → Certificates → Import.

**Using the Swagger UI with self-signed certs:**

1. Visit `https://localhost/api/docs` and accept the browser's self-signed cert warning.
2. The interactive docs work normally once accepted.

**Using curl with self-signed certs without `-k`:**

```bash
curl --cacert volumes/proxy/certs/ca.crt https://localhost/api/health
```

---

## Running Services Locally (Without Docker)

Start only the infrastructure services in Docker:

```bash
docker compose up -d postgres redis rabbitmq
```

Then run application services natively:

**Backend:**
```bash
cd backend
pip install -r requirements.txt
uvicorn api.app:app --reload --host 0.0.0.0 --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev   # http://localhost:5173
```

**MCP Gateway:**
```bash
cd mcp-gateway
npm install
npm run dev   # https://localhost/mcp
```

**Celery Worker:**
```bash
cd backend
celery -A celery_app.celery worker --loglevel=info --autoscale=4,2
```

**Celery Beat:**
```bash
cd backend
celery -A celery_app.celery beat --loglevel=info
```

When running natively, set these env vars (or add to your shell profile):

```bash
export DATABASE_URL="postgresql+psycopg://ct_user:ct_pass@localhost:5432/cognitivtrust"
export REDIS_URL="redis://localhost:6379/0"
export RABBITMQ_URL="amqp://ct_user:ct_pass@localhost:5672/"
```

---

## Management CLI

```bash
docker compose exec backend python manage.py <command>
```

| Command | Purpose |
|---------|---------|
| `create-superuser` | Bootstrap a CTAdmin user + organization |
| `create-admin` | Create a password-auth user |
| `create-platform-admin` | Promote user to CTAdmin / CTSales / CTSupport |
| `list-users` | List all users |
| `reset-password` | Reset a user's password |
| `generate-password` | Generate a secure random password |

---

## Database Migrations

```bash
# Apply all pending
docker compose exec backend alembic upgrade head

# Create a new migration
docker compose exec backend alembic revision --autogenerate -m "add_thing"

# Check current version
docker compose exec backend alembic current

# Downgrade one step
docker compose exec backend alembic downgrade -1
```

---

## Persistent Data

| Storage | Location | Survives rebuild? |
|---------|----------|-------------------|
| PostgreSQL | Named Docker volume `pgdata` | Yes |
| Redis | Bind mount `./volumes/redis` | Yes |
| RabbitMQ | Bind mount `./volumes/rabbitmq` | Yes |
| Proxy certs | Bind mount `./volumes/proxy/certs` | Yes |

> **Warning:** `docker compose down -v` destroys named volumes, including PostgreSQL. Use only for a full reset.

---

## Switching Between Deployment Modes

When switching from Mode 1 to Mode 2 (or vice versa), update the URL vars in `.env` **and** rebuild the frontend, because `VITE_API_BASE_URL` is baked in at build time:

```bash
# Update .env URLs
# Then rebuild frontend
docker compose build frontend
docker compose up -d frontend
```

If you're also switching OAuth providers' redirect URIs, update them in the provider's developer console before restarting.

---

## Local Tunneling (ngrok)

If you need OAuth login or webhook delivery to reach your local machine, use ngrok. The backend supports two env vars for this:

- **`API_BASE`** — controls the OAuth callback URL. Set to your ngrok HTTPS URL.
- **`EXTRA_CORS_ORIGINS`** — comma-separated list of browser origins the backend should allow. Add `http://localhost:8080` (or `http://localhost:5173`) so the frontend can talk to a backend reached via ngrok.

```bash
# In .env
API_BASE=https://abc123.ngrok.io
VITE_API_BASE_URL=https://abc123.ngrok.io
FRONTEND_URL=http://localhost:8080       # keep pointing to localhost
EXTRA_CORS_ORIGINS=http://localhost:8080,http://localhost:5173
```

Register the OAuth callback URL in your provider:
```
https://abc123.ngrok.io/v1/auth/oauth/<provider>/callback
```

Then rebuild the frontend (because `VITE_API_BASE_URL` is baked at build time) and restart the backend:

```bash
docker compose build frontend
docker compose up -d backend frontend
```

> For the full step-by-step, ngrok free tier gotchas, and variable explanations, see [Environment Variables — Local Tunneling](environment-variables.md#local-tunneling-ngrok--oauth--cors-setup).

---

---

## Architecture Context

The platform has 4 deployment modes. You'll use **Mode 1** day-to-day:

| Mode | How it works | When to use |
|------|-------------|-------------|
| **Mode 1 — Local Direct** | Services exposed on host ports. HTTP only. | Daily development. Fastest iteration. |
| **Mode 2 — Local Proxy** | Full nginx proxy stack. Self-signed TLS at `https://localhost`. | Testing HTTPS-only features, OAuth with HTTPS redirect URIs. |
| **Mode 3 — VM IP** | VM with nginx proxy. Self-signed cert for IP address. | Staging, team demos, internal testing. |
| **Mode 4 — VM Domain** | VM with nginx proxy + Let's Encrypt certificate. | Production. Customer-facing. |

The URL vars in `.env` (`API_BASE`, `FRONTEND_URL`, `MCP_GATEWAY_URL`) must match the URL your browser and IDE actually reach. Getting this wrong causes OAuth `redirect_uri_mismatch` errors.

### Key Architectural Concepts

- **Multi-tenancy**: Every query and API request is org-scoped. JWTs resolve to `org_id`.
- **Plugin auto-discovery**: The `PluginRegistry` walks `plugins/` at startup — no imports or router changes needed to add a plugin.
- **Two-tier governance**: Every IDE hook event is first checked by admin regex blocklist (fast, always on), then optionally by the AI agent. The AI path is skipped for `BLOCKLIST_ONLY` events.
- **Async throughout**: FastAPI + asyncio. Blocking calls must be wrapped in `run_in_threadpool`. Celery handles long-running background work.
- **Celery + RabbitMQ + Redis**: RabbitMQ is the task broker. Redis is the result backend and distributed lock store.

### Codebase Map

| Area | Location | Key Files |
|------|----------|-----------|
| API routes | `backend/api/v1/routes/` | `auth.py`, `governance.py`, `plugins.py`, `organizations.py` |
| FastAPI dependencies | `backend/api/v1/deps.py` | RBAC dependency functions |
| Plugin system | `backend/plugins/` | `base.py`, `registry.py`, `categories.py` |
| Governance services | `backend/services/governance/` | `admin_blocklist.py`, `telemetry.py` |
| Celery tasks | `backend/tasks/` | `webhook_tasks.py`, `governance_tasks.py` |
| Config | `backend/core/config.py` | Centralized `Settings` dataclass |
| Frontend | `frontend/src/` | React SPA |
| MCP Gateway | `mcp-gateway/src/` | Node.js bridge |
| Extension | `extension/src/` | VS Code / Cursor extension |

---

## Common Development Tasks

### Add a new integration plugin

1. Read [Plugin System Developer Guide](../features/plugin-system/developer-guide.md)
2. Create `plugins/<category>/<provider>/plugin.py` with `plugin = YourPlugin()`
3. Add tests in `tests/plugins/test_<provider>_plugin.py`
4. Document any new env vars in [Environment Variables Reference](environment-variables.md)

### Add a new API endpoint

1. Add the route to the appropriate file in `api/v1/routes/`
2. Use the correct RBAC dependency from `api/v1/deps.py`
3. Add a test

### Add a new Celery task

1. Create the task in `backend/tasks/`
2. Add `bind=True, max_retries=3, default_retry_delay=60`
3. Route to the right queue in `tasks/queues.py`
4. For periodic tasks: add to the Beat schedule in `celery_app.py`
5. Register the module in the `include` list in `celery_app.py`

Context (request ID, session ID, user ID, org ID) propagates automatically through task headers.

### Add a new AI agent

1. Create the agent in `backend/ai_engine/` or `backend/project_analysis/`
2. Wrap the entrypoint with `@traced_agent("agent_name")` from `observability.ai_decorators`
3. Call `record_llm_usage(response)` after each LLM response to capture token counts

See [Observability Developer Guide](observability.md) for full details.

### Set up IDE integration (optional)

Connect your local Cursor or VS Code to your local platform to see governance traces for your own AI actions. Follow the [IDE Integration User Guide](../features/ide-integration/user-guide.md).

---

## Getting Help

- Feature docs are in `docs/features/` — each feature has a developer guide and troubleshooting page
- Swagger UI at `/docs` is the authoritative API reference
- Look at existing plugin implementations for patterns: `plugins/ide/cursor/plugin.py`
- [Platform Troubleshooting](../operations/troubleshooting.md) covers common environment and service issues

---

## Next Steps

| What | Where |
|------|-------|
| Complete env var reference | [Environment Variables](environment-variables.md) |
| Understand the architecture | [Architecture](../platform/architecture.md) |
| Explore the API | http://localhost/api/docs or [API Reference](../platform/api-reference.md) |
| Production deployment | [Deployment Guide](../operations/deployment.md) |
| Self-signed and Let's Encrypt SSL | [SSL Setup](../operations/ssl-setup.md) |
| Add a new integration plugin | [Plugin System Developer Guide](../features/plugin-system/developer-guide.md) |
| Configure governance | [Governance User Guide](../features/governance/user-guide.md) |
