# brain-api

Brain API — the REST surface (FastAPI) for Context Brain V1.

This is the **only** read/write gateway for all Brain consumers (frontend,
SDK, MCP, Slack, agents). Writes go to the Redpanda bus (never directly to
Neo4j); reads query Neo4j/Postgres through RBAC-scoped Cypher.

Part of Context Brain V1. See `brain/README.md` and `brain/ARCHITECTURE.md`
for the full picture.

## Running

### Inside Docker (recommended)

```bash
# From the repository root:
make brain-up        # starts all Brain services including brain-api on port 18080
make brain-init      # apply Neo4j schema, Postgres migrations, Redpanda topics
```

The API is available at `http://localhost:18080`. Swagger UI is at
`http://localhost:18080/docs`.

### Locally (development)

```bash
cd brain/api
pip install -e ".[dev]"
uvicorn brain_api.app:app --host 0.0.0.0 --port 8080 --reload
```

Requires Python 3.11+. You must have Neo4j, Postgres, Redpanda, and Redis
reachable (see Configuration below).

## Authentication

All endpoints (except `/health`, `/ready`, `/metrics`) require a JWT
`Authorization: Bearer <token>` header.

The JWT must contain these claims:

| Claim | Type | Description |
|---|---|---|
| `sub` | string | User ID |
| `org_id` | int | Multi-tenant scope (every query is filtered by this) |
| `role` | string | `admin`, `member`, `agent`, or `service` |
| `aud` | string | Must match `BRAIN_JWT_AUDIENCE` (default: `cognitivtrust-platform`) |
| `iss` | string | Must match `BRAIN_JWT_ISSUER` (default: `cognitivtrust-platform`) |
| `exp` | int | Expiration timestamp |

For local development, mint a 24h dev JWT:

```bash
make brain-jwt
```

## Endpoints

All data endpoints are mounted under `/v1`.

### Health & Observability

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/health` | No | Liveness probe — process is up |
| GET | `/ready` | No | Readiness probe — Neo4j, Redis, Redpanda reachable |
| GET | `/metrics` | No | Prometheus metrics |
| GET | `/docs` | No | Swagger / OpenAPI UI |

### Atoms

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/atoms` | Yes | Emit an atom to the bus (returns 202). PII-redacted before publish. |
| GET | `/v1/atoms` | Yes | Paginated atom list. Filter by `type`, `change_id`. Cursor-based pagination. |
| GET | `/v1/atoms/{atom_id}` | Yes | Single atom by ID (org-scoped). |
| GET | `/v1/atoms/{atom_id}/evidence` | Yes | Full provenance: evidence, supersession chain, source metadata. |

### Changes

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/changes` | Yes | Paginated list. Filter by `status`, `owner`, readiness `band`. |
| GET | `/v1/changes/{change_id}` | Yes | Single Change with denormalized counts + readiness. |
| GET | `/v1/changes/{change_id}/timeline` | Yes | Full timeline via assembler `change_view` strategy (cached). |
| GET | `/v1/changes/{change_id}/graph` | Yes | Neighborhood subgraph (nodes + edges) for graph UIs. |

### Verify (Agent Gate)

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/changes/{change_id}/verify` | Yes | Agent-action verification. Returns `pass`/`warn`/`block` verdict. Rate-limited per (org, agent). Add `?explain=true` for LLM narrative. |

### Query

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/query` | Yes | Structured DSL query or raw Cypher (admin-only). Returns matching atoms. |

### Context

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/context` | Yes | Strategy-driven context bundle from the assembler. Strategies: `pr_review`, `ide_guidance`, `phase3_drift`, `governance`, `slack_qa`, `change_view`, `agent_verify`. |

### Decisions

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/decisions` | Yes | Decision Ledger. Filter by `service`, `topic`, `actor`, `repo`, `change_id`, `since_iso`. |

### Feedback

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/feedback` | Yes | Submit a FeedbackAtom (true_positive, false_positive, approve, reject, etc.). PII-redacted. |

