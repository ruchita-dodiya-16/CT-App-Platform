---
title: Platform Architecture
tags: [architecture, docker, fastapi, react, celery, rabbitmq, redis, postgresql, mcp-gateway, nginx]
---

# Platform Architecture

## Service Overview

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                           CognitivTrust Platform                             │
├────────────┬─────────────┬────────────┬──────────────┬───────────────────────┤
│  Proxy     │  Website    │  Frontend  │  Backend API │  MCP Gateway          │
│  nginx     │  Next.js    │  React+Vite│  FastAPI     │  Node.js/TS           │
│  :80/:443  │  :3000      │  :8080     │  :8000       │                       │
├────────────┴─────────────┴────────────┴──────────────┴───────────────────────┤
│  Celery Workers (share backend image)    ┌───────────┐  ┌───────────┐        │
│  celery-worker + celery-beat             │  Redis    │  │ RabbitMQ  │        │
│                                          │  :6379    │  │ :5672     │        │
│  ┌───────────┐                           │ redisdata │  │rabbitmqdata│       │
│  │PostgreSQL │                           └───────────┘  └───────────┘        │
│  │ :5432     │                                                                │
│  │ pgdata    │              Named Docker Volumes (persistent)                 │
│  └───────────┘                                                                │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Services

### Backend API (FastAPI) — `:8000`

The central REST API. Handles authentication, organization management, governance policy CRUD, integration management, and webhook ingestion.

| Property | Value |
|----------|-------|
| Framework | FastAPI 0.100+ |
| ORM | SQLAlchemy 2.x with `lazy="selectin"` and composite indexes |
| Auth | JWT (PyJWT), OAuth2 (Google, GitHub, Azure DevOps) |
| Middleware | CORS, session, rate limiting, observability |
| Health check | `GET /health` → `{"ok": true}` |

### Frontend (React + Vite) — `:8080`

Single-page application served via nginx in production.

| Property | Value |
|----------|-------|
| Framework | React 19 |
| Build | Vite |
| Routing | React Router |
| State | React Query + Context |
| Health check | `wget --spider http://localhost:80/` |

### MCP Gateway (Node.js/TypeScript)

Bridges IDE extensions to the backend via the Model Context Protocol. Exposes MCP tools over HTTP and a hook analysis endpoint.

| Property | Value |
|----------|-------|
| Runtime | Node.js 20+ |
| Protocol | HTTP + SSE (MCP) |
| MCP tools | `check_policy`, `get_org_rules`, `report_violation` |
| Hook endpoint | `POST /hook/analyze` |
| Health check | `GET /health` → `{"ok": true}` |

### Website (Next.js) — `:3000`

Marketing and public-facing website. Routed through the proxy.

### Proxy (nginx) — `:80` / `:443`

Reverse proxy and SSL termination. Single entry point for all external traffic.

| Property | Value |
|----------|-------|
| Domain mode | Auto-obtains Let's Encrypt certificates when `DOMAIN_*` env vars are set |
| IP mode | Generates a self-signed certificate |
| Health check | `GET /nginx-health` |

### Celery Worker + Beat

Asynchronous task processing. Shares the `ghcr.io/cognitivtrust/backend` image.

| Property | Value |
|----------|-------|
| Broker | RabbitMQ (AMQP) |
| Result backend | Redis |
| Queues | `critical`(9), `governance`(8), `webhooks`(7), `analysis`(5), `default`(3), `notifications`(2), `cleanup`(1) |
| Worker pools | critical, default, background — auto-scale based on CPU |

### PostgreSQL

Primary data store. All application state is persisted here.

| Mode | Backend |
|------|---------|
| Local dev | `postgres:16-alpine` container, data in `pgdata` named volume |
| Production | CloudSQL via `cloudsql-proxy` sidecar |

### Redis

Used for:
- Governance config and policy caching (60s TTL)
- Real-time telemetry counters
- Rate limiting state (inbound HTTP: `rate_limit:counter:*`)
- Celery result backend
- Trace buffer (flushed to Postgres every 60s)
- **VCS tree index** — `vcs:tree:{org_id}:{repo}:{sha[:8]}` (2-hour TTL, per analysis run)
- **VCS file blobs** — `vcs:file:{org_id}:{repo}:{sha[:8]}:{path_hash}` (2-hour TTL, ephemerally cached file content)
- **VCS rate-limit state** — `vcs:ratelimit:{provider}:{org_id}` (1-hour TTL, shared across Celery workers)

Data persists in `redisdata` named volume with AOF enabled.

