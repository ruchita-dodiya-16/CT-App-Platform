# Security — Rate Limiting, Penetration Testing & Compliance

## Overview

This document describes the platform's security hardening measures introduced during the May 2026 security sprint, including the per-identity rate limiting architecture, results of the basic penetration test, and ongoing compliance posture.

---

## Rate Limiting Architecture

### Design Principle: Per-Identity, Not Per-Endpoint

The rate limiter enforces limits **per identity**, not per shared endpoint bucket. This means a user flooding an endpoint from one IP address or account does **not** affect any other user or network.

| Request type | Limiting key | Enforced by |
|---|---|---|
| Authenticated | `user_id × endpoint` | JWT extracted from `Authorization: Bearer` |
| Unauthenticated | `client_ip × endpoint` | `X-Forwarded-For` (set by nginx proxy) then `X-Real-IP` |
| DDoS circuit-breaker | Shared endpoint bucket | High threshold (50× per-identity limit) — only blocks total floods |

### Why This Matters

Previous implementations used a **shared endpoint counter** that was incremented by every request regardless of who sent it. This meant:
- A single attacker flooding the login endpoint would block all other users from logging in.
- Distributed scanners from different IPs each contributing a few requests could accidentally trigger the shared limit for legitimate users.

The new design ensures **isolation between identities**. A blocked attacker has zero impact on any legitimate user.

### Fail-Open Behaviour

If Redis is unavailable, the middleware **allows all requests** (fail-open). This prevents a Redis outage from taking down the API. Monitor Redis health and set up alerts accordingly.

### Rate Limit Rules

Rules are stored in Redis and merged with `DEFAULT_CONFIGS` on every startup. Structural fields (`pattern`, `priority`, `limit_type`) are always refreshed from code; admin-tuned limits are preserved for custom (non-default) rules.

| Rule | Pattern | Per-identity limit | DDoS circuit-breaker |
|---|---|---|---|
| `auth_login_limit` | `/v1/auth/login` (exact) | 20 req/min | 1000 req/min |
| `auth_signup_limit` | `/v1/auth/signup` (exact) | 15 req/min | 750 req/min |
| `auth_oauth_limit` | `/v1/auth/oauth` (prefix) | 10 req/min | 500 req/min |
| `sso_discover_limit` | `/v1/auth/sso` (prefix) | 5 req/min | 250 req/min |
| `plugin_connect_limit` | `/v1/plugins/*/connect` (regex) | 5 req/min | 250 req/min |
| `plugin_webhook_limit` | `/v1/plugins/*/webhooks` (regex) | circuit-breaker only | 500 req/min |
| `ide_setup_poll_limit` | `/v1/plugins/*/setup/poll` (regex) | circuit-breaker only | 300 req/min |
| `plugins_general_limit` | `/v1/plugins` (prefix) | 60 req/min | 3000 req/min |
| `governance_analyze_limit` | `/v1/governance/policies/analyze` (exact) | 100 req/min | 5000 req/min |
| `governance_general_limit` | `/v1/governance` (prefix) | 50 req/min | 2500 req/min |
| `organizations_limit` | `/v1/organizations` (prefix) | 60 req/min | 3000 req/min |
| `global_default` | `*` (global fallback) | 100 req/min | 5000 req/min |

### Response Headers

Every rate-limited response includes standard headers:

```
X-RateLimit-Limit: 20
X-RateLimit-Remaining: 14
X-RateLimit-Reset: 1778267940
Retry-After: 39        (only on 429)
```

### Config Persistence & Deployment Safety

Rate limit configs are stored in Redis (`rate_limit:configs`). On every container start, `startup_sync()` is called which:

1. Loads existing configs from Redis
2. Merges `DEFAULT_CONFIGS` (full refresh — applies new limits, patterns, priorities)
3. Saves the merged result back to Redis
4. Cleans up legacy counter keys from previous key formats (they expire within 60 s naturally)

This means:
- **Restart without data loss**: Postgres data and Redis rate counters (ephemeral, ≤60 s TTL) survive container restarts because Redis uses `appendonly yes` with a bind-mount volume (`./volumes/redis`).
- **Deploy with config updates**: New `DEFAULT_CONFIGS` values automatically propagate to every environment (dev, staging, production) on the next container start — no manual Redis edits needed.
- **No stale configs**: Structural fields (matching patterns, priorities) are always refreshed. Old patterns that would silently bypass rules are overwritten.
- **Custom admin rules preserved**: Non-default rules (created via the admin API) are kept unchanged across deploys.

