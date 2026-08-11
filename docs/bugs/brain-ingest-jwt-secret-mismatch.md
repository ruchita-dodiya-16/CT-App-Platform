---
title: "Bug: Brain ingest 401 from JWT secret env name mismatch"
tags: [bugs, brain, ingest, jwt, authentication]
---

# Brain ingest 401 from JWT secret env name mismatch

**Fixed in**: `4c51d54` (2026-05-23)  
**Components**: `backend/core/config.py`, `backend/brain/api/brain_api/config.py`

---

## Symptom

- `brain_outbox_events` stuck retrying or dead-lettered.
- `brain-api` ingest endpoint returns **401** despite `BRAIN_INGEST_ENABLED=true`.
- HMAC verification passes; JWT validation fails.

---

## Root cause

The platform backend signed service JWTs with `BRAIN_INGEST_JWT_HS256_SECRET` (no suffix). `brain-api` historically read only `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT` / `_NEXT`. When only the no-suffix variable was set in `.env`, brain-api fell back to its **dev default** secret while the backend signed with the operator’s value.

---

## Fix

Both sides now accept **either** name via `AliasChoices` / fallback:

- Backend: `BRAIN_INGEST_JWT_HS256_SECRET` **or** `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT`
- Brain-api: `_CURRENT` **or** `BRAIN_INGEST_JWT_HS256_SECRET`

Warnings are logged when default dev secrets are in use.

---

## Troubleshooting

```bash
# Same value on backend and brain-api containers
docker compose exec backend printenv BRAIN_INGEST_JWT_HS256_SECRET
docker compose exec brain-api printenv BRAIN_INGEST_JWT_HS256_SECRET_CURRENT
```

Test ingest (dev):

```bash
# Backend outbox metrics / logs
docker compose logs backend 2>&1 | grep -i brain_outbox
docker compose logs brain-api 2>&1 | grep -i ingest
```

---

## Prevention

- Set one canonical secret in `.env` and `.env.brain` (same string).
- Prefer `_CURRENT` / `_NEXT` rotation pair in production.
- See [Backend → Brain Ingestion](../platform/backend-brain-ingestion.md).

---

## Related

- [init-stack-migration-errors](init-stack-migration-errors.md) — unrelated but often confused when stack is half-initialized
