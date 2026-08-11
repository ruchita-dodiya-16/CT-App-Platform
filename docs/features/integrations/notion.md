# Notion Integration — Technical Design

> CognitivTrust Multi-Platform Integration · Enterprise Architecture v2.0 · May 2026

---

## Overview

| Field | Value |
|---|---|
| **Category** | `knowledge_base` |
| **Base Class** | `BaseKnowledgeBasePlugin` (new) |
| **Primary Use Case** | Security wikis, incident logs, threat model docs |
| **Auth Method** | OAuth 2.0 (Public Integration) |
| **API Type** | REST |

Notion is the second knowledge base integration (alongside Confluence) in CognitivTrust. It uses Notion's Public Integration OAuth flow, which allows multi-workspace access. Unlike Confluence, Notion uses a page-level capability model — users explicitly share specific pages and databases with the integration during OAuth. The integration extends `BaseKnowledgeBasePlugin` and shares `KnowledgeBaseIntegrationService` with Confluence.

> **Important**: Notion webhooks launched in beta in March 2026. Event coverage is currently limited to `page.created`, `page.updated`, and `database.row_added`. Comments and block-level changes require polling.

---

## API & Infrastructure

| Capability | Detail |
|---|---|
| **API Base** | `api.notion.com/v1` |
| **Self-Hosted** | No (SaaS only) |
| **Auth** | OAuth 2.0 (Public Integration) |
| **Token Expiry** | Never expires (internal); refreshable (OAuth) |
| **Webhook Registration** | `POST /v1/webhooks` (beta, March 2026) |
| **Webhook Signing** | HMAC-SHA256 (`X-Notion-Signature` header) |
| **Webhook Retry** | Exponential backoff / 24 h |
| **Rate Limit** | 3 req/sec average (burst allowed) |
| **Pagination** | `start_cursor` (opaque), 10K result limit |
| **Real-Time** | Webhooks (beta); polling required for full coverage |

---

## Authentication

### ADR-001: Authentication Method Decision

| Selected Method | Alternatives Rejected | Key Rationale |
|---|---|---|
| OAuth 2.0 (Public Integration) | Internal Integration (single-workspace) | Multi-workspace; user-delegated; OAuth required for public apps |

### OAuth 2.0 Capabilities

| Capability | Purpose |
|---|---|
| Read content | Read pages, databases, blocks (granted per shared page) |
| Update content | Update pages, database rows, blocks |
| Insert content | Create new pages, add database rows |
| Read user info | Read workspace member information |

> **Notion Page-Level Access**: Notion uses a capability model where users share specific pages/databases with the integration during OAuth. The integration can only access content explicitly shared with it — there is no workspace-wide read scope.

### OAuth Flow

| Step | Detail |
|---|---|
| **Authorize URL** | `api.notion.com/v1/oauth/authorize` |
| **Token Exchange** | `api.notion.com/v1/oauth/token` |
| **Token Lifetime** | Never expires (internal) / refreshable if enabled |
| **Site Discovery** | `workspace_id` included in token response |
| **State Encoding** | JWT (flow, plugin_id, org_id) |
| **PKCE Required** | No |
| **Callback** | `/v1/auth/oauth/notion/callback` |

### Token Refresh Strategy

| Mechanism | Proactive Refresh | Failure Recovery |
|---|---|---|
| `POST /oauth/token` with `refresh_token` (if enabled) | Refresh proactively; internal tokens never expire | Re-prompt OAuth if refresh fails |

---

## Architecture

### Plugin Hierarchy

```
BasePlugin
└── BaseKnowledgeBasePlugin    (new ABC)
    └── NotionPlugin            # knowledge_base category
```

### `BaseKnowledgeBasePlugin` Interface

```python
from plugins.base import BasePlugin
from plugins.categories import PluginCategory

class BaseKnowledgeBasePlugin(BasePlugin):
    """Base class for knowledge base integrations (Confluence, Notion)."""
    category = PluginCategory.KNOWLEDGE_BASE

    async def list_spaces(self, org_id: str) -> list[dict]:
        """List spaces/workspaces/top-level containers."""
        raise NotImplementedError

    async def get_page(self, org_id: str, page_id: str) -> dict:
        """Get a single page with content."""
        raise NotImplementedError

    async def search_pages(self, org_id: str, query: str, **filters) -> list[dict]:
        """Search pages by content or title."""
        raise NotImplementedError

    async def create_page(self, org_id: str, space_id: str,
                          title: str, content: str, **kwargs) -> dict:
        """Create a new page in a database/workspace."""
        raise NotImplementedError

    async def update_page(self, org_id: str, page_id: str,
                          content: str, **kwargs) -> dict:
        """Update an existing page's content."""
        raise NotImplementedError

    async def list_comments(self, org_id: str, page_id: str) -> list[dict]:
        """List comments on a page."""
        raise NotImplementedError

    async def export_page(self, org_id: str, page_id: str,
                          format: str = "markdown") -> str:
        """Export page content in specified format."""
        raise NotImplementedError
```

