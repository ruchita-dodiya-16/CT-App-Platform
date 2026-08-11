# Backend Gaps Required for Frontend Features

This document is maintained incrementally as frontend features are built.
Each section corresponds to the frontend task that surfaced the gap.

## Status Key
- **DONE**: Implemented and tested
- **REQUIRED**: Must be built before the feature works end-to-end
- **VERIFY**: Existing endpoint may work, needs validation
- **NICE-TO-HAVE**: Frontend has fallback, but API would improve UX

---

## From task: simplify-nav

No backend gaps discovered. Navigation changes are purely frontend.
**Status: DONE**

---

## From task: settings-nested-sidebar

### Organization Documents API — DONE
The `SettingsDocumentsPage` calls these endpoints:
- `GET /v1/organizations/{org_id}/documents` — list with optional `category` and `search` params
- `POST /v1/organizations/{org_id}/documents` — multipart upload with `file` and `category` fields
- `GET /v1/organizations/{org_id}/documents/{doc_id}` — download/detail
- `PATCH /v1/organizations/{org_id}/documents/{doc_id}` — update metadata/category
- `DELETE /v1/organizations/{org_id}/documents/{doc_id}` — remove

### Database model — DONE
`OrgDocument` model created in `backend/database/models/document_models.py`.

---

## From task: permission-gating

### New RBAC permission categories — DONE
Added to `backend/core/rbac_permissions.py`:
- `documents`: `read`, `write`, `delete`
- `documents:project`: `read`, `write`, `delete`
- `rate_limits`: `read`, `write`
- `plugins`: `read`, `connect`, `disconnect`, `admin`
- `ide`: `read`, `configure`
- `api_keys`: `read`, `write`, `delete`
- `projects`: `read`, `write`, `delete`

### Update `DEFAULT_ORG_ROLES` — DONE
All system roles updated. Alembic data migration backfills existing DB rows.

### `document_manager` system permission group — DONE
Added to `SYSTEM_PERMISSION_GROUPS`.

---

## From task: project-documents

### Project documents enhancement — NICE-TO-HAVE
- Add `doc_type` field to runtime config model or new project documents table.

### External URL linking — DONE
- `POST /v1/projects/{project_id}/external-links`
- `GET /v1/projects/{project_id}/external-links`
- `DELETE /v1/projects/{project_id}/external-links/{link_id}`

---

## From task: integration-setup-enhance

### GitHub OAuth scopes — DONE
Expanded in `backend/services/oauth_providers.py` to:
```
repo read:user user:email admin:repo_hook workflow admin:org read:org
```

### Azure DevOps App Registration — VERIFY
Verify the Entra app registration includes: `vso.code_full`, `vso.build_execute`, `vso.hooks_write`, `vso.project`, `vso.work_full`

### OAuth link mode — DONE (VERIFIED)
`prepare-link` endpoints exist and `mode=link` query param is handled.

### Plugin permissions API — NICE-TO-HAVE
- `GET /v1/plugins/{plugin_id}/permissions` — return granted OAuth scopes after connect

### Webhook configuration API — DONE
- `GET /v1/plugins/{plugin_id}/webhooks/config`
- `POST /v1/plugins/{plugin_id}/webhooks/config`
- `DELETE /v1/plugins/{plugin_id}/webhooks/config/{sub_id}`

---

## From task: dynamic-plugin-icons

### Plugin metadata enrichment — DONE
- Added `icon_url`, `color`, `description` to `BasePlugin.meta`
- Returned in `GET /v1/plugins` and `GET /v1/plugins/{plugin_id}` responses
- Each plugin class (GitHub, Azure DevOps, Cursor, Claude Code, Slack, Jira) has metadata

---

## From task: usage-limits-endpoint

### Usage limits API — DONE
- `GET /usage/limits` — returns user/org/member limits and current usage
- Used by `PermissionContext.jsx` for consumption-aware UI (sidebar indicator, canRunAgent checks)
- Returns `{ user_limit, org_limit, member_limit, user_usage, org_usage }`

---

## From task: production-readiness-plan

### Subscription plan seeding — DONE
- Alembic migration 005 seeds Free/Starter/Professional/Enterprise plans
- Backfills UserSubscription and OrgSubscription for existing records

