# Context Brain — Production Readiness

> Guidelines, release checklist, per-org resource sizing, and beta validation plan.
> Aligns with Platform backend conventions and PR #184 review feedback.

---

## 1. Platform practices (reference baseline)

### Technical

| Practice | Platform backend | Brain (target) |
|----------|------------------|----------------|
| Layered API | `api/v1/routes` → `services` → `database/repositories` | `routes` → `services` → `repositories` |
| Config | `core.config.Settings` env-driven | `brain_api.config` pydantic-settings |
| Migrations | Alembic numbered chain (`024` → `025`) | Platform DB: `025_brain_outbox_events`; Brain PG: `infra/postgres/migrations` |
| Auth | Centralized `services/rbac` + route dependencies | `dependencies/auth.py` + `auth/jwt.py` + `governance/rbac.py` |
| Inter-service TLS | HTTPS URLs in prod; secrets from env/secret manager | `BRAIN_INGEST_URL=https://...`; `BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD=true` |
| Async jobs | Celery beat + named tasks | Outbox dispatch (30s), retention cleanup (daily) |
| Observability | OpenTelemetry + structured logs | `OTEL_*`, structlog, `/metrics` |
| Tests | pytest unit + integration | `backend/brain/tests/{unit,integration,e2e,security}` |

### Non-technical

| Dimension | How Platform does it | Brain alignment |
|-----------|---------------------|-----------------|
| **Maintainability** | Single source tree under `backend/`; repos own DB access | `backend/brain/` only (no duplicate `brain/` at repo root) |
| **Reusability** | Shared `brain_core` atoms/edges; SDK + MCP | Python SDK, TS MCP, shared contracts in `contracts/brain_ingest/` |
| **Scalability** | Horizontally scaled API + workers; Redis/RabbitMQ | Redpanda partitions keyed by `org_id`; extractor worker pools |
| **Flexibility** | Feature flags via env (`BRAIN_INGEST_ENABLED`) | Per-org graph isolation; connector admin API |
| **Security** | RBAC, org scoping, no secrets in code | JWT + HMAC ingest, PII gate, audit Merkle chain, cross-tenant tests |
| **Manageability** | Platform admin routes, runbooks | `platform_admin` outbox list/replay; `RUNBOOK.md`, `DEPLOYMENT.md` |

---

## 2. PR #184 review — resolution status

| Review item | Resolution |
|-------------|------------|
| Alembic parent `024`, revision `025` | `025_brain_outbox_events.py` revises `024_add_project_environment` |
| brain_api folder structure | `routes/`, `services/`, `repositories/`, `utils/`, `dependencies/`, `auth/`, `governance/` |
| Centralized auth | `dependencies/auth.py` for FastAPI deps; `security.py` for service ingest |
| HTTPS for `BRAIN_INGEST_URL` | Default `https://brain-api:8100`; prod guard in `_validate_dispatch_url` |
| Outbox duplication concern | Transactional outbox (not duplicate of `webhook_events`); idempotency + 7d/30d retention GC |
| Duplicate `brain/` folders | Removed root stub; compose paths use `backend/brain/` only |
| Missing `/v1/ingest/events` route | `routes/ingest.py` added |

---

## 3. Production release checklist

### Pre-deploy

- [ ] Alembic `025` applied on platform Postgres (`brain_outbox_events` table exists)
- [ ] Brain Postgres migrations applied (`postgres-brain` init or manual)
- [ ] Neo4j `init.cypher` applied; APOC enabled
- [ ] Redpanda topics created (`brain/tools/init_stack.sh` or `infra/redpanda/topics.yaml`)
- [ ] Secrets in secret manager (not `.env`): `BRAIN_JWT_SECRET`, `NEO4J_PASSWORD`, `BRAIN_INGEST_SHARED_SECRET_*`, LLM keys
- [ ] `BRAIN_INGEST_URL` uses **https** with valid cert (or mTLS: `BRAIN_INGEST_TLS_ENABLED=true`)
- [ ] `BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD=true`, `BRAIN_INGEST_VERIFY_TLS=true`
- [ ] JWT: RS256/ES256 in prod (`BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD=false`)
- [ ] `BRAIN_INGEST_ENABLED=false` until smoke pass, then enable per environment
- [ ] Resource limits set in orchestrator (see §4)
- [ ] Backup policies: Neo4j + `postgres-brain` + Redpanda retention documented

### Deploy sequence

1. Deploy infra: `postgres-brain`, `neo4j-brain`, `redpanda`, `redis` (shared), `minio`
2. Deploy `brain-api`, `brain-assembler`, `brain-embedder`
3. Deploy extractors + linkers + learning workers
4. Run smoke: `backend/brain/tools/smoke.sh`
5. Set `BRAIN_INGEST_ENABLED=true` on platform backend + celery workers
6. Verify outbox dispatch metrics and `/v1/ingest/events` 202 responses
7. Enable frontend/MCP only after health + cross-tenant tests pass

### Post-deploy validation

- [ ] `GET /health` and `GET /ready` on brain-api (200)
- [ ] Platform `GET /v1/platform-admin/brain/outbox` shows deliverable rows
- [ ] Synthetic webhook → outbox → brain raw event → Neo4j atom (one org)
- [ ] Cross-tenant test suite green (`tests/security/test_cross_tenant.py`)
- [ ] Prometheus scrape `/metrics`; alerts on outbox `dead_lettered` rate
- [ ] Audit chain verifier (`tools/audit_chain_verifier.py`) sample pass

### Rollback

- [ ] Set `BRAIN_INGEST_ENABLED=false` (stops new outbox rows; existing rows drain or DLQ)
- [ ] Scale brain workers to 0; platform continues without graph updates
- [ ] Do **not** drop `brain_outbox_events` until backlog cleared or exported

