---
title: Rate Limiting — API Reference
tags: [rate-limiting, api, admin, redis]
---

# Rate Limiting — API Reference

Base path: `/admin/rate-limits`

All endpoints require `admin:read` or `admin:write` permission.

---

## List All Rate Limits

```http
GET /admin/rate-limits
Authorization: Bearer <token>
```

**Response:**
```json
{
  "rate_limits": [
    {
      "id": 1,
      "name": "global_default",
      "limit_type": "global",
      "pattern": "*",
      "requests_per_window": 1000,
      "window_seconds": 60,
      "user_requests_per_window": 100,
      "user_window_seconds": 60,
      "enabled": true,
      "priority": 0,
      "description": "Global default rate limit"
    }
  ]
}
```

## Get Specific Rate Limit

```http
GET /admin/rate-limits/{name}
Authorization: Bearer <token>
```

## Create Rate Limit

```http
POST /admin/rate-limits
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "heavy_endpoint_limit",
  "limit_type": "exact",
  "pattern": "/v1/heavy-operation",
  "requests_per_window": 10,
  "window_seconds": 60,
  "user_requests_per_window": 2,
  "user_window_seconds": 60,
  "enabled": true,
  "priority": 20,
  "description": "Strict limit for resource-intensive endpoint"
}
```

## Update Rate Limit

```http
PUT /admin/rate-limits/{name}
Authorization: Bearer <token>
Content-Type: application/json

{
  "requests_per_window": 20,
  "user_requests_per_window": 5
}
```

## Delete Rate Limit

```http
DELETE /admin/rate-limits/{name}
Authorization: Bearer <token>
```

## View Usage Statistics

```http
GET /admin/rate-limits/stats/usage
Authorization: Bearer <token>
```

**Response:**
```json
{
  "counters": [
    { "key": "rate_limit:counter:ep:/v1/auth/login", "count": 142 }
  ]
}
```

## Reset Rate Limits

### Reset for a Specific User

```http
POST /admin/rate-limits/reset/user/{user_id}
Authorization: Bearer <token>
```

### Reset All Counters

```http
POST /admin/rate-limits/reset/all
Authorization: Bearer <token>
```

## Invalidate Config Cache

```http
POST /admin/rate-limits/cache/invalidate
Authorization: Bearer <token>
```

Use after updating rules to force the middleware to reload from Redis immediately (rather than waiting for the cache TTL).

---

## See Also

- [Rate Limiting Overview](overview.md)
- [Rate Limiting Developer Guide](developer-guide.md)
