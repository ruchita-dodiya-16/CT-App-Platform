---
title: Bug Fixes & Known Issues
tags: [bugs, troubleshooting, brain, prs, migrations]
---

# Bug Fixes & Known Issues

Structured records for defects fixed between **2026-05-21** and **2026-05-25** (commits by `yashshah-ct`), plus debugging workflows and prevention notes.

Use this index when onboarding, triaging production issues, or validating a fresh Brain stack.

---

## Changelog summary

| Date (approx.) | Area | Summary |
|----------------|------|---------|
| 2026-05-22 | Postgres migrations | `init_stack.sh` surfaces real `psql` errors instead of swallowing them |
| 2026-05-22 | `0004_readiness.sql` | `mv_readiness_by_author` skipped when `change_authors` table absent |
| 2026-05-22 | `0005_readiness_v2.sql` | Immutable `prs_truncate_to_second()` for idempotency index |
| 2026-05-23 | Platform proxy | `/v2` Brain read proxy + user JWT minting |
| 2026-05-23 | Ingest | JWT secret alias fix; change ID relay; enqueue failures raised |
| 2026-05-23 | Frontend | Same-origin API default; PRS flags + no `env.js` cache |
| 2026-05-24 | Readiness UI | Presentation/scoring freshness; Neo4j datetime coercion |
| 2026-05-24 | Linker | PR readiness persistence; Brain facts from PR analysis |
| 2026-05-24 | Analysis | Baseline-analysis safety net in meta orchestrator |

---

## Fixed bugs (detailed)

| Doc | Symptom | Root cause (short) |
|-----|---------|-------------------|
| [init-stack-migration-errors](init-stack-migration-errors.md) | Stack “works” but no readiness tables | Migration failures hidden by `/dev/null` |
| [readiness-mv-change-authors](readiness-mv-change-authors.md) | Entire `0003` migration rolls back | MV referenced `change_authors` before extractor created it |
| [prs-idempotency-immutable-index](prs-idempotency-immutable-index.md) | `0004` fails on unique index | `date_trunc` is STABLE, not IMMUTABLE |
| [brain-ingest-jwt-secret-mismatch](brain-ingest-jwt-secret-mismatch.md) | All ingest returns 401 | Backend and brain-api used different JWT secret env names |
| [readiness-presentation-stale-scores](readiness-presentation-stale-scores.md) | “Why this score” wrong or empty | Stale `reason.component`, partial cache payload, datetime bug |
| [pr-readiness-persistence-stale-snapshots](pr-readiness-persistence-stale-snapshots.md) | Scores stuck on old blocked state | Linker saved stale blocked rows; missing PR-scoped facts |
| [frontend-prs-runtime-config](frontend-prs-runtime-config.md) | PRS tab missing or wrong API host | SPA cache / flags / `VITE_API_BASE_URL` |

---

## Common failure scenarios

| Scenario | First doc to open |
|----------|-------------------|
| `init_stack.sh` warns on `0003` or `0004` | [init-stack-migration-errors](init-stack-migration-errors.md) |
| `/ready` shows `readiness_data: fail` | [readiness-mv-change-authors](readiness-mv-change-authors.md) + re-run init |
| Ingest 401 with valid HMAC | [brain-ingest-jwt-secret-mismatch](brain-ingest-jwt-secret-mismatch.md) |
| UI 404 on `/api/v2/...` | [frontend-prs-runtime-config](frontend-prs-runtime-config.md) + [PRS rollout](../features/governance/prs-v2-rollout.md) |
| Explain drawer 500 or stale text | [readiness-presentation-stale-scores](readiness-presentation-stale-scores.md) |

---

## Debugging workflow

1. **Brain process health**: `curl -s http://localhost:18080/health` and `/ready` (APOC, readiness_data).
2. **Migrations**: Re-run `bash backend/brain/tools/init_stack.sh`; read `/tmp/pg_*.log` tails on failure.
3. **Ingest path**: Backend logs for `brain_outbox`; brain-api ingest 401/403 → JWT/HMAC docs above.
4. **Read path**: Platform `/api/v2/...` with user token; compare to direct brain-api with dev JWT.
5. **Linker**: brain-linker logs; trigger recompute `POST .../readiness/recompute`.
6. **Metrics**: `readiness_band_total`, `brain_prs_explainer_fallback_total` on brain-api Prometheus scrape.

---

## Prevention

- Always run `init_stack.sh` after pulling Brain SQL migrations; treat **warnings** as failures until explained.
- Keep **`BRAIN_INGEST_JWT_HS256_SECRET`** (or `_CURRENT`) identical on backend and brain-api.
- Keep **`BRAIN_JWT_SECRET`** aligned with **`BRAIN_API_USER_JWT_SECRET`** for the read proxy.
- Do not enable **`PRS_LLM_EXPLAIN_ENABLED`** without provider and model.
- Restart frontend after flag changes; do not rely on cached `env.js` (nginx `no-cache` on runtime env).

---

## See also

- [Operations Troubleshooting](../operations/troubleshooting.md)
- [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md)
- [PRS v2 Rollout](../features/governance/prs-v2-rollout.md)