---

## 4. Per-org resource profiling (prototype)

Sizing assumes **one dedicated Brain stack per deployment** with multi-tenant `org_id` isolation in Neo4j/Postgres. Scale horizontally by adding extractor/linker replicas; scale vertically for Neo4j heap.

### Tier definitions

| Tier | Orgs | Active repos | PRs/month | Slack msgs/day |
|------|------|--------------|-------------|----------------|
| **S** | 1 | ≤5 | ≤50 | ≤200 |
| **M** | 1–5 | ≤25 | ≤500 | ≤2k |
| **L** | 5–20 | ≤100 | ≤5k | ≤10k |
| **XL** | 20+ | 100+ | 5k+ | 10k+ |

### Recommended limits (Docker / K8s)

| Service | S (per org) | M | L | XL |
|---------|-------------|---|---|-----|
| **brain-api** | 512Mi / 0.5 CPU | 1Gi / 1 CPU | 2Gi / 2 CPU | 2Gi × N replicas |
| **brain-assembler** | 768Mi / 0.75 CPU | 1.5Gi / 1.5 CPU | 3Gi / 2 CPU | 3Gi × N |
| **neo4j-brain** | 2Gi heap, 20Gi disk | 4Gi / 80Gi | 8Gi / 200Gi | Cluster + 500Gi+ |
| **postgres-brain** | 1Gi / 20Gi | 2Gi / 50Gi | 4Gi / 150Gi | Managed PG |
| **redpanda** | 2Gi / 30Gi | 4Gi / 100Gi | 8Gi / 300Gi | Dedicated cluster |
| **extractors (each pool)** | 512Mi / 0.5 CPU | 1Gi / 1 CPU | 1Gi × 2 replicas | Auto-scale on lag |
| **linker workers** | 512Mi / 0.5 CPU | 1Gi / 1 CPU | 1Gi × 2 | Beat + workers |
| **redis (brain DB index)** | 128Mi | 256Mi | 512Mi | Shared cluster slice |

**Storage growth drivers (per org/month, order of magnitude):**

- Neo4j: ~50–500 MB per active repo (atoms + edges + embeddings metadata)
- Postgres brain: audit chain + embeddings table ~10–100 MB
- Redpanda: 7–30 day retention on `raw.*` / `atoms.*` topics
- Platform `brain_outbox_events`: ~1 row per webhook when ingest enabled; 7-day retention after delivery

### Profiling script (beta)

```bash
# After 7 days of beta traffic for org_id=12:
docker stats --no-stream neo4j-brain postgres-brain brain-api brain-assembler
# Neo4j store size:
docker exec neo4j-brain du -sh /data
# Outbox backlog:
curl -s -H "Authorization: Bearer $ADMIN_JWT" \
  "$PLATFORM_URL/v1/platform-admin/brain/outbox?org_id=12&status=pending" | jq '.total'
```

---

## 5. Beta test plan (prototype)

### Goals

Validate ingest → graph → query → assembler context for **one pilot org** before prod enablement.

### Environment

- Staging platform + Brain stack
- `BRAIN_INGEST_ENABLED=true`, `BRAIN_INGEST_URL=https://brain-api:8080` (TLS terminated at ingress)
- Single org (`org_id` from pilot tenant)

### Test matrix

| # | Scenario | Steps | Pass criteria |
|---|----------|-------|---------------|
| 1 | Health | `curl brain-api/health`, `/ready` | 200, Neo4j + Redis up |
| 2 | Webhook ingest | GitHub test PR webhook to platform | `webhook_events` + one `brain_outbox_events` row |
| 3 | Outbox delivery | Wait 30s or trigger celery | outbox `delivered`, brain `brain_raw_events` row |
| 4 | Graph materialization | Check Neo4j | `Change` / `CodeAtom` nodes for PR |
| 5 | Query API | `POST /v1/query` with org JWT | Results scoped to org only |
| 6 | Context assembler | `GET /v1/context?strategy=pr_review&change_id=...` | Bundle within token budget |
| 7 | Cross-tenant | JWT org A queries org B id | 403 |
| 8 | PII gate | POST atom with email in payload | Redacted in bus payload |
| 9 | Idempotency | Replay same webhook | No duplicate outbox row |
| 10 | Failure | Stop brain-api 5 min | Outbox retries; no platform transaction loss |
| 11 | Recovery | Start brain-api | Backlog drains to `delivered` |
| 12 | MCP (optional) | Cursor MCP `context` tool | Same data as API |
| 13 | PRS v2 read path | Replay `chg_8a2f`, hit readiness/history/explain/timeseries | All four return `200`; explain may degrade with `llm_unavailable`, never `500` |

### How to run (automated slice)

```bash
cd platform
docker compose -f docker-compose.yml -f backend/brain/docker-compose.brain.yml --env-file .env.brain up -d
backend/brain/tools/smoke.sh
pytest backend/brain/tests/unit backend/brain/tests/security -q
pytest backend/tests/test_brain_bridge.py -q
```

### Exit criteria for prod

- All 12 beta scenarios pass on staging
- PRS v2 latest/history/explain/timeseries validation passes on the Docker stack
- 7-day soak: p95 `POST /v1/context` < 5s, outbox DLQ rate < 0.1%
- Security review sign-off on ingest auth rotation runbook
- On-call runbook (`RUNBOOK.md`) acknowledged

---

## 6. Operational notes

- **Outbox vs webhook_events**: webhook table is inbound audit; outbox is outbound delivery state. Not redundant.
- **HTTPS**: External and backend→brain URLs use TLS; internal Docker mesh may use HTTP only when `ENV=development` and URL explicitly set to `http://`.
- **Single tree**: All Brain code under `platform/backend/brain/`; compose/build paths use `backend/brain/`.
