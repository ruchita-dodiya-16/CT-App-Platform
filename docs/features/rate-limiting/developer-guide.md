---
title: Rate Limiting
tags: [rate-limiting, redis, middleware, fastapi, configuration, ddos, abuse-prevention]
---

# Rate Limiting

Rate limiting protects the API from DDoS attacks and prevents abuse of resource-intensive endpoints. It uses Redis for distributed state, making it work correctly across multiple API instances.

## Default Limits

| Rule | Type | Pattern | Global | Per User | Window |
|------|------|---------|--------|----------|--------|
| `global_default` | global | `*` | 1000 req | 100 req | 60s |
| `assessment_limit` | prefix | `/assessment` | 50 req | 5 req | 60s |
| `mcp_limit` | prefix | `/mcp` | 100 req | 10 req | 60s |
| `auth_login_limit` | exact | `/v1/auth/login` | 20 req | 5 req | 60s |
| `admin_limit` | prefix | `/admin` | 200 req | 50 req | 60s |

**Skipped paths** (bypass rate limiting): `/health`, `/`, `/docs`, `/redoc`, `/openapi.json`, `/ws/*`

---

## Architecture

```
FastAPI Application
        │
        ▼
RateLimitMiddleware
  1. Extract user ID from JWT
  2. Find highest-priority matching rule
  3. Check endpoint limit (Redis INCR with TTL)
  4. Check per-user limit (Redis INCR with TTL)
  5. Return 429 with Retry-After, or continue
  6. Add X-RateLimit-* headers to response
        │
        ▼
Redis
  rate_limit:configs         (JSON config store, cached)
  rate_limit:counter:ep:*    (endpoint counters)
  rate_limit:counter:uep:*   (user+endpoint counters)
```

The middleware is in `backend/api/v1/middleware/rate_limit.py`. It wraps all sync Redis calls in `run_in_threadpool` to avoid blocking the FastAPI event loop.

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `RATE_LIMIT_ENABLED` | `true` | Set to `false` to disable entirely |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection URL |

### Rule Properties

| Property | Type | Required | Description |
|----------|------|----------|-------------|
| `name` | string | Yes | Unique identifier |
| `limit_type` | enum | Yes | `global`, `prefix`, `exact`, or `regex` |
| `pattern` | string | Yes | Pattern to match requests against |
| `requests_per_window` | int | Yes | Max endpoint-level requests per window |
| `window_seconds` | int | Yes | Time window in seconds |
| `user_requests_per_window` | int | No | Per-user max (null = use endpoint limit) |
| `user_window_seconds` | int | No | Per-user window (null = use endpoint window) |
| `enabled` | bool | No | Active or not (default: true) |
| `priority` | int | No | Higher = checked first (default: 0) |

### Limit Types

| Type | Description | Example Pattern |
|------|-------------|-----------------|
| `global` | All endpoints | `*` |
| `prefix` | URL path prefix | `/assessment` |
| `exact` | Exact URL path | `/v1/auth/login` |
| `regex` | Regex pattern | `^/api/v[0-9]+/.*` |

## Priority Resolution

When multiple rules match a path, the rule with the highest `priority` value applies.

**Example**: If `global_default` (priority 0) and `assessment_limit` (priority 10) both match `/assessment/run`, `assessment_limit` applies.

## Response Headers

All responses include:

| Header | Description |
|--------|-------------|
| `X-RateLimit-Limit` | Max requests in window |
| `X-RateLimit-Remaining` | Requests left |
| `X-RateLimit-Reset` | Unix timestamp when window resets |

On 429:

| Header | Description |
|--------|-------------|
| `Retry-After` | Seconds until reset |

```json
{
  "detail": "Rate limit exceeded",
  "limit": 5,
  "retry_after": 45,
  "limit_type": "user"
}
```

## Common Configuration Patterns

### Limit a Heavy Endpoint

```json
{
  "name": "compute_limit",
  "limit_type": "exact",
  "pattern": "/api/compute",
  "requests_per_window": 50,
  "window_seconds": 60,
  "user_requests_per_window": 5,
  "user_window_seconds": 60,
  "priority": 15
}
```

### Strict Auth Protection (Brute Force Prevention)

```json
{
  "name": "auth_strict",
  "limit_type": "prefix",
  "pattern": "/auth",
  "requests_per_window": 30,
  "window_seconds": 60,
  "user_requests_per_window": 10,
  "user_window_seconds": 300,
  "priority": 25
}
```

### Maintenance Mode

