# Linear Integration — Technical Design

> CognitivTrust Multi-Platform Integration · Enterprise Architecture v2.0 · May 2026

---

> **Admin setup required**: Connecting Linear requires a CognitivTrust org admin. See [Setup](./linear/setup.md) for the full process.

---

## Overview

| Field | Value |
|---|---|
| **Category** | `ticket_orchestration` |
| **Base Class** | `BaseTicketPlugin` |
| **Primary Use Case** | Issue tracking, cycle velocity, triage workflows |
| **Auth Methods** | OAuth 2.0 (app-only) or Personal API Key |
| **API Type** | GraphQL |

CognitivTrust supports two modes for connecting Linear:

- **OAuth App (Recommended for Cloud):** CognitivTrust connects as an application (bot identity). All actions (issue creation, comments, assignments) appear in Linear as performed by the CognitivTrust app. Setup requires a CognitivTrust org admin to initiate the OAuth flow and a Linear workspace admin to approve the app install and grant team access.
- **API Key (On-Prem / Manual):** CognitivTrust connects using a Personal API key from a dedicated service account. Actions appear as that service account user. No OAuth app, callback URL, or platform-level environment variables required. Works on private networks and air-gapped environments.

Linear is the second ticket orchestration integration (alongside Jira) in CognitivTrust. Unlike Jira's REST API, Linear uses an exclusively GraphQL API, requiring a dedicated `LinearApiClient` with a query builder, Relay-style cursor pagination, and mutation support. The integration extends `BaseTicketPlugin` and shares `TicketIntegrationService` with Jira.

---

## Connection Mode Comparison

| | OAuth App | API Key |
|---|---|---|
| **Bot identity** | CognitivTrust application | Service account user |
| **Token expiry** | ~24h, auto-refreshed | Never expires |
| **Agent Session events** | Supported | Not available |
| **OAuthApp revoked events** | Supported | Not available |
| **Webhooks** | Configured at OAuth app level (global) | Manual per-org webhook + signing secret |
| **Network requirements** | Backend reachable by Linear | Works on private / air-gapped networks |
| **Env vars required** | `LINEAR_CLIENT_ID`, `LINEAR_CLIENT_SECRET`, `LINEAR_OAUTH_CALLBACK_URL`, `LINEAR_WEBHOOK_SECRET` | None (key stored in database) |

---

## API & Infrastructure

| Capability | Detail |
|---|---|
| **API Base** | `api.linear.app/graphql` |
| **Self-Hosted** | No (SaaS only) |
| **Auth** | OAuth 2.0 (app-only) or Personal API Key |
| **Token Expiry** | ~24 hours (OAuth access token); rotating refresh token. API keys do not expire. |
| **Webhook Registration** | OAuth App: configured in Linear OAuth app settings (not via API). API Key: manual, per-org. |
| **Webhook Signing** | HMAC-SHA256 (OAuth App: `LINEAR_WEBHOOK_SECRET` env var; API Key: per-org signing secret in DB) |
| **Webhook Retry** | 3 retries (1 min, 1 h, 6 h) |
| **Rate Limit** | 5,000 req/hr (OAuth); leaky bucket |
| **Pagination** | Relay cursor (`first`/`after`) with `pageInfo.hasNextPage` |
| **Real-Time** | Webhooks only |

---

## Authentication

### OAuth App Mode

The integration uses the app-only model. CognitivTrust acts as the application, not as a user delegate. Key implications:

- The `admin` scope is not requested (incompatible with app-only mode).
- Webhooks must be configured in the Linear OAuth app settings rather than registered via API.
- All Linear activity is attributed to the CognitivTrust app user.

#### OAuth 2.0 Scopes

| Scope | Purpose |
|---|---|
| `read` | Read issues, projects, cycles, users, teams |
| `write` | Create/update issues, comments, labels |
| `issues:create` | Dedicated scope for issue creation |
| `app:assignable` | Allow the app to be assigned to issues |
| `app:mentionable` | Allow the app to be @mentioned |

#### OAuth Flow

| Step | Detail |
|---|---|
| **Authorize URL** | `linear.app/oauth/authorize` |
| **Token Exchange** | `api.linear.app/oauth/token` |
| **Token Lifetime** | ~24 hours access / rotating refresh |
| **State Encoding** | JWT (flow, plugin_id, org_id) |
| **Callback** | `/v1/auth/oauth/linear/callback` |
| **Initiator** | CognitivTrust org admin only |
| **Approver** | Linear workspace admin only |

#### Token Refresh Strategy

| Mechanism | Proactive Refresh | Failure Recovery |
|---|---|---|
| `POST /oauth/token` with `refresh_token` (rotating) | Refresh at T−5 min | Retry refresh once; if fails, mark degraded and prompt org admin to reconnect |

