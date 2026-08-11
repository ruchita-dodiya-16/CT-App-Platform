---
title: Governance — API Reference
tags: [governance, api, rest, policy, trace, analyze, config]
---

# Governance — API Reference

Base path: `/v1/governance/`

All endpoints require a valid JWT (`Authorization: Bearer <token>`) and org membership. Policy write operations require the `governance:write` permission.

---

## Governance Config

### Get Governance Config

```http
GET /v1/governance/config
Authorization: Bearer <token>
```

Returns the organization's current governance configuration.

**Response:**
```json
{
  "org_id": 7,
  "default_mode": "monitor",
  "fail_open": true,
  "masking_enabled": true,
  "admin_blocklist": [
    "rm\\s+-rf",
    { "pattern": "eval\\(", "message": "eval() is prohibited" }
  ]
}
```

### Update Governance Config

```http
PATCH /v1/governance/config
Authorization: Bearer <token>
Content-Type: application/json

{
  "default_mode": "enforce",
  "fail_open": true,
  "masking_enabled": true,
  "admin_blocklist": [
    "rm\\s+-rf",
    "curl.*\\|.*sh"
  ]
}
```

**Requires**: `governance:write` permission.

---

## Policies

### List Policies

```http
GET /v1/governance/policies
Authorization: Bearer <token>
```

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `is_active` | boolean | Filter by active/inactive |
| `page` | int | Page number (default 1) |
| `page_size` | int | Results per page (default 20, max 100) |

### Get Policy

```http
GET /v1/governance/policies/{policy_id}
Authorization: Bearer <token>
```

### Create Policy

```http
POST /v1/governance/policies
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "No Secret Logging",
  "description": "Prevent logging of API keys, passwords, or tokens",
  "rules": [
    {
      "id": "no-secret-logging",
      "name": "No Secret Logging",
      "severity": "high",
      "categories": ["secrets", "logging"],
      "description": "Do not log API keys, passwords, or tokens"
    }
  ],
  "mode": "enforce",
  "priority": 10,
  "is_active": true
}
```

**Requires**: `governance:write` permission.

### Update Policy

```http
PATCH /v1/governance/policies/{policy_id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "is_active": false
}
```

### Delete Policy

```http
DELETE /v1/governance/policies/{policy_id}
Authorization: Bearer <token>
```

**Requires**: `governance:delete` permission.

---

## Policy Analysis (Governance Engine)

### Analyze Event

The primary endpoint called by the MCP Gateway on every hook event.

```http
POST /v1/governance/policies/analyze
Authorization: Bearer <token>
Content-Type: application/json

{
  "event_type": "beforeShellExecution",
  "agent_name": "cursor",
  "payload": {
    "command": "git push origin main"
  },
  "org_id": 7,
  "session_id": "abc123"
}
```

**Response:**
```json
{
  "verdict": "allow",
  "violations": [],
  "guidance": null,
  "blocklist_matches": [],
  "trace_id": "trce_a1b2c3"
}
```

**Verdict values:**

| Verdict | Meaning |
|---------|---------|
| `allow` | No issues found — action can proceed |
| `warn` | Potential issues found — action proceeds but is logged |
| `block` | Blocklist matched or enforce-mode violation — action is prevented |

---

## Audit Traces

### List Traces

```http
GET /v1/governance/traces
Authorization: Bearer <token>
```

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `event_type` | string | Filter by hook event name |
| `verdict` | string | `allow`, `block`, or `warn` |
| `agent_name` | string | IDE agent name |
| `repo` | string | Repository name |
| `branch` | string | Branch name |
| `user_id` | int | Filter by user |
| `from` | ISO 8601 datetime | Start of time range |
| `to` | ISO 8601 datetime | End of time range |
| `page` | int | Page number |
| `page_size` | int | Results per page (max 100) |

**Response:**
```json
{
  "traces": [
    {
      "id": "trce_a1b2c3",
      "org_id": 7,
      "event_type": "beforeShellExecution",
      "agent_name": "cursor",
      "verdict": "block",
      "violations": ["Matched blocklist pattern: rm\\s+-rf"],
      "guidance": null,
      "payload": { "command": "rm -rf /tmp/*" },
      "created_at": "2026-04-15T10:23:45Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```

### Get Trace

```http
GET /v1/governance/traces/{trace_id}
Authorization: Bearer <token>
```

---

## Telemetry / Dashboard

### Get Governance Summary

```http
GET /v1/governance/telemetry
Authorization: Bearer <token>
```

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `period` | string | `24h`, `7d`, `30d` (default: `7d`) |

**Response:**
```json
{
  "period": "7d",
  "total_events": 1523,
  "allow_count": 1498,
  "warn_count": 20,
  "block_count": 5,
  "top_event_types": [
    { "event_type": "beforeShellExecution", "count": 812 }
  ],
  "cogs_estimate_usd": 4.32
}
```

---

## IDE Config

### Get IDE Hook Config for All Active IDE Plugins

```http
GET /v1/governance/ide-config
Authorization: Bearer <token>
```

Returns hook configuration for all connected IDE plugins in the organization, used by extensions to configure their hook lists.

---

## See Also

- [Governance Overview](overview.md)
- [Governance User Guide](user-guide.md)
- [Governance Developer Guide](developer-guide.md)
- [Rate Limiting — governance endpoint limits](../rate-limiting/api.md)
