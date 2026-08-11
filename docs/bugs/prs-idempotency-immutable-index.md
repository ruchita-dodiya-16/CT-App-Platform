---
title: "Bug: PRS idempotency index required IMMUTABLE date_trunc"
tags: [bugs, brain, postgres, prs, migrations]
---

# PRS idempotency index required IMMUTABLE date_trunc

**Fixed in**: `e384d89` (2026-05-22)  
**Component**: `backend/brain/infra/postgres/migrations/0005_readiness_v2.sql`

---

## Symptom

Migration `0005_readiness_v2.sql` failed with:

```text
functions in index expression must be marked IMMUTABLE
```

The unique idempotency index on `prs_internal_decision_signals` did not create.

---

## Root cause

PostgreSQL classifies `date_trunc(text, timestamptz)` as **STABLE** (timezone edge cases). Index expressions require **IMMUTABLE** functions.

---

## Fix

- Added SQL function `prs_truncate_to_second(timestamptz)` marked `IMMUTABLE`.
- Index uses the wrapper instead of raw `date_trunc`.
- Second-level truncation is deterministic for all `TIMESTAMPTZ` inputs.

---

## Troubleshooting

```bash
docker exec postgres-brain psql -U brain -d brain -c "\df prs_truncate_to_second"
docker exec postgres-brain psql -U brain -d brain -c "\d prs_internal_decision_signals"
```

Re-apply migration via [init_stack workflow](init-stack-migration-errors.md).

---

## Prevention

- Any new expression indexes on timestamps in Brain SQL should use the same wrapper or an equivalent immutable helper.

---

## Related

- [init-stack-migration-errors](init-stack-migration-errors.md)