### Component Table

| Layer | Component | Shared/Per-Plugin | Responsibility |
|---|---|---|---|
| Ingress | `POST /v1/plugins/{id}/webhooks` | Shared (existing route) | Webhook receiver; dispatches to `plugin.handle_webhook()` |
| Ingress | `GET /v1/auth/oauth/notion/callback` | Shared (existing) | OAuth callback; token exchange; persist connection |
| Plugin | `NotionPlugin` | Per-plugin | `BaseKnowledgeBasePlugin` subclass; page CRUD + search |
| Client | `NotionApiClient` | Per-plugin | `httpx` REST client; block-level operations; 3 req/sec rate limiter |
| Service | `KnowledgeBaseIntegrationService` | Shared (new; Confluence + Notion) | Provider-agnostic page/doc ops for AI agents |
| Worker | `process_webhook_event` | Shared (existing) | Category-driven event handler routing |
| Worker | `notion_tasks` | Per-plugin | Periodic reconciliation sync + poll (5 min) |
| Storage | `plugin_configs` | Shared (existing) | Per-org credentials + `provider_data` |
| Storage | `webhook_events` | Shared (existing) | Event audit log with dedup |
| Cache | Redis | Shared | Token cache, rate limits, shared pages list, sync cursors |

### File Layout

```
backend/
└── plugins/
    └── knowledge_base/              # NEW CATEGORY
        ├── base_kb.py               # BaseKnowledgeBasePlugin ABC
        └── notion/
            ├── plugin.py            # NotionPlugin
            ├── client.py            # NotionApiClient (REST)
            ├── models.py            # Pydantic models
            ├── webhook_handler.py   # Event normalization
            └── constants.py        # Event maps, API version
```

### Multi-Tenant Design

| Concern | Detail |
|---|---|
| **Tenant key** | `org_id + workspace_id` |
| **Webhook routing** | `org_id` in webhook URL query param |
| **Credential isolation** | Fernet-encrypted per org |
| **Data isolation** | `org_id` FK on all cache tables |
| **Rate limit isolation** | Per-org Redis bucket (match 3 req/sec upstream) |

---

## Notion API Client

### Client Implementation with 3 req/sec Rate Limiter

```python
class NotionApiClient:
    """REST client for Notion API."""
    BASE_URL = "https://api.notion.com/v1"
    API_VERSION = "2022-06-28"  # or 2026-03-01 for webhook support

    def __init__(self, access_token: str):
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Notion-Version": self.API_VERSION,
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
        self._rate_limiter = TokenBucket(rate=3, capacity=5)

    async def _request(self, method, path, **kwargs):
        await self._rate_limiter.acquire()  # 3 req/sec compliance
        resp = await self._client.request(method, path, **kwargs)
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 1))
            await asyncio.sleep(retry_after)
            resp = await self._client.request(method, path, **kwargs)
        resp.raise_for_status()
        return resp.json()

    async def search(self, query: str = None, filter_: dict = None):
        """Search with pagination (10K result limit)."""
        body = {}
        if query: body["query"] = query
        if filter_: body["filter"] = filter_
        while True:
            data = await self._request("POST", "/search", json=body)
            yield data["results"]
            if not data.get("has_more"):
                break
            body["start_cursor"] = data["next_cursor"]

    async def get_page(self, page_id: str) -> dict:
        return await self._request("GET", f"/pages/{page_id}")

    async def get_blocks(self, page_id: str) -> list[dict]:
        """Get all blocks (content) of a page."""
        blocks = []
        async for batch in self._paginate(f"/blocks/{page_id}/children"):
            blocks.extend(batch)
        return blocks

    async def create_page(self, parent: dict, properties: dict,
                          children: list = None) -> dict:
        body = {"parent": parent, "properties": properties}
        if children: body["children"] = children
        return await self._request("POST", "/pages", json=body)

    async def register_webhook(self, url: str, events: list[str]) -> dict:
        return await self._request("POST", "/webhooks",
            json={"url": url, "events": events})
```

