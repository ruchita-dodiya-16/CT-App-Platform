---
title: Production Readiness Score (PRS)
tags: [governance, prs, readiness, brain, release-gate, scoring]
---

# Production Readiness Score (PRS)

PRS (Production Readiness Score) is a deterministic, evidence-backed readiness model for changes and projects. It runs in the **Brain** service (`brain-api`, linkers, Postgres-brain, Neo4j) and is surfaced in the platform UI through a **read-side proxy** on the main backend.

PRS v2 is the current contract (`readiness.v2` schema, nine-component breakdown, project rollups, optional LLM explainer with deterministic fallback).

---

## Architecture

```mermaid
flowchart LR
  subgraph platform [Platform backend]
    UI[Frontend SPA]
    Proxy["/v2/* PRS proxy"]
    Ingest[Brain ingest outbox]
    PRTasks[PR analysis tasks]
  end
  subgraph brain [Brain stack]
    API[brain-api /v2]
    Linker[change_edge_linker]
    Scorer[readiness_scorer]
    PG[(postgres-brain)]
    N4[(Neo4j)]
  end
  UI --> Proxy
  Proxy -->|user JWT minted| API
  Ingest --> API
  PRTasks -->|facts / atoms| N4
  API --> PG
  Linker --> Scorer
  Scorer --> N4
  Scorer --> PG
```

| Layer | Responsibility |
|-------|----------------|
| **Platform backend** | User auth, `/v2/{path}` proxy to `brain-api`, webhook → ingest outbox, PR analysis → Brain facts |
| **brain-api** | Read APIs, presentation broker, v1 deprecation shim, health/readiness checks |
| **Linkers** | Recompute readiness on graph/atom changes; persist snapshots to `readiness_timeseries` |
| **Frontend** | Project Readiness tab, open-PR table, “Why this score” drawer (`prsApi.js` → `/v2/...`) |

---

## User-facing surfaces

When [PRS rollout flags](prs-v2-rollout.md) are enabled:

| Surface | Route / API | Description |
|---------|-------------|-------------|
| Project Readiness tab | `/app/projects/:id/readiness` | Rollup score, sprint trend, open PRs |
| Why this score | `GET /v2/changes/{id}/readiness/explain` | Deterministic facts + optional LLM narrative |
| Change list (Brain UI) | `/app/brain/changes` | Per-change readiness band (`ready` / `warn` / `blocked`) |

The SPA calls the **platform** API at `/api/v2/...` (same-origin). The backend forwards to `brain-api` with a short-lived Brain user JWT — do not point the browser at `brain-api` directly in production.

---

## API overview

All v2 routes are mounted on `brain-api` when `PRS_V2_ENABLED=true`. The platform exposes the same paths under `/v2/` via the read proxy.

### Change-scoped

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/v2/changes` | List changes with readiness metadata |
| `GET` | `/v2/changes/{change_id}/readiness` | Current readiness payload (`schema_version: readiness.v2`) |
| `GET` | `/v2/changes/{change_id}/readiness/history` | Timeseries snapshots |
| `GET` | `/v2/changes/{change_id}/readiness/explain` | “Why this score” |
| `POST` | `/v2/changes/{change_id}/readiness/preview` | Idempotent preview recompute |
| `POST` | `/v2/changes/{change_id}/readiness/recompute` | Async recompute (202) |

`change_id` is validated with a maximum length on the API to avoid abuse.

### Project-scoped

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/v2/projects/{project_id}/readiness` | Project rollup |
| `GET` | `/v2/projects/{project_id}/readiness/timeseries` | Sprint/window trend |
| `GET` | `/v2/projects/{project_id}/readiness/changes` | Open PRs with scores |
| `GET` | `/v2/projects/{project_id}/readiness/projection` | If-merged projection (flag-gated) |

### Analytics

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/v2/readiness/timeseries` | Org-level timeseries |
| `GET` | `/v2/readiness/weights` | Active scoring weights |

### Presentation

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/v2/prs/presentation` | Multi-surface render broker (UI, PR comment, Slack, CI, MCP) |

v1 routes under `/v1/.../readiness` remain for backward compatibility; deprecated calls increment `prs_v1_deprecated_calls_total` and may return `Sunset` when `PRS_V1_SUNSET_AT` is set.

---

## Scoring and freshness

- **Weights version**: `prs_v2` (default in linker and scorer).
- **Evidence**: Snapshots track `evidence_atom_count` and `evidence_atom_ids_truncated` when the evidence set is large.
- **Recompute triggers**: Debounced linker recomputes on specific atom types (`RECOMPUTE_ATOM_TYPES`); cache TTL controlled by `BRAIN_READINESS_CACHE_TTL_S` and debounce `BRAIN_READINESS_RECOMPUTE_DEBOUNCE_S`.
- **Bands**: Adjusted for evidence sufficiency (low evidence can cap the displayed band).
- **Freshness**: Neo4j `datetime` values are coerced consistently in the scorer (see [readiness presentation stale scores](../../bugs/readiness-presentation-stale-scores.md)).

Upstream **PR analysis** tasks emit Brain facts for PR-scoped analysis so readiness aligns with real analysis output, not stale blocked rows ([persistence fix](../../bugs/pr-readiness-persistence-stale-snapshots.md)).

---

## Health checks

`GET /ready` on `brain-api` now includes:

| Check | Purpose |
|-------|---------|
| `neo4j` | Graph connectivity |
| `apoc` | APOC installed (required for scorer Cypher) |
| `redis` | Cache |
| `redpanda` | Stream metadata |
| `readiness_data` | Postgres readiness tables reachable |

Use these before enabling PRS in an environment.

---

## Configuration

- **Rollout flags**: [PRS v2 Rollout & Migration](prs-v2-rollout.md)
- **Environment variables**: [Environment Variables — PRS & Brain](../../development/environment-variables.md#prs-production-readiness-score)
- **Brain deployment**: `backend/brain/DEPLOYMENT.md` in the repository (detailed compose and smoke-test steps)

---

## Observability

Prometheus metrics (brain-api) include:

| Metric | Meaning |
|--------|---------|
| `api_prs_read_change_total` / `_latency_ms` | Change readiness reads |
| `api_prs_read_project_total` / `_latency_ms` | Project rollup reads |
| `brain_prs_explainer_run_total` / `_latency_ms` | Explainer runs |
| `brain_prs_explainer_fallback_total` | Deterministic fallback used |
| `readiness_band_total` | Band distribution by org |
| `readiness_compute_seconds` | Scorer duration |

See [Observability Developer Guide](../../development/observability.md) for instrumentation conventions.

---

## Testing

- **brain-api**: `backend/brain/api/tests/v2/`
- **linkers**: `backend/brain/linkers/tests/test_readiness_scorer_pure.py`, `test_change_edge_linker_readiness.py`
- **platform proxy**: `backend/tests/test_brain_read_proxy.py`
- **frontend**: `frontend/src/components/readiness/__tests__/`

Full commands: [Testing Guide — Brain & PRS](../../development/testing.md#brain--prs-tests).

---

## See also

- [PRS v2 Rollout & Migration](prs-v2-rollout.md)
- [Developer Release-Readiness Demo](developer-release-readiness-demo.md) — IDE constitution workflow (complementary to PRS)
- [Backend → Brain Ingestion](../../platform/backend-brain-ingestion.md)
- [Fixed bugs & troubleshooting](../../bugs/README.md)
