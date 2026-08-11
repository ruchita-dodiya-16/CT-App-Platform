---
title: Security
tags: [security, pii, encryption, production-hardening, webhook, celery, redis, rbac]
---

# Security

Platform-wide measures that protect sensitive data, prevent abuse, and ensure production reliability.

| Area | Mechanism |
|------|-----------|
| **PII masking** | Governance trace payloads are automatically masked before storage |
| **Credential encryption** | All integration credentials stored encrypted using `ENCRYPTION_KEY` |
| **RBAC** | Every API endpoint enforces org-scoped role and permission checks |
| **Rate limiting** | Redis-backed per-user and global rate limits on all endpoints |
| **Webhook signature verification** | GitHub webhooks verified with HMAC-SHA256 |
| **Webhook deduplication** | Duplicate events rejected within 1-hour rolling window |
| **Distributed locking** | Celery tasks use Redis locks to prevent concurrent duplicate executions |
| **DB isolation** | `SELECT ... FOR UPDATE` on critical write paths prevents phantom reads |
| **Trace buffer safety** | Redis traces flushed with `LRANGE`+`LTRIM` to prevent data loss |
| **Governance auto-create** | Every org gets a governance config — no "bypass" state |

---

## PII Masking

Governance trace payloads are automatically masked before being stored in `agent_traces`. The masking service (`services/governance/masking.py`) applies regex patterns to scrub:

- Email addresses
- API keys, tokens, and passwords (common patterns: `sk-`, `Bearer `, `password=`)
- Credit card numbers
- Phone numbers

Masking is controlled per-org by `governance_configs.masking_enabled`. It is enabled by default.

When masking is active, `agent_traces.payload` stores the masked version only — the original payload is never written to the database.

## Credential Encryption

All integration credentials (OAuth tokens, API keys, bot tokens) stored in `integration_configs` are encrypted using `ENCRYPTION_KEY` (AES-256-GCM).

```python
# In core/config.py
ENCRYPTION_KEY: str  # 32-byte hex string
```

Generate a secure key:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Decryption happens in memory only — `get_stored_token(org_id)` decrypts on the fly. The Redis cache stores **decrypted** tokens temporarily (planned improvement: cache encrypted tokens, decrypt at use).

**Critical**: If `ENCRYPTION_KEY` changes, all stored credentials become unreadable. Do not rotate this key without migrating credentials first.

## Webhook Security

### Signature Verification

GitHub webhook signature verification (`X-Hub-Signature-256`) is strictly enforced when `GITHUB_WEBHOOK_SECRET` is set:
- Missing header → HTTP 401
- Invalid signature → HTTP 401
- No secret configured → verification skipped

Other providers use their own signing mechanisms (Slack: `SLACK_SIGNING_SECRET`, Azure DevOps: service hook secrets).

### Deduplication

Incoming webhooks are deduplicated within a 1-hour rolling window using `webhook_events.payload_hash` (SHA-256 of the raw payload):

```sql
-- Partial unique index (from migration 010_production_hardening.py)
CREATE UNIQUE INDEX webhook_dedup
  ON webhook_events (org_id, source, payload_hash)
  WHERE created_at > NOW() - INTERVAL '1 hour';
```

Duplicate deliveries (e.g. provider retries after timeout) are silently dropped with HTTP 200.

## Production Hardening

The following reliability and security improvements were applied in the production hardening phase (migration `010_production_hardening.py`):

| Area | Change |
|------|--------|
| **Race conditions** | `run_pr_analysis_pipeline` and `run_baseline_analysis` use a Redis distributed lock (`redis_lock`) to prevent duplicate concurrent executions |
| **Webhook deduplication** | `payload_hash` partial unique index on `webhook_events` |
| **Webhook signature** | GitHub signature verification strictly enforced; missing headers return 401 |
| **Celery retries** | `process_webhook_event`, `run_pr_analysis_pipeline`, `run_baseline_analysis` have `bind=True`, `max_retries`, `default_retry_delay` |
| **DB locking** | `ThreatModelService` uses `SELECT ... FOR UPDATE` on critical write paths |
| **Trace buffer safety** | `flush_trace_buffer` uses `LRANGE` then `LTRIM` instead of `LPOP` — traces are never lost on DB commit failure |
| **Rate limit middleware** | `RateLimitMiddleware` wraps sync Redis calls in `run_in_threadpool` — avoids blocking the event loop |
| **Governance auto-create** | `GovernanceConfig` is auto-created on new org connect — no bypass mode |
| **Redis pool shutdown** | `close_async_pool()` called during FastAPI shutdown for clean drain |

## JWT Security

- Signed with `HS256` using `JWT_SECRET`
- Default expiry: 30 days (`JWT_EXPIRES_MIN=43200`)
- Stored in browser `localStorage` (no HttpOnly cookie — intentional for SPA use)
- No token blacklisting — rotating `JWT_SECRET` invalidates all existing sessions

Generate a secure JWT secret:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Session Secret

`SESSION_SECRET` is used for server-side session signing (OAuth flow state). It is distinct from `JWT_SECRET`. Rotating it invalidates in-progress OAuth flows — any user mid-login will need to restart.

## Blocklist Pattern Safety

The admin blocklist accepts user-provided regex patterns. Patterns are validated before storage:
- Maximum length: 200 characters
- Catastrophic backtracking detection: patterns with unsafe lookaheads/backreferences are rejected
- Validation happens at `PATCH /v1/governance/config` time

## See Also

- [Security Overview](overview.md)
- [Rate Limiting](../rate-limiting/overview.md)
- [Authentication — JWT and RBAC](../authentication/developer-guide.md)
- [Governance — blocklist](../governance/developer-guide.md)
- [Deployment — production setup](../../operations/deployment.md)
