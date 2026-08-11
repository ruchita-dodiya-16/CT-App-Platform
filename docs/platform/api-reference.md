---
title: API Reference
tags: [api, rest, endpoints, v1, fastapi, swagger]
---

# API Reference

All endpoints are under the `/v1/` prefix. Interactive documentation is served behind HTTP basic auth at `https://localhost/api/docs` (Swagger UI) and `https://localhost/api/redoc` (ReDoc). Credentials default to `docs` / `docs` in local dev — override via `API_DOCS_USER` / `API_DOCS_PASSWORD` in `.env`. If `API_DOCS_PASSWORD` is empty the docs routes return `404` (fail-closed).

**Authentication**: All endpoints (unless noted) require `Authorization: Bearer <token>`.

---

## Auth (`/v1/auth/`)

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| GET | `/v1/auth/oauth/{provider}/login` | — | Initiate OAuth login |
| GET | `/v1/auth/oauth/{provider}/callback` | — | OAuth callback (all providers) |
| POST | `/v1/auth/oauth/{provider}/prepare-link` | Required | Prepare account linking |
| GET | `/v1/auth/me` | Required | Get current user profile |
| POST | `/v1/auth/logout` | Required | Invalidate session |
| GET | `/v1/auth/sso/login/{org_slug}` | — | Initiate SSO login |
| POST | `/v1/auth/sso/saml/callback` | — | SAML assertion callback |
| GET | `/v1/auth/sso/oidc/callback` | — | OIDC authorization callback |
| GET | `/v1/auth/sso/{org_slug}/metadata` | — | SP metadata (SAML) |
| GET | `/v1/auth/sso/status/{org_slug}` | — | SSO status check |
| GET | `/v1/auth/sso/discover` | — | Discover SSO by email domain |

---

## Organizations (`/v1/organizations/`)

| Method | Endpoint | Permission | Description |
|--------|----------|-----------|-------------|
| POST | `/organizations` | Authenticated | Create organization |
| GET | `/v1/organizations` | Any member | List user's organizations |
| GET | `/v1/organizations/{id}` | `organization:read` | Get organization |
| PATCH | `/v1/organizations/{id}` | `organization:write` | Update organization |
| DELETE | `/v1/organizations/{id}` | `organization:delete` | Archive organization |
| GET | `/v1/organizations/{id}/members` | `members:read` | List members |
| POST | `/v1/organizations/{id}/members/invite` | `members:invite` | Invite member |
| POST | `/v1/organizations/invitations/{token}/accept` | Authenticated | Accept invitation |
| PATCH | `/v1/organizations/{id}/members/{uid}` | `members:write` | Update member |
| DELETE | `/v1/organizations/{id}/members/{uid}` | `members:delete` | Remove member |
| GET | `/v1/organizations/{id}/members/{uid}/permissions` | `members:read` | Get permissions |
| GET | `/v1/organizations/{id}/groups` | `members:read` | List groups |
| POST | `/v1/organizations/{id}/groups` | `members:write` | Create group |
| POST | `/v1/organizations/{id}/groups/{gid}/members` | `members:write` | Add member to group |
| POST | `/v1/organizations/{id}/groups/{gid}/roles` | `roles:write` | Assign role to group |
| GET | `/v1/organizations/{id}/roles` | `roles:read` | List roles |
| POST | `/v1/organizations/{id}/roles` | `roles:write` | Create custom role |
| POST | `/v1/organizations/{id}/members/{mid}/roles` | `roles:write` | Assign role to member |
| GET | `/v1/organizations/{id}/settings` | `settings:read` | Get settings |
| PATCH | `/v1/organizations/{id}/settings` | `settings:write` | Update settings |
| GET | `/v1/organizations/{id}/settings/effective` | `settings:read` | Get merged settings |
| GET | `/v1/organizations/{id}/sso` | `sso:read` | Get SSO config |
| POST | `/v1/organizations/{id}/sso` | `sso:write` | Configure SSO |
| DELETE | `/v1/organizations/{id}/sso` | `sso:write` | Remove SSO config |

---

## Governance (`/v1/governance/`)

| Method | Endpoint | Permission | Description |
|--------|----------|-----------|-------------|
| GET | `/v1/governance/config` | `governance:read` | Get governance config |
| PATCH | `/v1/governance/config` | `governance:write` | Update governance config |
| GET | `/v1/governance/policies` | `governance:read` | List policies |
| GET | `/v1/governance/policies/{id}` | `governance:read` | Get policy |
| POST | `/v1/governance/policies` | `governance:write` | Create policy |
| PATCH | `/v1/governance/policies/{id}` | `governance:write` | Update policy |
| DELETE | `/v1/governance/policies/{id}` | `governance:delete` | Delete policy |
| POST | `/v1/governance/policies/analyze` | `governance:analyze` | Analyze event (hook endpoint) |
| GET | `/v1/governance/traces` | `audit:read` | List traces |
| GET | `/v1/governance/traces/{id}` | `audit:read` | Get trace |
| GET | `/v1/governance/telemetry` | `governance:read` | Get governance summary |
| GET | `/v1/governance/ide-config` | `governance:read` | Get IDE hook config |