---

## Event System

### Webhook Events (Beta — Limited Coverage)

| CT Category | Notion Source Event |
|---|---|
| `page.created` | `page.created` |
| `page.updated` | `page.updated` |
| `page.deleted` | `page.deleted` (limited) |
| `database.row_added` | `database.row_added` |

> **Polling Required**: Comments, block-level changes, and most database updates are not covered by webhooks. Use `POST /v1/search` with `last_edited_time` filter every 5 minutes for full coverage.

### Webhook Ingestion Pipeline (8 Steps)

1. Receive `POST /v1/plugins/notion/webhooks`
2. Verify HMAC-SHA256 (`X-Notion-Signature` header) with integration signing secret
3. Resolve `org_id` from URL query param
4. Normalize REST payload → `UnifiedEventContract`
5. SHA-256 dedup check (`payload_hash`); also check `event_id` field
6. `INSERT webhook_events`
7. Enqueue to Celery `webhooks` queue
8. Respond `200 OK`

### Idempotency

Each Notion webhook event includes a unique `event_id` field that serves as an additional idempotency key alongside the SHA-256 `payload_hash`.

### Retry and Dead-Letter Strategy

| Layer | Strategy | Config |
|---|---|---|
| Platform webhook retry | Exponential backoff / 24 h | Platform-managed; ensure fast ACK |
| Celery task retry | Exponential backoff with jitter | `max_retries=5`, base=60 s, max=3600 s |
| RabbitMQ DLX | Dead-letter exchange for permanent failures | `x-dead-letter-exchange: ct.dlx`; TTL 86400000 ms |
| Polling fallback | `notion_tasks` Celery beat every 5 min | Poll `/v1/search` with `last_edited_time` filter |
| API client retry | `tenacity`: retry on 429/5xx | 3 attempts, exponential(1, 60) |

---

## API Design

### CognitivTrust Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/v1/plugins/{id}/oauth/install` | Return OAuth authorize URL |
| `POST` | `/v1/plugins/{id}/connect` | Connect (OAuth code) |
| `DELETE` | `/v1/plugins/{id}/disconnect` | Disconnect and revoke |
| `GET` | `/v1/plugins/{id}/checklist` | Health diagnostics |
| `POST` | `/v1/plugins/{id}/webhooks` | Inbound webhook receiver |
| `GET` | `/v1/plugins/{id}/spaces` | List top-level shared pages/databases |
| `GET` | `/v1/plugins/{id}/pages` | Search/list pages |
| `GET` | `/v1/plugins/{id}/pages/{id}` | Get page content + blocks |
| `POST` | `/v1/plugins/{id}/pages` | Create a new page |
| `PUT` | `/v1/plugins/{id}/pages/{id}` | Update page content |
| `GET` | `/v1/plugins/{id}/search` | Full-text search across shared content |

### Upstream Notion REST API Patterns

| Operation | Endpoint |
|---|---|
| Search | `POST /v1/search { query }` |
| Get page | `GET /v1/pages/{id}` |
| Get page blocks (content) | `GET /v1/blocks/{page_id}/children` |
| Create page | `POST /v1/pages` |
| Update page | `PATCH /v1/pages/{id}` |
| List comments | `GET /v1/comments/{block_id}` |
| List databases (spaces) | `POST /v1/search { filter: { value: "database" } }` |
| Register webhook | `POST /v1/webhooks` |
| Current user | `GET /v1/users/me` |

---

## Data Models

### `plugin_configs.provider_data` (Notion)

```json
{
  "workspace_id": "notion_ws_789",
  "workspace_name": "Company Wiki",
  "workspace_icon": "https://...",
  "bot_id": "bot_...",
  "webhook_ids": ["wh_not_1"],
  "signing_secret": "encrypted_signing_secret",
  "connected_user": {
    "id": "usr_...",
    "name": "Admin",
    "type": "person"
  },
  "shared_pages": ["page_id_1", "page_id_2"],
  "shared_databases": ["db_id_1"]
}
```

### Entity Mapping

| CT Concept | Notion |
|---|---|
| Project | Notion Database / Top-level page |
| Page/Document | Notion Page |
| Comment | Block Comment (via blocks) |
| Label/Tag | Notion Multi-select property |
| User | Notion `userId` |
| Status | Notion Status property |
| Priority | Notion Select property |

---

## Security

### Threat Model

