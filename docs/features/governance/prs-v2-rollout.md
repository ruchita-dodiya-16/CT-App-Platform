---
title: PRS v2 Rollout & Migration
tags: [prs, rollout, feature-flags, migration, brain, deployment]
---

# PRS v2 Rollout & Migration

This page documents PRS rollout flags, the stack-wide default-on behavior, and the places where an operator can still disable PRS explicitly.

**Changelog (2026-05-21 — 2026-05-25)** — sourced from commits by `yashshah-ct`:

- Initial PRS v2 API routes, metrics, migrations `0004_readiness.sql` / `0005_readiness_v2.sql`
- Platform `/v2` read proxy with Brain user JWT minting
- Frontend Readiness tab and `prsApi.js`
- Brain ingest JWT secret alias alignment (`BRAIN_INGEST_JWT_HS256_SECRET` ↔ `_CURRENT`)
- Change ID relay for stable GitHub replay identity
- Docker/compose defaults: PRS flags **on** across `brain-api`, platform backend/workers, frontend runtime, and the MCP gateway. Disable a PRS capability only by setting its flag explicitly to `false`.
- Bug fixes: migrations, MV guards, immutable idempotency index, presentation/scoring freshness, PR analysis persistence

---

## Flag reference

### Brain API (`brain-api` / `.env.brain`)

| Variable | `.env.example` / platform root | `brain-api` code default | Notes |
|----------|-------------------------------|--------------------------|-------|
| `PRS_V2_ENABLED` | `true` | `true` | Master switch for `/v2` routers; disable only with explicit `false` |
| `PRS_V1_SUNSET_AT` | empty | `null` | RFC 8594 `Sunset` header on v1 when set |
| `PRS_PROJECT_ROLLUP_ENABLED` | `true` | `true` | Project readiness endpoints; disable only with explicit `false` |
| `PRS_PROJECTION_ENABLED` | `true` | `true` | If-merged projection; disable only with explicit `false` |
| `PRS_GATE_RECOMMENDATION_ENABLED` | `true` | `true` | Merge verdict on surfaces; disable only with explicit `false` |
| `PRS_LLM_EXPLAIN_ENABLED` | `false` | `false` | **Keep false** unless provider+model set; startup validates |
| `PRS_LLM_PROVIDER` | empty | `null` | Required when LLM explain enabled |
| `PRS_LLM_MODEL` | empty | `null` | Required when LLM explain enabled |
| `PRS_BROKER_ENABLED` | `true` | `true` | `POST /v2/prs/presentation`; disable only with explicit `false` |
| `PRS_SURFACE_*` | `true` | `true` | Per-surface adapters; disable only with explicit `false` |
| `PRS_SIGNAL_SINK_ENABLED` | `true` | `true` | Internal usage events after broker; disable only with explicit `false` |
| `PRS_SIGNAL_PROJECTOR_ENABLED` | `true` | `true` | Declared for v3; limited v2 use; disable only with explicit `false` |
| `PRS_OUTCOME_JOINER_ENABLED` | `true` | `true` | Declared for v3; limited v2 use; disable only with explicit `false` |
| `PRS_ACTIVE_LEARNING_ENABLED` | `true` | `true` | Weights calibration path; disable only with explicit `false` |
| `PRS_WEIGHTS_*` | `true` | `true` | Calibration / promotion; disable only with explicit `false` |
| `BRAIN_INTERNAL_DB_DSN` | empty | optional | Dedicated DSN for signal sink |

### Platform backend (root `.env`)

| Variable | Default in `.env.example` | Purpose |
|----------|---------------------------|---------|
| `BRAIN_API_URL` | (via compose) `http://brain-api:8080` | Upstream for read proxy |
| `BRAIN_API_USER_JWT_SECRET` | falls back to `BRAIN_JWT_SECRET` | Signs proxy tokens for brain-api |
| `BRAIN_API_USER_JWT_*` | audience/issuer/TTL | Claim shape for Brain RBAC |
| `BRAIN_INGEST_*` | see [ingestion doc](../../platform/backend-brain-ingestion.md) | Async event delivery |
| `PRS_PLATFORM_*` | `true` | Platform PRS surfaces are enabled unless explicitly `false` |