```json
{
  "name": "maintenance_mode",
  "limit_type": "global",
  "pattern": "*",
  "requests_per_window": 10,
  "window_seconds": 60,
  "user_requests_per_window": 2,
  "user_window_seconds": 60,
  "priority": 100,
  "enabled": true
}
```

## Best Practices

1. **Start with defaults** — built-in limits are reasonable for most use cases
2. **Specific rules override general** — use higher priority for endpoint-specific rules
3. **User limits < endpoint limits** — prevent a single user from consuming all capacity
4. **Longer windows for auth** — prevents brute force over extended periods
5. **Test in staging** — verify limits don't break legitimate use cases before production

---

---

## VCS Provider Rate Limiting

This section covers **outbound** rate limiting — governing requests the platform makes to external VCS APIs (GitHub, Azure DevOps). It is entirely separate from the inbound HTTP middleware documented above.

**File:** `backend/services/vcs_rate_limiter.py`

### Why a Separate Limiter

VCS providers (GitHub, Azure DevOps) enforce their own per-token API quotas. If the platform sends too many requests in a short window, the provider returns `429` and analysis jobs stall. The `VCSRateLimiter` prevents this by tracking each provider's quota and backing off proactively — before hitting the limit.

### Two-Layer Control

| Layer | Mechanism | Purpose |
|---|---|---|
| Concurrency cap | `asyncio.Semaphore(10)` per (provider, org_id) | Prevents burst floods regardless of remaining budget |
| Adaptive backoff | Token-bucket from response headers | Proactively sleeps when budget runs low |

### How It Works

```
VCSContentService makes a VCS API call:

  1. limiter.acquire("github", org_id=42)
       → acquire Semaphore(10)          ← at most 10 concurrent calls per org
       → _maybe_backoff()
           if remaining < 100:
             wait = max(0, reset_at − now())
             await asyncio.sleep(wait or 0.5)   ← sleep until window resets

  2. VCS API call executes

  3. limiter.update_from_headers("github", 42, response.headers)
       reads X-RateLimit-Remaining  → state.remaining
       reads X-RateLimit-Reset      → state.reset_at
       reads X-RateLimit-Limit      → state.limit
       writes to Redis vcs:ratelimit:github:42 (TTL 3600 s)

  4. Semaphore released
```

### Configuration Constants

| Constant | Value | Description |
|---|---|---|
| `MAX_CONCURRENT_PER_ORG` | `10` | Max concurrent VCS API calls per (provider, org_id) |
| `BACKOFF_THRESHOLD` | `100` | Trigger adaptive sleep when `remaining` drops below this |
| Redis TTL | `3600` s | How long rate-limit state is preserved in Redis |

### Redis State

Rate-limit state is persisted to Redis at key `vcs:ratelimit:{provider}:{org_id}` (TTL 3600 s). This ensures all Celery workers share the same budget for a given org — preventing two workers from each assuming a full quota and together doubling actual API usage.

On Redis failure the limiter continues with in-memory state (fail-open). Logs at `DEBUG` only.

### Org Isolation

Each `(provider, org_id)` pair has its own independent semaphore and state. Org A exhausting its GitHub budget does not affect Org B.

### Usage Pattern

```python
from services.vcs_rate_limiter import get_rate_limiter

limiter = get_rate_limiter()

async with limiter.acquire("github", org_id=42):
    response = await httpx_client.get(url, headers=auth_headers)
    limiter.update_from_headers("github", 42, response.headers)
    # process response.json()
```

The `VCSContentService` uses this pattern for every tree fetch, file read, and batch read. You should follow the same pattern if calling VCS plugin methods directly.

### Interaction with the Cache

Because `VCSContentService` caches tree indexes and file blobs in Redis (2-hour TTL), the vast majority of file reads during an analysis run cost **zero API calls**. The rate limiter is primarily exercised at analysis start (tree fetch, ~1 call per repo) and for any file that has not been cached yet during the 2-hour window.

### Tests

| Test file | Tests | What is covered |
|---|---|---|
| `test_vcs_rate_limiter.py` | 22 | Token bucket, header parsing, adaptive backoff, concurrency semaphore, Redis fallback |
| `test_rate_limit_resilience.py` | 25 | Multi-org isolation, concurrent access, Redis persistence across workers |

For a full end-to-end view see [Zero-Clone VCS Gateway](../project-analysis/zero-clone-vcs-gateway.md).

---

## See Also

- [Rate Limiting Overview](overview.md)
- [Rate Limiting API](api.md)
- [Zero-Clone VCS Gateway](../project-analysis/zero-clone-vcs-gateway.md)