| Threat | Mitigation | Severity |
|---|---|---|
| Webhook forgery | HMAC-SHA256 (`X-Notion-Signature`) with signing secret | Critical |
| Token theft from DB | Fernet encryption at rest | Critical |
| Cross-tenant data leak | `org_id` FK constraints; org_id in webhook URL validated | Critical |
| OAuth state tampering | Signed JWT state with expiry | High |
| Notion page over-sharing | Warn user about shared page scope; audit `shared_pages` list | Medium |
| Access revoked (page unshared) | Log 404; remove from `shared_pages` cache; alert admin | Medium |
| Replay attacks | Timestamp validation (5-min window); `payload_hash` + `event_id` dedup | Medium |

### Webhook Signature Verification

| Header | Algorithm | Verification |
|---|---|---|
| `X-Notion-Signature` | HMAC-SHA256 | Compute hash with integration signing secret stored in `provider_data.signing_secret` |

### RBAC

| Action | Permission | Role |
|---|---|---|
| Connect integration | `plugins:connect` | Org Admin |
| Disconnect | `plugins:disconnect` | Org Admin |
| View status + checklist | `plugins:read` | Org Member |
| Read pages | `plugins:read` | Org Member |
| Create/update pages | `plugins:write` | Org Admin / Analyst |
| Configure webhook filters | `plugins:connect` | Org Admin |
| Trigger manual sync | `plugins:write` | Org Admin |

---

## Scalability & Performance

### Rate Limiting

| Platform Limit | CT Internal Limit | Handling |
|---|---|---|
| 3 req/sec average (burst allowed) | 3 req/sec per org (match upstream) | Fixed-delay queue via `TokenBucket`; respect `Retry-After` header on 429 |

### Caching

| Cache Key | TTL | Purpose |
|---|---|---|
| `notion:token:{org_id}` | No expiry (internal) / refreshable | Access token cache |
| `notion:projects:{org_id}` | 15 min | Shared databases + top-level pages |
| `notion:shared_pages:{org_id}` | 5 min | Accessible page IDs |
| `notion:rate:{org_id}` | 1 min sliding window | Rate limit counter |
| `notion:sync_state:{org_id}` | No expiry | Last sync cursor/timestamp |

### Sync Strategy

| Type | Mechanism |
|---|---|
| **Primary** | Webhooks (beta; limited coverage) |
| **Secondary** | Poll `POST /v1/search` with `last_edited_time` filter every **5 min** |
| **Full sync** | Admin-triggered; paginate all shared pages |
| **Cursor** | Redis: `notion:sync_state:{org_id}` |

> **Note**: Due to webhook beta maturity, Notion requires more frequent polling (5 min) compared to Jira/Linear (15 min) and Confluence (30 min).

---

## Operations & Observability

### Monitoring

| Metric | Alert Threshold | Action |
|---|---|---|
| Webhook processing latency | p95 > 5 s | Scale workers; investigate payload |
| Webhook failure rate | > 5% in 5 min | Check platform status; review errors |
| Token refresh failures | Any occurrence | Alert admin |
| API rate limit hits (429) | > 5/min per org | Respect `Retry-After`; reduce polling |
| Sync lag | > 30 min (with polling fallback) | Trigger manual sync |
| DLQ depth | > 0 | Investigate; manual replay or discard |
| Shared pages access | 404 on previously shared page | Remove from `shared_pages`; alert user |

### Error Handling

| Error | Handling |
|---|---|
| Invalid webhook signature | Reject; log source IP; do not process |
| Token expired (401) | Refresh inline → retry → re-prompt OAuth |
| Rate limited (429) | Respect `Retry-After`; use `TokenBucket` rate limiter |
| Platform 5xx | Retry 3× with backoff; circuit breaker after 5 consecutive |
| Duplicate webhook | Detect via `payload_hash` + `event_id`; return 200 |
| Object not found (404) | Page not shared with integration; remove from `shared_pages`; alert admin |
| Access revoked | User unshared a page; detect on next access; update cache; notify |

---

## Setup Guide

| Step | Action |
|---|---|
| 1 | Go to `notion.so/my-integrations → New Integration` |
| 2 | Select **Public** integration type (for multi-workspace OAuth) |
| 3 | Set name: `CognitivTrust`, redirect URI: `https://api.yourdomain.com/v1/auth/oauth/notion/callback` |
| 4 | Enable capabilities: Read content, Update content, Insert content, Read user info |
| 5 | Copy Client ID (OAuth client ID) and Secret |
| 6 | Set `NOTION_CLIENT_ID`, `NOTION_CLIENT_SECRET` in `.env` |
| 7 | Deploy backend |
| 8 | Settings → Integrations → Notion → Connect → Authorize; share pages/databases with the integration |
| 9 | Register webhooks via `POST /v1/webhooks` (beta); verify via `GET /v1/plugins/notion/checklist` |