> The VCS tree and file keys are **never written to disk** in the pgdata or backenddata volumes. They live only in Redis and expire automatically. This is the mechanism by which the platform achieves zero persistent storage of customer source code.

### RabbitMQ

AMQP broker for Celery. Durable queues with consumer timeout and heartbeat. Management UI at `:15672`.

### Context Brain (optional overlay)

Deployed via `backend/brain/docker-compose.brain.yml` on the shared `appnet` network. Not part of the default five-image platform build; operators add the overlay for graph intelligence, ingest, and PRS.

| Service | Role |
|---------|------|
| `brain-api` | Graph/read APIs, ingest intake, PRS `/v2` routes |
| `brain-assembler` | LLM strategies (e.g. readiness explain) |
| `brain-extractor-stream` | Webhook/stream → Neo4j atoms |
| `brain-linker` | Readiness recompute, change edges |
| `neo4j-brain` | Knowledge graph |
| `postgres-brain` | Readiness timeseries, ingest ledger |
| `redpanda` | Event bus between Brain components |

**Platform integration**

- **Write path**: Backend transactional outbox → signed ingest POST → `brain-api` ([Backend → Brain Ingestion](backend-brain-ingestion.md)).
- **Read path**: Browser → platform `GET/POST /api/v2/*` → JWT minting → `brain-api` ([PRS](../features/governance/production-readiness-score.md)).

---

## Docker Images

5 distinct images built and pushed to GitHub Container Registry (`ghcr.io/cognitivtrust/*`):

| Image | Used By | Approx Size |
|-------|---------|-------------|
| `ghcr.io/cognitivtrust/backend` | backend, celery-worker, celery-beat | ~1.5 GB |
| `ghcr.io/cognitivtrust/frontend` | frontend | ~65 MB |
| `ghcr.io/cognitivtrust/mcp-gateway` | mcp-gateway | ~35 MB |
| `ghcr.io/cognitivtrust/website` | website | ~120 MB |
| `ghcr.io/cognitivtrust/proxy` | proxy | ~25 MB |

Images are tagged `YYYYMMDD-HHMMSS-<git-sha>` (immutable) plus mutable aliases (`latest`, `main`, `develop`).

---

## Persistent Volumes

All stateful services use Docker named volumes. Data survives container restarts and `docker compose down` (without `-v`).

| Volume | Service | Contents |
|--------|---------|----------|
| `pgdata` | postgres | PostgreSQL data directory |
| `redisdata` | redis | Redis AOF files |
| `rabbitmqdata` | rabbitmq | Queues, exchanges, bindings |
| `backenddata` | backend, celery-worker | Backend working data (analysis artifacts, workspace dirs — **no cloned repos**) |
| `celerybeatdata` | celery-beat | Beat schedule |

---

## API Routes

All endpoints use the `/v1/` prefix. No legacy unversioned routes.

| Prefix | Module | Purpose |
|--------|--------|---------|
| `/v2/` | `api/v2/routes/prs_proxy.py` | Authenticated read proxy to brain-api (PRS, Brain UI reads) |
| `/v1/auth/` | `api/v1/routes/auth.py` | Auth, OAuth, SSO, profile, org switching |
| `/v1/organizations/` | `api/v1/routes/organizations.py` | Organization management |
| `/v1/governance/` | `api/v1/routes/governance.py` | Policy CRUD, telemetry, IDE config |
| `/v1/plugins/` | `api/v1/routes/plugins.py` | All integrations: VCS, IDE, Chat, Ticket, Deployment + webhooks |

IDE setup, session, heartbeat, token refresh, and hooks are all served under `/v1/plugins/` — there is no separate IDE router.

---

## Data Flows

### Governance Hook (IDE → Policy Check)

```
IDE Extension
    │ hook fires (e.g. beforeShellExecution)
    ▼
MCP Gateway
    │ POST /hook/analyze
    ▼
Backend API (:8000)
    │ POST /v1/governance/policies/analyze
    ▼
Event classifier
    ├─ FULL_INTELLIGENCE → AI agent (Claude)
    └─ BLOCKLIST_ONLY → AdminBlocklist.check()
    │
    ▼
Response: { verdict: allow | block | warn }
```

### Webhook Ingestion

```
External Service (GitHub, Slack, Jira)
    │ POST /v1/plugins/{provider}/webhooks?org_id=X
    ▼
Backend API
    │ Verify signature
    │ Deduplicate by payload_hash
    │ Persist to webhook_events
    ▼
Celery Task Queue (RabbitMQ)
    │ process_{provider}_webhook task
    ▼
Celery Worker
    │ Parse → UnifiedEventContract → downstream tasks
```