### Unified DEFAULT_ORG_ROLES — DONE
- `rbac_permissions.py` now imports from `core/constants.py` (single source of truth)

### Frontend permission parsing fix — DONE
- `hasPermission()` now uses `lastIndexOf(':')` for multi-segment resources like `documents:project:write`

### RBAC on governance routes — DONE
- All governance endpoints now enforce `governance:read/write/delete/analyze`

### RBAC on plugin routes — DONE
- Plugin list/get: `plugins:read`; connect: `plugins:connect`; disconnect: `plugins:disconnect`; admin/webhooks: `plugins:admin`

### Permission cache — DONE
- `OrganizationService.get_member_permissions()` cached with TTLCache (60s TTL)
- Invalidated on role/member mutations

### API Keys CRUD — DONE
- `GET /api/api-keys/scopes`, `GET /api/api-keys`, `POST /api/api-keys`, `GET /api/api-keys/{id}`, `DELETE /api/api-keys/{id}`
- RBAC: `api_keys:read/write/delete`

### Projects CRUD — DONE
- `GET/POST /project-analysis/projects`, `GET/PATCH/DELETE /project-analysis/projects/{id}`
- `PUT /project-analysis/projects/{id}/repos`, `GET/POST/DELETE .../runtime-configs`
- RBAC: `projects:read/write/delete`

### Real usage aggregation — DONE
- `GET /usage/limits` now returns real data from agent_traces
- Field names: `monthly_usage_usd`, `daily_usage_usd` (matching frontend)
- New: `GET /usage/org/{org_id}`, `GET /usage/my-usage`

### SSO settings contract fix — DONE
- Frontend wraps form into `{ provider, config: { entity_id, sso_url, certificate }, is_enabled: true }`

### Rate limits contract fix — DONE
- Frontend sends `requests_per_window` (matching backend `RateLimitRuleCreate`)

### IDE auth URL fix — DONE
- `IdeSetupAuthPage.jsx` now uses `/v1/auth/oauth/...`

### Subscription plan caching — DONE
- Plans cached in-process (10min TTL via `plan_cache`)
- Usage aggregation cached in Redis (30s TTL)

### UsageService real implementation — DONE
- `get_org_usage()` returns per-member cost breakdown
- `get_user_usage()` returns individual user aggregation
- `check_usage_limit()` enforces server-side limits (429 on exceeded)

### Self-service org creation — DONE
- `POST /v1/organizations` — authenticated users can create business orgs
- Frontend onboarding page "Create organization" option enabled

---

## Summary

### DONE (implemented and tested)
1. Organization Documents CRUD API — 5 endpoints
2. OrgDocument, ProjectExternalLink, WebhookSubscription database models
3. Alembic migration 004 with schema + data backfill
4. New RBAC permission categories (documents, documents:project, rate_limits, plugins, ide, api_keys, projects)
5. DEFAULT_ORG_ROLES updated for all system roles
6. External URL linking API — 3 endpoints
7. GitHub OAuth scope expansion
8. Webhook configuration API — 3 endpoints
9. Plugin metadata enrichment (icon_url, color, description)
10. `document_manager` permission group
11. Usage limits API (`GET /usage/limits`) — now with real aggregation
12. Subscription plan seeding (migration 005)
13. Unified DEFAULT_ORG_ROLES (single source of truth)
14. Frontend permission parsing fix (multi-segment resources)
15. RBAC enforcement on governance routes
16. RBAC enforcement on plugin routes
17. Permission caching (TTLCache 60s + explicit invalidation)
18. API Keys CRUD routes with RBAC
19. Projects CRUD routes with RBAC
20. Real usage aggregation from agent_traces + Redis caching
21. SSO settings frontend-backend contract alignment
22. Rate limits frontend-backend contract alignment
23. IDE setup auth URL prefix fix
24. Subscription plan caching (10min TTL)
25. Real UsageService with per-member breakdown
26. Server-side usage limit enforcement (429 on exceeded)
27. Self-service organization creation
28. User lookup caching (60s TTL)

### VERIFY (may already work)
1. Azure DevOps scopes — verify Entra app registration includes required scopes

### NICE-TO-HAVE (frontend has fallbacks)
1. Project document type metadata — `doc_type` field on runtime configs
2. Plugin permissions API — return granted OAuth scopes