---

## Security Headers

The nginx reverse proxy sets the following security headers on all responses:

| Header | Value | Protection |
|---|---|---|
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains; preload` | Enforces HTTPS, prevents SSL stripping |
| `X-Content-Type-Options` | `nosniff` | Prevents MIME-type sniffing attacks |
| `X-Frame-Options` | `SAMEORIGIN` | Prevents clickjacking |
| `X-XSS-Protection` | `1; mode=block` | Legacy XSS filter for older browsers |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Controls referrer info leakage |
| `Server` | `nginx` (version hidden) | Hides server version from attackers |

---

## Basic Penetration Test Results

**Date:** 2026-05-09
**Target:** `https://localhost` (production-equivalent stack via Docker Compose)
**Conducted by:** Automated pentest script (`scripts/pentest_basic.py`)
**Total tests:** 48
**Result:** ✅ 48/48 PASSED — **100% compliance score**

### Test Categories

| Category | Tests | Result |
|---|---|---|
| Rate Limiting | 5 | ✅ All passed |
| Auth Enforcement | 7 | ✅ All passed |
| Error Sanitization | 4 | ✅ All passed |
| Security Headers | 6 | ✅ All passed |
| SQL Injection Probes | 5 | ✅ All passed |
| Header Injection Probes | 3 | ✅ All passed |
| IDOR / Forced Browsing | 7 | ✅ All passed |
| HTTP Method Enforcement | 3 | ✅ All passed |
| DoS / Payload Size | 2 | ✅ All passed |
| Rate Limit Headers | 6 | ✅ All passed |

### What Was Tested

**Rate Limiting**
- Login endpoint flooded with 25 requests from same IP — 429 triggered at request 21 ✅
- Signup endpoint flooded — 429 triggered at request 16 ✅
- General API flooded with 120 requests — 429 triggered at request 101 ✅
- `X-RateLimit-Limit/Remaining/Reset` headers present on all responses ✅
- `Retry-After` header on 429 responses ✅

**Authentication Enforcement**
- Unauthenticated access to `/v1/organizations`, `/v1/governance/policies`, `/v1/auth/me`, `/v1/admin/rate-limits` → 403/429 ✅
- Invalid JWT (`HS256`, wrong secret) → 401 ✅
- Empty `Bearer ` token → 403 ✅
- `Bearer null` token → 401 ✅

**Error Sanitization**
- Login with wrong credentials returns `{"detail":"Invalid email or password"}` — no internal details ✅
- 403 responses do NOT expose RBAC resource:action strings (e.g., `plugins:disconnect`) ✅
- Non-existent endpoints return clean 404 — no stack traces ✅
- Malformed JSON body returns 422 validation error — no server internals ✅

**SQL Injection**
All 5 SQLi payloads rejected with 422 (Pydantic email validation) or 429 (rate-limited). No auth bypass, no DB error messages leaked ✅

**Header Injection**
- `Host` header injection not reflected in responses ✅
- `X-Forwarded-For` accepted without crashing ✅
- CRLF injection in email field rejected by Pydantic validation ✅

**IDOR / Forced Browsing**
All 7 direct object reference probes returned 403/404 — no unauthenticated data exposure ✅

**HTTP Methods**
- `TRACE` → 405 ✅
- `DELETE`, `PUT` on login endpoint → 405/429 ✅

### Unit Test Coverage

| Test suite | Tests | Result |
|---|---|---|
| `test_rate_limit_service.py` | 17 | ✅ All passed |
| `test_rate_limit_service_extended.py` | 18 | ✅ All passed |
| `test_rate_limit_and_chat.py` | 26 | ✅ All passed |
| `test_rbac_permissions.py` | 35 | ✅ All passed |
| **Total** | **96** | **✅ 96/96** |

---

## Zero-Clone Code Handling

As of May 2026, the platform no longer clones customer repositories to disk. All source code is retrieved on-demand from VCS provider APIs and cached ephemerally in Redis.

### What This Means

| Property | Detail |
|---|---|
| **No code at rest** | Customer source files are never written to any Docker volume or host filesystem |
| **Ephemeral cache only** | File blobs exist in Redis with a 2-hour TTL; they expire automatically |
| **No code in backups** | pgdata and backenddata volumes contain only analysis *findings* and metadata, never source files |
| **Org isolation** | Redis cache keys are scoped to `{org_id}:{repo}:{sha}` — no cross-org data leakage |