### API Key Mode

CognitivTrust stores the Personal API key Fernet-encrypted in `plugin_configs`. The key is used directly as a bearer token in GraphQL requests. No token exchange, expiry handling, or refresh logic is required.

---

## Architecture

### Plugin Hierarchy

```
BasePlugin
└── BaseTicketPlugin
    └── LinearPlugin            # ticket_orchestration category
```

### Component Table

| Layer | Component | Shared/Per-Plugin | Responsibility |
|---|---|---|---|
| Ingress | `POST /v1/plugins/{id}/webhooks` | Shared (existing route) | Webhook receiver; dispatches to `plugin.handle_webhook()` |
| Ingress | `GET /v1/auth/oauth/linear/callback` | Shared (existing) | OAuth callback; token exchange; persist connection (OAuth App only) |
| Plugin | `LinearPlugin` | Per-plugin | `BaseTicketPlugin` subclass; ticket CRUD + webhook normalization |
| Client | `LinearApiClient` | Per-plugin | `httpx` GraphQL client; query builder + Relay pagination |
| Service | `TicketIntegrationService` | Shared (Jira + Linear) | Provider-agnostic ticket ops for AI agents |
| Worker | `process_webhook_event` | Shared (existing) | Category-driven event handler routing |
| Worker | `linear_sync_task` | Per-plugin | Periodic reconciliation sync |
| Storage | `plugin_configs` | Shared (existing) | Per-org credentials + connection metadata |
| Storage | `webhook_events` | Shared (existing) | Event audit log with dedup |
| Cache | Redis | Shared | Token cache, rate limits, sync cursors |

### File Layout

```
backend/
└── plugins/
    └── ticket_orchestration/
        └── linear/
            ├── plugin.py             # LinearPlugin
            ├── client.py             # LinearApiClient (GraphQL)
            ├── models.py             # Pydantic models for Linear entities
            ├── queries.py            # GraphQL query/mutation strings
            ├── webhook_handler.py    # Event normalization
            └── constants.py         # Scopes, event maps
```

### Multi-Tenant Design

| Concern | Detail |
|---|---|
| **Tenant key** | `org_id + workspace slug` |
| **Webhook routing** | `org_id` resolved from shared webhook endpoint |
| **Credential isolation** | Fernet-encrypted per org |
| **Data isolation** | `org_id` FK on all cache tables |
| **Rate limit isolation** | Per-org Redis bucket |

---

## GraphQL API Client

### Why Direct GraphQL via `httpx` (Not `linear-python`)

The `linear-python` package is unmaintained (v0.2.2). Direct GraphQL via `httpx` gives better control over retry logic, Relay cursor pagination, and error handling.

### `LinearApiClient` Implementation

```python
class LinearApiClient:
    """GraphQL client for Linear API."""
    ENDPOINT = "https://api.linear.app/graphql"

    def __init__(self, access_token: str):
        self._client = httpx.AsyncClient(
            headers={
                "Authorization": access_token,
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    @retry(retry=retry_if_exception_type(httpx.TransportError),
           wait=wait_exponential(multiplier=1, max=60), stop=stop_after_attempt(3))
    async def _execute(self, query: str, variables: dict = None) -> dict:
        resp = await self._client.post(self.ENDPOINT,
            json={"query": query, "variables": variables or {}})
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 60))
            raise RateLimitError(retry_after)
        resp.raise_for_status()
        data = resp.json()
        if "errors" in data:
            raise LinearGraphQLError(data["errors"])
        return data["data"]

    async def search_issues(self, team_id: str = None, filter_: dict = None):
        """Paginate issues with Relay cursor pattern."""
        query = ISSUES_QUERY  # from queries.py
        variables = {"first": 50, "filter": filter_ or {}}
        if team_id:
            variables["filter"]["team"] = {"id": {"eq": team_id}}
        cursor = None
        while True:
            if cursor:
                variables["after"] = cursor
            data = await self._execute(query, variables)
            nodes = data["issues"]["nodes"]
            if not nodes:
                break
            yield nodes
            page_info = data["issues"]["pageInfo"]
            if not page_info["hasNextPage"]:
                break
            cursor = page_info["endCursor"]

    async def create_issue(self, team_id: str, title: str,
                          description: str = None, **fields) -> dict:
        variables = {"input": {"teamId": team_id, "title": title,
                               "description": description, **fields}}
        data = await self._execute(CREATE_ISSUE_MUTATION, variables)
        return data["issueCreate"]["issue"]

    async def get_cycles(self, team_id: str):
        data = await self._execute(CYCLES_QUERY, {"teamId": team_id})
        return data["team"]["cycles"]["nodes"]
```

