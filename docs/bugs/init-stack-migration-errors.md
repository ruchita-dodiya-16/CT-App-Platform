---
title: "Bug: init_stack.sh hid Postgres migration failures"
tags: [bugs, brain, postgres, migrations, init_stack]
---

# init_stack.sh hid Postgres migration failures

**Fixed in**: `1f29cc3` (2026-05-22)  
**Component**: `backend/brain/tools/init_stack.sh`

---

## Symptom

- `bash backend/brain/tools/init_stack.sh` completed with only a generic “had warnings” message.
- `readiness_timeseries` and related tables were missing.
- Downstream: PRS endpoints empty, `/ready` `readiness_data` check failed.

---

## Root cause

The migration loop redirected **both stdout and stderr to `/dev/null`**. Real `psql` failures (cross-database references, missing tables, syntax errors) were indistinguishable from benign re-runs of `CREATE ... IF NOT EXISTS`.

---

## Fix

- Each migration writes a per-file log on the host: `/tmp/pg_<migration>.log`.
- On failure, the last **5 lines** of `psql` output are printed in the init script summary.

---

## Troubleshooting

```bash
bash backend/brain/tools/init_stack.sh
# If a migration warns FAILED:
cat /tmp/pg_0004_readiness.log
cat /tmp/pg_0005_readiness_v2.log
```

```bash
# Manual apply inside container
docker exec -i postgres-brain psql -U brain -d brain -v ON_ERROR_STOP=1 \
  < backend/brain/infra/postgres/migrations/0005_readiness_v2.sql
```

---

## Prevention

- Treat any `FAILED` line from `init_stack.sh` as blocking — do not start PRS validation until migrations are green.
- After fixing SQL or ordering issues, re-run the full init script (idempotent).

---

## Related

- [readiness-mv-change-authors](readiness-mv-change-authors.md)
- [prs-idempotency-immutable-index](prs-idempotency-immutable-index.md)
