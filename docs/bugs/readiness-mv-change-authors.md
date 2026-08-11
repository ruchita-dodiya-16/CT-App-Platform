---
title: "Bug: mv_readiness_by_author blocked 0003 migration"
tags: [bugs, brain, postgres, readiness, migrations]
---

# mv_readiness_by_author blocked readiness migration

**Fixed in**: `2714d76` (2026-05-22)  
**Component**: `backend/brain/infra/postgres/migrations/0004_readiness.sql`

---

## Symptom

- Migration `0004_readiness.sql` rolled back entirely (`ON_ERROR_STOP`).
- No `readiness_timeseries` table on fresh `postgres-brain` installs.
- Error referenced missing relation `change_authors`.

---

## Root cause

The materialized view `mv_readiness_by_author` joined `readiness_timeseries` to `change_authors`. That table is created and populated by a **Brain extractor**, which may not exist on a brand-new database. Same class of issue as earlier cross-DB references: PostgreSQL cannot resolve a table that does not exist yet.

---

## Fix

- MV creation wrapped in a `DO` block: if `change_authors` is absent, emit `RAISE NOTICE` and skip.
- `CREATE MATERIALIZED VIEW IF NOT EXISTS` remains idempotent when re-run after the extractor has run.

---

## Troubleshooting

```bash
docker exec postgres-brain psql -U brain -d brain -c "\dt change_authors"
docker exec postgres-brain psql -U brain -d brain -c "\d readiness_timeseries"
```

If `change_authors` exists but MV does not:

```bash
bash backend/brain/tools/init_stack.sh
```

---

## Prevention

- Order: platform up → extractors process events → re-run init for optional MVs.
- Do not hand-edit migration files to reference tables owned by other services without guards.

---

## Related

- [init-stack-migration-errors](init-stack-migration-errors.md)