---

## Event System

### Webhook Events

| CT Category | Linear Source Event | OAuth App | API Key |
|---|---|---|---|
| `ticket.created` | `Issue` (create) | ✓ | ✓ (if webhooks configured) |
| `ticket.updated` | `Issue` (update) | ✓ | ✓ (if webhooks configured) |
| `ticket.deleted` | `Issue` (remove) | ✓ | ✓ (if webhooks configured) |
| `page.created` | `Document` (create) | ✓ | ✓ (if webhooks configured) |
| `page.updated` | `Document` (update) | ✓ | ✓ (if webhooks configured) |
| `page.deleted` | `Document` (remove) | ✓ | ✓ (if webhooks configured) |
| `comment.created` | `Comment` (create) | ✓ | ✓ (if webhooks configured) |
| `comment.updated` | `Comment` (update) | ✓ | ✓ (if webhooks configured) |
| `sprint.started` | `Cycle` update (`startsAt` set) | ✓ | ✓ (if webhooks configured) |
| `sprint.closed` | `Cycle` update (`completedAt` set) | ✓ | ✓ (if webhooks configured) |
| `project.created` | `Project` (create) | ✓ | ✓ (if webhooks configured) |
| `project.updated` | `Project` (update) | ✓ | ✓ (if webhooks configured) |
| `project.deleted` | `Project` (remove) | ✓ | ✓ (if webhooks configured) |
| `user.updated` | `User` (update) | ✓ | ✓ (if webhooks configured) |
| `agent_session.assigned` | `AgentSession` (app assigned as delegate) | ✓ | ✗ |
| `oauth_app.revoked` | `OAuthApp` revoked | ✓ | ✗ |

### Webhook Ingestion Pipeline (8 Steps)

1. Receive `POST /v1/plugins/linear/webhooks`
2. Verify HMAC-SHA256 (`Linear-Signature` header) with signing secret (OAuth App: `LINEAR_WEBHOOK_SECRET` env var; API Key: per-org signing secret from DB)
3. Resolve `org_id` from payload context
4. Normalize GraphQL event body → `UnifiedEventContract`
5. SHA-256 dedup check (`payload_hash`); also check `delivery_id`
6. `INSERT webhook_events`
7. Enqueue to Celery `webhooks` queue
8. Respond `200 OK`

### Idempotency

Linear provides a `delivery_id` per webhook delivery as an additional idempotency key alongside the SHA-256 `payload_hash`.

### Retry and Dead-Letter Strategy

| Layer | Strategy | Config |
|---|---|---|
| Platform webhook retry | 3 retries (1 min, 1 h, 6 h) | Platform-managed; ensure fast ACK |
| Celery task retry | Exponential backoff with jitter | `max_retries=5`, base=60 s, max=3600 s |
| RabbitMQ DLX | Dead-letter exchange for permanent failures | `x-dead-letter-exchange: ct.dlx`; TTL 86400000 ms |
| API client retry | `tenacity`: retry on 429/5xx | 3 attempts, exponential(1, 60) |

---

## API Design

### CognitivTrust Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/v1/plugins/{id}/oauth/install` | Return OAuth authorize URL (OAuth App only) |
| `POST` | `/v1/plugins/{id}/connect` | Connect (OAuth code or API key) |
| `DELETE` | `/v1/plugins/{id}/disconnect` | Disconnect and revoke tokens / clear key |
| `GET` | `/v1/plugins/{id}/checklist` | Health diagnostics |
| `POST` | `/v1/plugins/{id}/webhooks` | Inbound webhook receiver |
| `GET` | `/v1/plugins/{id}/projects` | List Linear teams |
| `GET` | `/v1/plugins/{id}/issues` | Search issues via GraphQL filter |
| `POST` | `/v1/plugins/{id}/issues` | Create a new issue |
| `PUT` | `/v1/plugins/{id}/issues/{key}` | Update issue fields |
| `POST` | `/v1/plugins/{id}/issues/{key}/transitions` | Change issue state |
| `GET` | `/v1/plugins/{id}/boards` | List custom views |
| `GET` | `/v1/plugins/{id}/sprints/{id}` | List cycles |
| `GET` | `/v1/plugins/{id}/sprint/{id}/issues` | Issues in a cycle |

---

## Data Models

### `plugin_configs` (Linear)

```json
{
  "workspace_id": "lin_ws_abc123",
  "workspace_name": "My Team",
  "workspace_url": "https://linear.app/myteam",
  "webhook_signing_key": "encrypted_signing_key",
  "teams": [
    { "id": "team_1", "name": "Engineering", "key": "ENG" },
    { "id": "team_2", "name": "Security", "key": "SEC" }
  ]
}
```