---

## MCP Security v1 (`/v1/mcp_security`) {#mcp-security-v1}

Mounted only when **`MCP_SECURITY_V1_ENABLED=true`**. All routes require authentication. **`governance:analyze`**: intent, plan check, diff review, graph review, verify dependencies (the last also requires **`MCP_SECURITY_SCA_ENABLED=true`**). **`governance:write`**: record decision.

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/mcp_security/intent` | `secure_intent` |
| POST | `/v1/mcp_security/plan_check` | `secure_plan_check` |
| POST | `/v1/mcp_security/diff_review` | `secure_diff_review` |
| POST | `/v1/mcp_security/graph_review` | `secure_graph_review` |
| POST | `/v1/mcp_security/verify_dependencies` | Deterministic SCA — requires **`MCP_SECURITY_SCA_ENABLED=true`** on the backend |
| POST | `/v1/mcp_security/decisions` | `record_security_decision` |

Detail: [MCP Security overview](../features/mcp-security/overview.md), [SCA](../features/sca/overview.md), `backend/api/v1/schemas/mcp_security.py`.

---

## Plugins (`/v1/plugins/`)

### Core (All Plugins)

| Method | Endpoint | Permission | Description |
|--------|----------|-----------|-------------|
| GET | `/v1/plugins` | `plugins:read` | List plugins |
| GET | `/v1/plugins/{id}` | `plugins:read` | Get plugin details |
| POST | `/v1/plugins/{id}/connect` | `plugins:connect` | Connect plugin |
| DELETE | `/v1/plugins/{id}/disconnect` | `plugins:disconnect` | Disconnect plugin |
| POST | `/v1/plugins/{id}/test` | `plugins:read` | Health check |
| POST | `/v1/plugins/{id}/webhooks` | `plugins:webhooks:receive` | Receive webhook (public, `?org_id=`) |
| GET | `/v1/plugins/{id}/checklist` | `plugins:read` | Integration diagnostic |

### IDE (BaseIDEPlugin)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/plugins/{id}/setup/complete` | Browser OAuth handoff |
| GET | `/v1/plugins/{id}/setup/poll` | Poll for API key `?nonce=` |
| POST | `/v1/plugins/{id}/token/refresh` | Rotate API key |
| POST | `/v1/plugins/{id}/heartbeat` | Session heartbeat |
| GET | `/v1/plugins/{id}/sessions` | List active sessions |
| GET | `/v1/plugins/{id}/hooks` | Get hook config |
| GET | `/v1/plugins/ide/all-hooks` | All IDE hook configs |

### VCS (BaseVCSPlugin)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins/{id}/repos` | List repositories |
| GET | `/v1/plugins/{id}/branches` | List branches |
| GET | `/v1/plugins/{id}/pulls` | List pull requests |
| GET | `/v1/plugins/{id}/organizations` | List provider orgs |
| GET | `/v1/plugins/{id}/projects` | List projects |

### Chat (BaseChatPlugin)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins/{id}/channels` | List channels |
| POST | `/v1/plugins/{id}/send-message` | Send message |
| POST | `/v1/plugins/{id}/send-notification` | Send notification |
| GET/PATCH | `/v1/plugins/{id}/chat-config` | Chat configuration |

---

## Admin (`/admin/`)

Rate limit management. Requires `admin:read` or `admin:write`.

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/admin/rate-limits` | List all rate limits |
| GET | `/admin/rate-limits/{name}` | Get specific limit |
| POST | `/admin/rate-limits` | Create rate limit |
| PUT | `/admin/rate-limits/{name}` | Update rate limit |
| DELETE | `/admin/rate-limits/{name}` | Delete rate limit |
| GET | `/admin/rate-limits/stats/usage` | View usage stats |
| POST | `/admin/rate-limits/reset/user/{id}` | Reset user limits |
| POST | `/admin/rate-limits/reset/all` | Reset all counters |
| POST | `/admin/rate-limits/cache/invalidate` | Invalidate config cache |

---

## Health

```http
GET /health
```

**Response:**
```json
{ "ok": true }
```

No authentication required. Used by Docker health checks.

---

## See Also

- [Swagger UI](https://localhost/api/docs) — interactive API explorer (local dev, basic-auth protected)
- [ReDoc](https://localhost/api/redoc) — read-only reference view (same credentials)
- [Governance API](../features/governance/api.md)
- [Organization API](../features/organization/api.md)
- [MCP Security](../features/mcp-security/overview.md) and [SCA](../features/sca/overview.md)
- [Plugin API](../features/plugin-system/api.md)
- [Rate Limiting API](../features/rate-limiting/api.md)