### How It Works

Every file read during analysis passes through `VCSContentService` → `VCSRateLimiter` → VCS Plugin → VCS API. Results are stored in Redis (`vcs:file:…`, TTL 2 h) and served from cache on subsequent reads within the same analysis run. Deprecated `github_cloning.py` stubs remain on-disk for rollback safety but emit `DeprecationWarning` on every call and are not invoked by any production code path.

### Compliance Implications

| Framework | How zero-clone helps |
|---|---|
| **SOC 2 Type II** | Reduced data-retention scope: no customer code in the data store, reducing the audit boundary |
| **GDPR** | No copy of potentially personal source data (developer names in commits, embedded PII in code) persisted beyond the ephemeral Redis TTL (~2 h); code is not included in database backups |
| **ISO 27001** | Reduced attack surface: even a full storage breach exposes only analysis findings, not source code |
| **HIPAA** | No PHI-adjacent source code (medical record handlers, PHI field definitions) ever written to a worker disk |

### What IS Retained

The following is still stored in PostgreSQL and subject to normal data-retention policies:

- Analysis artifacts: `threat_model.json`, `architecture.mermaid`, `validated_deduplicated_threat_model.json` — these contain *security findings*, not source code.
- Metadata: repo names, commit SHAs, analysis run IDs, project configurations.

For full technical details see [Zero-Clone VCS Gateway](../features/project-analysis/zero-clone-vcs-gateway.md).

---

## OWASP Top 10 Compliance Mapping

| OWASP Risk | Control | Status |
|---|---|---|
| A01 Broken Access Control | RBAC middleware on all routes, IDOR protection | ✅ |
| A02 Cryptographic Failures | HTTPS/HSTS enforced, JWT HS256 with secret rotation | ✅ |
| A03 Injection | Pydantic input validation, SQLAlchemy ORM (parameterised) | ✅ |
| A04 Insecure Design | Per-identity rate limiting, DDoS circuit-breaker | ✅ |
| A05 Security Misconfiguration | Security headers (HSTS, X-Frame, X-Content, X-XSS, Referrer) | ✅ |
| A06 Vulnerable Components | Dependency audit via SCA pipeline | ✅ |
| A07 Auth Failures | Brute-force protection (20 req/min/IP on login) | ✅ |
| A08 Software Integrity | GitHub Actions CI/CD pipeline with signed artefacts | ✅ |
| A09 Logging & Monitoring | Structured JSON logging, OpenTelemetry tracing, Logfire | ✅ |
| A10 SSRF | Backend HTTP clients validate target URLs | ✅ |

---

## Re-running the Pentest

```bash
# From the platform root
python3 scripts/pentest_basic.py
```

The script requires the full Docker Compose stack to be running (`docker compose up -d`). It uses self-signed TLS without certificate verification — suitable for local and staging testing only.

For production pentesting, engage an external security firm with credentials to also test authenticated flows (IDOR with real JWTs, role escalation, cross-org access).

---

## Operational Notes

### Resetting Rate Limits Manually

```bash
# Reset all counters (admin only — use during incidents)
docker compose exec redis redis-cli --scan --pattern "rate_limit:counter:*" | xargs redis-cli del

# Reset a specific user's limits
docker compose exec backend python3 -c "
from services.rate_limit_service import RateLimitService
RateLimitService.reset_user_limits(user_id=<ID>)
"
```

### Updating Rate Limit Rules

Rules can be updated via the admin API at `GET/POST/PATCH /v1/admin/rate-limits` (requires `admin` role). Changes take effect immediately in Redis and are picked up by all running workers within 5 minutes (config cache TTL).

Rules updated via the API are **preserved** across deploys. To reset a rule to its default, delete it via the API and it will be re-seeded from `DEFAULT_CONFIGS` on next startup.

### Docker Restart Behaviour

| What restarts | Rate counters | Rate configs | User data (Postgres) |
|---|---|---|---|
| `docker compose up -d backend` | Unaffected (in Redis) | Synced from DEFAULT_CONFIGS | Unaffected |
| `docker compose down && up` | Unaffected (Redis volume persists) | Synced from DEFAULT_CONFIGS | Unaffected |
| `docker compose down -v` | **Cleared** (volumes removed) | Re-seeded from DEFAULT_CONFIGS | **Cleared** (⚠️ data loss) |

> **Never run `docker compose down -v` in production.**
> Use `docker compose down` (without `-v`) to preserve volumes.