### Agent Actions

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/agent-actions` | Yes | Agent-provenance compliance report. Filter by `since` (ISO or relative like `90d`), `human_review`. |

### Prewarm

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/prewarm/pr/{pr_id}` | Yes | Schedule assembler prewarm for a PR (called by webhooks). |

### Review Queue

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/review-queue` | Yes | Atoms quarantined by the confidence layer. Filter by `status` (default: `pending`). |
| POST | `/v1/review-queue/{atom_id}/decide` | Yes | Triage a queued atom (approve/reject). |

### Admin — Connectors

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/v1/admin/connectors` | Admin | List generic connector configs for an org. |
| POST | `/v1/admin/connectors` | Admin | Upload a connector YAML (starts in `staging`/`dry_run`). |
| POST | `/v1/admin/connectors/{config_id}/promote` | Admin | Promote a connector to `live`. |

## Configuration

All settings are loaded from the `.env.brain` file at the repository root
(via `pydantic-settings`). Key variables:

| Variable | Default | Description |
|---|---|---|
| `BRAIN_ENABLED` | `true` | Master switch |
| `BRAIN_API_HOST` | `0.0.0.0` | Bind address |
| `BRAIN_API_PORT` | `8080` | Listen port (mapped to 18080 on host) |
| `BRAIN_API_LOG_LEVEL` | `INFO` | Log level |
| `BRAIN_JWT_SECRET` | dev placeholder | **Must change in production.** 32+ byte signing key. |
| `BRAIN_JWT_ALGORITHM` | `HS256` | JWT algorithm |
| `BRAIN_JWT_AUDIENCE` | `cognitivtrust-platform` | Expected `aud` claim |
| `BRAIN_JWT_ISSUER` | `cognitivtrust-platform` | Expected `iss` claim |
| `NEO4J_URI` | `bolt://neo4j-brain:7687` | Neo4j connection |
| `NEO4J_USER` / `NEO4J_PASSWORD` | `neo4j` / dev placeholder | Neo4j credentials |
| `PGB_HOST` / `PGB_PORT` | `postgres-brain` / `5432` | Postgres (embeddings, audit, review queue) |
| `REDPANDA_BOOTSTRAP` | `redpanda:9092` | Redpanda/Kafka bootstrap |
| `REDIS_URL` | `redis://redis:6379/3` | Redis (cache + rate limiting) |
| `BRAIN_ASSEMBLER_URL` | `http://brain-assembler:8081` | Internal assembler hop |
| `BRAIN_EMBEDDER_URL` | `http://brain-embedder:9100` | Internal embedder hop |
| `BRAIN_RBAC_STRICT` | `true` | Enforce RBAC org scoping |
| `BRAIN_VERIFY_RATE_PER_MIN` | `30` | Verify endpoint rate limit per (org, agent) |

See `brain/.env.brain.example` for the full template.

## Project Structure

```
brain/api/
├── brain_api/
│   ├── app.py              # FastAPI app factory, middleware, route mounting
│   ├── config.py           # pydantic-settings config (lru_cache singleton)
│   ├── dependencies/       # FastAPI Depends (auth, org access)
│   ├── auth/               # JWT primitives (decode/verify)
│   ├── governance/         # RBAC, audit chain, PII gate
│   ├── routes/             # HTTP handlers only
│   ├── services/           # Business logic (ingest, atoms, …)
│   ├── repositories/       # Neo4j, Postgres, Redis, Redpanda access
│   ├── utils/              # Serialization helpers (graph_payload)
│   ├── routes/
│   │   ├── health.py       # /health, /ready
│   │   ├── ingest.py       # /v1/ingest/events (backend service auth)
│   │   ├── atoms.py        # /v1/atoms CRUD
│   │   └── …               # changes, query, context, verify, etc.
│   ├── metrics.py          # Prometheus counters/histograms
│   └── logging_config.py   # structlog configuration
└── pyproject.toml          # Dependencies (FastAPI, neo4j, asyncpg, etc.)
```

## Testing

```bash
make brain-test-unit         # Unit tests inside brain-api container
make brain-test-integration  # Integration tests (needs running stack)
make brain-test-e2e          # End-to-end tests
make brain-test-security     # Security-focused tests
make brain-smoke             # Quick smoke test across all layers
```