### Entity Mapping

| CT Concept | Linear |
|---|---|
| Project | Linear Team |
| Ticket/Issue | Linear Issue (`ENG-456`) |
| Page/Document | Linear Document |
| Comment | Issue Comment |
| Sprint/Cycle | Linear Cycle |
| Board/View | Linear Custom View |
| Label/Tag | Linear Label |
| Status | Linear State (custom workflow) |
| Priority | Linear Priority (0–4) |
| Attachment | Linear Attachment |

---

## Security

### Threat Model

| Threat | Mitigation | Severity |
|---|---|---|
| Webhook forgery | HMAC-SHA256 (`Linear-Signature`) with signing secret | Critical |
| Token/key theft from DB | Fernet encryption at rest | Critical |
| Cross-tenant data leak | `org_id` FK constraints; org_id resolved from payload | Critical |
| OAuth state tampering | Signed JWT state with expiry (OAuth App only) | High |
| Scope escalation | `admin` scope not requested; app uses minimum required scopes (OAuth App only) | Medium |
| Replay attacks | Timestamp validation (5-min window); `payload_hash` + `delivery_id` dedup | Medium |
| API key exposure | Key stored Fernet-encrypted; rotate immediately if suspected compromise | High |
| Service account deleted | Integration breaks; create new service account and reconnect (API Key only) | Medium |
| Linear team removed | Webhook notification; update teams in connection metadata | Medium |

### RBAC

| Action | Permission | Role |
|---|---|---|
| Connect integration | `plugins:connect` | Org Admin |
| Disconnect | `plugins:disconnect` | Org Admin |
| View status + checklist | `plugins:read` | Org Member |
| Read issues | `plugins:read` | Org Member |
| Create/update issues | `plugins:write` | Org Admin / Analyst |
| Configure webhook filters | `plugins:connect` | Org Admin |
| Trigger manual sync | `plugins:write` | Org Admin |

---

## Scalability & Performance

### Rate Limiting

| Platform Limit | CT Internal Limit | Handling |
|---|---|---|
| 5,000 req/hr (OAuth); leaky bucket | 50 req/min per org | Track `X-RateLimit-Requests-Remaining`; pause at 10% remaining |

### Caching

| Cache Key | TTL | Purpose |
|---|---|---|
| `linear:token:{org_id}` | ~24 hr access; refresh as needed | Access token cache (OAuth App only) |
| `linear:projects:{org_id}` | 15 min | Team list |
| `linear:fields:{org_id}` | 1 h | Custom field/state definitions |
| `linear:rate:{org_id}` | 1 min sliding window | Rate limit counter |
| `linear:sync_state:{org_id}` | No expiry | Last sync cursor/timestamp |

### Sync Strategy

| Type | Mechanism |
|---|---|
| **Primary** | Webhooks (real-time) |
| **Secondary** | GraphQL `updatedAt` filter poll every 15 min |
| **Full sync** | Admin-triggered; paginate all issues via Relay cursor |
| **Cursor** | Redis: `linear:sync_state:{org_id}` |

---

## Operations & Observability

### Monitoring

| Metric | Alert Threshold | Action |
|---|---|---|
| Webhook processing latency | p95 > 5 s | Scale workers; investigate payload |
| Webhook failure rate | > 5% in 5 min | Check platform status; review errors |
| Token refresh failures | Any occurrence | Alert admin; prompt org admin to reconnect (OAuth App only) |
| API rate limit hits (429) | > 10/min per org | Reduce sync frequency; backpressure |
| Queue depth | > 1000 messages | Scale workers |
| Sync lag | > 30 min | Check webhooks; trigger manual sync |
| DLQ depth | > 0 | Investigate; manual replay or discard |

---

## Environment Variables

```env
# === Linear Integration — OAuth App mode only ===
LINEAR_CLIENT_ID=your-linear-oauth-client-id
LINEAR_CLIENT_SECRET=your-linear-oauth-client-secret
LINEAR_OAUTH_CALLBACK_URL=https://api.yourdomain.com/v1/auth/oauth/linear/callback
LINEAR_WEBHOOK_SECRET=your-linear-webhook-signing-secret

# === Linear Integration — both modes ===
LINEAR_SYNC_INTERVAL_MINUTES=15
```

> **Note:** In API Key mode, no `LINEAR_*` environment variables are required. The API key and optional webhook signing secret are stored per-org in the database.

---

## Sub-pages

- [Overview & Features](./linear/overview.md)
- [User Guide](./linear/user-guide.md)
- [Setup Guide](./linear/setup.md)
- [Limitations](./linear/limitations.md)
- [Troubleshooting](./linear/troubleshooting.md)