### Frontend (runtime via `docker-entrypoint.sh`)

| Variable | `.env.example` | Docker entrypoint default |
|----------|----------------|---------------------------|
| `VITE_PRS_V2_ENABLED` | `true` | `true` |
| `VITE_PRS_PROJECT_TAB_ENABLED` | `true` | `true` |
| `VITE_API_BASE_URL` | empty → same-origin `/api` | empty OK |
| `VITE_BRAIN_*` | — | Brain UI flags default on in entrypoint |

!!! tip "Production-safe default"
    PRS is now default-on across all supported runtimes. Leave PRS flags unset to keep them enabled. Set a flag explicitly to `false` when you need a kill switch for a specific PRS capability.

---

## Verification order

1. **Deploy Brain stack** and run `bash backend/brain/tools/init_stack.sh` (migrations must succeed — see [bugs](../../bugs/README.md)).
2. **Verify** `GET /ready` on brain-api (APOC + readiness_data OK).
3. Set **`BRAIN_JWT_SECRET`** / **`BRAIN_API_USER_JWT_SECRET`** consistently on platform backend and brain-api.
4. Align **`BRAIN_INGEST_JWT_HS256_SECRET`** (or `_CURRENT`) on backend and brain-api — [JWT mismatch bug](../../bugs/brain-ingest-jwt-secret-mismatch.md).
5. Enable **`BRAIN_INGEST_ENABLED=true`** and confirm outbox delivery.
6. Verify the default-on PRS flags are not being overridden to `false` in deploy-time env sources.
7. Optionally enable **`PRS_LLM_EXPLAIN_ENABLED`** only after setting provider and model.

---

## Migration notes

### Postgres-brain

| Migration | Purpose |
|-----------|---------|
| `0004_readiness.sql` | `readiness_timeseries`, optional `mv_readiness_by_author` (guarded if `change_authors` missing) |
| `0005_readiness_v2.sql` | v2 tables, idempotency index via immutable `prs_truncate_to_second()` |

Re-run `init_stack.sh` after extractors create `change_authors` to materialize the author MV.

### v1 → v2 clients

- Point reads at `/v2/changes/{id}/readiness` (schema `readiness.v2`).
- v1 shim remains; monitor `prs_v1_deprecated_calls_total`.
- Set `PRS_V1_SUNSET_AT` before removing v1 routes.

### Frontend API base URL

The SPA defaults to **same-origin** `/api` when `VITE_API_BASE_URL` is unset, so PRS calls hit the platform proxy. See [frontend PRS runtime config](../../bugs/frontend-prs-runtime-config.md).

---

## Validation checklist

```bash
# Brain health (adjust port if BRAIN_API_PUBLIC_PORT differs)
curl -s http://localhost:18080/ready | jq .

# Platform proxy (user JWT from normal login)
curl -s -H "Authorization: Bearer $PLATFORM_JWT" \
  "http://localhost/api/v2/projects/1/readiness?window=14d" | jq .

# Direct brain-api (dev only)
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes/chg_example/readiness?org_id=1" | jq .schema_version
```

Expected: `readiness.v2`, non-stale `computed_at`, explain drawer loads without 500.

---

## Rollback

1. Set `PRS_V2_ENABLED=false` on brain-api and restart.
2. Set `VITE_PRS_V2_ENABLED=false` on frontend and restart (runtime only).
3. Leave ingest enabled if other Brain features still needed.

Database migrations are forward-only; rolling back code does not drop v2 tables.

---

## See also

- [Production Readiness Score (PRS)](production-readiness-score.md)
- [Deployment Guide — Brain overlay](../../operations/deployment.md#context-brain--prs)
- [Environment Variables](../../development/environment-variables.md#prs-production-readiness-score)