### Environment Variables

```env
# === Notion Integration ===
NOTION_CLIENT_ID=your-notion-oauth-client-id
NOTION_CLIENT_SECRET=your-notion-oauth-client-secret
NOTION_OAUTH_CALLBACK_URL=https://api.yourdomain.com/v1/auth/oauth/notion/callback
NOTION_POLL_INTERVAL_MINUTES=5
NOTION_WEBHOOK_SIGNING_SECRET=your-notion-signing-secret
```

---

## Implementation Notes

### Recommended Libraries

| Library | Purpose |
|---|---|
| `httpx 0.27+` | Async HTTP client (REST transport) |
| `tenacity 9.0+` | Retry with backoff decorators |
| `pydantic 2.x` | Entity validation and serialization |
| `cryptography` (Fernet) | Token encryption at rest |
| `structlog` | Structured logging |
| `redis` | Caching, rate limits, shared page tracking |

### Design Patterns

| Pattern | Where | Benefit |
|---|---|---|
| Template Method | `BasePlugin → BaseKnowledgeBasePlugin → NotionPlugin` | Framework controls lifecycle |
| Adapter | `KnowledgeBaseIntegrationService` facade | AI agents use provider-agnostic interface |
| Observer | Webhook → `UnifiedEventContract` → Celery | Decouple receipt from processing |
| Token Bucket | `NotionApiClient._rate_limiter` | Client-side 3 req/sec rate limit compliance |
| Circuit Breaker | `NotionApiClient` on 5xx responses | Prevent cascade failures |
| Repository | `PluginConfigRepository` | Abstracts DB access; `shared_pages` management |

---

## Production Readiness Checklist

| Category | Item | Status |
|---|---|---|
| Security | Webhook HMAC verification (`X-Notion-Signature`) | Required |
| Security | Fernet token encryption | Required |
| Security | OAuth state JWT validation | Required |
| Security | No secrets in logs | Required |
| Security | Shared pages audit + user warning | Required |
| Reliability | Celery retries + backoff | Required |
| Reliability | Dead-letter queue | Required |
| Reliability | Idempotent processing (`payload_hash` + `event_id`) | Required |
| Reliability | Periodic polling (5 min; webhook beta limitations) | Required |
| Reliability | Health check (`/checklist`) | Required |
| Performance | Per-org rate limiting (3 req/sec token bucket) | Required |
| Performance | Token caching (Redis) | Required |
| Performance | Async webhook + poll processing | Required |
| Observability | Structured logging | Required |
| Observability | Sentry error tracking | Required |
| Testing | Plugin unit tests | Required |
| Testing | Webhook parsing tests | Required |
| Testing | Polling fallback tests | Required |
| Docs | Env vars in `.env.example` | Required |

---

## Phased Rollout

| Phase | Timeline | Scope | Deliverables |
|---|---|---|---|
| **Phase 1** | Weeks 1–4 | Core read + polling + OAuth | Connect, read pages/databases (polling), webhook ingestion (beta events) |
| **Phase 2** | Weeks 5–8 | Write operations | Create/update pages; database row creation; block-level writes |
| **Phase 3** | Weeks 9–12 | Advanced features | Rich text content export, database views, property mapping, attachment file blocks |
| **Phase 4** | Weeks 13+ | Enterprise polish | Brain knowledge graph ingestion, Notion database automation, comment webhooks (when GA) |

---

## Troubleshooting

| Issue | Likely Cause | Resolution |
|---|---|---|
| OAuth `invalid_grant` | Code expired or already used | Retry OAuth flow |
| Webhooks not arriving | Webhook beta; URL unreachable | HTTPS + valid cert; verify webhook registration; fall back to polling |
| 401 on API calls | Token expired | Check `credential_status`; re-prompt OAuth |
| Object not found (404) | Page not shared with integration | User must share the page/database with the Notion integration |
| Missing content in sync | Webhook beta limited coverage | Polling (5 min) covers the gap; check `notion:sync_state` cursor |
| 429 rate limit | Exceeding 3 req/sec | `TokenBucket` prevents this; if hit, `Retry-After` respected |
| Shared page unshared | User removed integration from page | 404 detected; `shared_pages` cache updated; admin alerted |
| Block-level changes not syncing | Not covered by webhooks | Normal — polling via `last_edited_time` handles this |