### Project Analysis — Zero-Clone Code Access

```
Celery Analysis Task (analysis queue)
    │ VFSSessionManager.create_analysis_context(analysis_id, repos, org_id)
    ▼
VCSContentService.init_repo_session()  ×  N repos
    │ Check Redis: vcs:tree:{org_id}:{repo}:{sha[:8]}
    │   HIT  → restore tree from cache  (0 API calls)
    │   MISS → VCSRateLimiter.acquire() → VCS Plugin → VCS API
    │           cache tree in Redis (TTL 2 h)
    ▼
VFSAnalysisContext  (registered with VFS tools)
    │
Analysis Agents (Meta Orchestrator, Architecture, Threat Modeler, …)
    │ vfs_read_file / vfs_glob / vfs_grep / vfs_list_directory
    ▼
VCSContentService.read_file()
    │ Check Redis: vcs:file:{org_id}:{repo}:{sha[:8]}:{path_hash}
    │   HIT  → return cached content  (0 API calls)
    │   MISS → VCSRateLimiter.acquire() → VCS Plugin → VCS API
    │           cache blob in Redis (TTL 2 h)
    ▼
Agent receives file content  (never written to disk)
    │
Analysis task end → VFSSessionManager.remove_context() → Redis keys evicted
```

Key property: **customer source code never touches any persistent volume**. All code lives in Redis with a 2-hour TTL. See [Zero-Clone VCS Gateway](../features/project-analysis/zero-clone-vcs-gateway.md) for full details.

### Authentication Flow

```
User → click "Login with Google"
    ▼
Backend API → Google OAuth
    │ Authorization code exchange
    ▼
Backend → create/find user, issue JWT
    ▼
Frontend → store JWT in localStorage
    │ All subsequent requests: Authorization: Bearer <jwt>
    ▼
Backend → decode JWT → resolve org context
```

---

## Centralized Configuration

All settings are managed through `core/config.py`:

```python
from core.config import get_settings
settings = get_settings()  # cached @lru_cache singleton
```

`Settings` centralizes JWT config, database credentials, Redis URL, rate limiting, and encryption keys.

---

## Exception Hierarchy

```
PlatformError (base — 500)
├── AuthenticationError (401)
├── AuthorizationError (403)
├── NotFoundError (404)
├── ConflictError (409)
├── ValidationError (422)
├── RateLimitError (429)
├── ExternalServiceError (502)
├── PluginError (500, plugin-scoped)
│   └── CredentialError (401, credential-specific)
```

All exceptions carry `error_code`, `status_code`, and optional `details`. FastAPI exception handlers translate these into consistent JSON error responses.

---

---

## Ports Reference

### Local Development (Mode 1 — Direct, no proxy)

| Service | Host Port | Internal Port | Protocol |
|---------|-----------|---------------|----------|
| Backend (FastAPI) | `8000` | `8000` | HTTP |
| Frontend (Vite dev) | `8080` | `8080` | HTTP |
| MCP Gateway | `7001` | `7001` | HTTP |
| PostgreSQL | `5432` | `5432` | TCP |
| Redis | `6379` | `6379` | TCP |
| RabbitMQ | `5672` | `5672` | AMQP |
| RabbitMQ Management UI | `15672` | `15672` | HTTP |
| nginx proxy | `80` | `80` | HTTP |
| nginx proxy (HTTPS) | `443` | `443` | HTTPS |
| MkDocs (docs site) | `8001` | `80` | HTTP |

### Production (VM — Mode 4 Domain)

| Service | Exposed | Notes |
|---------|---------|-------|
| nginx proxy | `80`, `443` | Only public-facing service |
| All others | Internal only | Docker network only; not bound to host ports |

### Service-to-Service (Internal Docker Network)

All services communicate over the `platform` Docker network using container names:

| Route | Source | Destination | Port |
|-------|--------|-------------|------|
| API requests | `proxy` | `backend:8000` | 8000 |
| Frontend | `proxy` | `frontend:80` | 80 |
| MCP Gateway | `proxy` | `mcp-gateway:7001` | 7001 |
| Celery tasks | `celery-worker`, `celery-beat` | `rabbitmq:5672` | 5672 |
| Cache / locks | All backend services | `redis:6379` | 6379 |
| Database | All backend services | `postgres:5432` | 5432 |

---

## See Also

- [Database Schema](database.md)
- [API Reference](api-reference.md)
- [Backend → Brain Ingestion](backend-brain-ingestion.md)
- [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md)
- [Deployment Architecture](../operations/deployment.md)
- [Scaling](../operations/scaling.md)
