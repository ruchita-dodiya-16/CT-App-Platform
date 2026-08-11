# Atlassian Integration — Architecture

## Overview

The Atlassian integration uses a **three-plugin architecture** to achieve clean separation between the user-facing connection management and the product-specific logic.

```
┌─────────────────────────────────────────────────────────────────┐
│                    CognitivTrust Platform                        │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │   AtlassianForgePlugin  (platform/atlassian_forge)       │   │
│  │   plugin_id: atlassian_forge  |  status: available       │   │
│  │   ──────────────────────────────────────────────────     │   │
│  │   • Visible in frontend                                  │   │
│  │   • Handles 3 connection modes via deployment_picker     │   │
│  │   • Verifies FIT tokens                                  │   │
│  │   • Caches appSystemTokens (in-memory)                   │   │
│  │   • Routes events to internal plugins                    │   │
│  │   • Syncs internal plugin rows on connect/disconnect     │   │
│  └────────────┬──────────────────────────┬───────────────────┘  │
│               │ sync                     │ sync                 │
│               ▼                          ▼                       │
│  ┌─────────────────────┐    ┌──────────────────────────────┐    │
│  │ AtlassianForgeJira  │    │ AtlassianForgeConfluence      │    │
│  │ ticket_orchestration│    │ knowledge_base               │    │
│  │ status: internal    │    │ status: internal             │    │
│  │ ─────────────────── │    │ ────────────────────────     │    │
│  │ • Hidden from UI    │    │ • Hidden from UI             │    │
│  │ • create_ticket()   │    │ • create_page()              │    │
│  │ • fetch_tickets()   │    │ • search_pages()             │    │
│  │ • list_projects()   │    │ • get_page()                 │    │
│  │ • JiraClient        │    │ • ConfluenceClient           │    │
│  └─────────────────────┘    └──────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
             │                              │
             ▼                              ▼
┌──────────────────────────┐  ┌─────────────────────────────────┐
│ Jira Cloud REST API      │  │ Confluence Cloud REST API        │
│ (as bot user / svc acct) │  │ (as bot user / svc acct)        │
└──────────────────────────┘  └─────────────────────────────────┘
```

---

## Plugin Structure

### Shared Plugin (`atlassian_forge`)

| File | Purpose |
|------|---------|
| `plugin.py` | `AtlassianForgePlugin` — connection lifecycle, webhook routing, internal sync |
| `manifest.json` | UI manifest with deployment_picker (3 options) |
| `fit_verifier.py` | `ForgeInvocationVerifier` — JWT FIT verification |
| `token_manager.py` | `ForgeTokenManager` — in-memory appSystemToken cache with TTL |
| `event_normalizer.py` | `ForgeEventNormalizer` — Forge events → CognitivTrust internal format |
| `app/` | Atlassian Forge app (`manifest.yml`, `src/index.js`) — remote-only shim |

### Internal Jira Plugin (`atlassian_forge_jira`)

| File | Purpose |
|------|---------|
| `plugin.py` | `AtlassianForgeJiraPlugin` — ticket operations |
| `client.py` | `JiraClient` — REST API wrapper (Forge/OAuth/PAT) |
| `events.py` | Jira event processing (issue created/updated/deleted) |
| `manifest.json` | `status: internal` — hidden from API list endpoint |

### Internal Confluence Plugin (`atlassian_forge_confluence`)

| File | Purpose |
|------|---------|
| `plugin.py` | `AtlassianForgeConfluencePlugin` — page operations |
| `client.py` | `ConfluenceClient` — REST API wrapper (Forge/OAuth/PAT) |
| `events.py` | Confluence event processing (page created/updated/deleted) |
| `manifest.json` | `status: internal` — hidden from API list endpoint |

---

## Forge App Manifest (Remote)

The Forge app in `backend/plugins/platform/atlassian_forge/app/` does not run product logic in Forge. It declares:

- **`remotes`** — base URL of the CognitivTrust API
- **`modules.trigger`** — AVI event subscriptions with `endpoint: <key>` (string reference)
- **`modules.endpoint`** — maps each key to `remote` + `route.path` + optional `auth.appSystemToken`
- **`modules.scheduledTrigger`** — hourly heartbeat to refresh the in-memory token cache

Example pattern:

```yaml
modules:
  trigger:
    - key: jira-issue-events
      endpoint: wh-main
      events:
        - avi:jira:created:issue
        - avi:jira:updated:issue
  endpoint:
    - key: wh-main
      remote: cognitivtrust
      route:
        path: /v1/plugins/atlassian_forge/webhooks
      auth:
        appSystemToken:
          enabled: true
```

Required manifest scope for system tokens: `read:app-system-token`.

---

## Connection Flow

### Cloud Forge Mode

```
1. Admin installs Forge app on Atlassian Cloud site
   └── Forge → POST /v1/plugins/atlassian_forge/webhooks
       Authorization: Bearer <FIT>
       x-forge-oauth-system: <appSystemToken>  (when enabled in manifest)
       Body: { "eventType": "avi:forge:installed:app", "id": "<installation-id>", ... }
   └── Backend stores pending_installation in plugin_configs[org=0]

2. Admin connects in CognitivTrust UI
   └── POST /v1/plugins/atlassian_forge/connect
       {deployment_type: "cloud_forge", installation_id: "ari:..."}
   └── AtlassianForgePlugin._connect_cloud_forge()
       ├── Persists own row with forge_installation_id
       └── _sync_internal_plugins() → creates atlassian_forge_jira + atlassian_forge_confluence rows

3. Jira event fires (e.g. issue created)
   └── Forge → POST /v1/plugins/atlassian_forge/webhooks
       Authorization: Bearer <FIT>
       x-forge-oauth-system: <appSystemToken>
       Body: { "eventType": "avi:jira:created:issue", "issue": { ... } }
   └── resolve_event_type() — uses payload.eventType (AVI); legacy x-forge-event-type supported in tests
   └── verify_webhook_signature() — ForgeInvocationVerifier validates FIT
   └── Token stored in ForgeTokenManager (in-memory)
   └── resolve_org_id() — FIT installation_id → org_id lookup
   └── handle_webhook() — ForgeEventNormalizer.normalize() → NormalizedEvent
   └── AtlassianForgeJiraPlugin.process_normalized_event()

4. CognitivTrust creates Jira issue
   └── AtlassianForgeJiraPlugin.create_ticket()
   └── JiraClient._get_token() → ForgeTokenManager.get_token(installation_id)
   └── POST to Jira Cloud REST API with appSystemToken
```

### Cloud OAuth Mode

```
1. Admin clicks "Connect via OAuth" in CognitivTrust
   └── GET /v1/auth/oauth/atlassian_forge/login → Atlassian authorization
   └── Admin authenticates as service account
   └── GET /v1/auth/oauth/atlassian_forge/callback?code=...
   └── AtlassianForgePlugin.exchange_oauth_code() → access_token + refresh_token
   └── POST /v1/plugins/atlassian_forge/connect {access_token, refresh_token}
   └── AtlassianForgePlugin._connect_cloud_oauth() → persists tokens + syncs internal plugins

2. API calls use stored OAuth token
   └── JiraClient/ConfluenceClient reads access_token from plugin_configs
   └── Refresh flow via base class ensure_credential_valid()
```

### Data Center (PAT) Mode

```
1. Admin fills form: instance_url + PAT
   └── POST /v1/plugins/atlassian_forge/connect
       {deployment_type: "data_center", instance_url, pat, products}
   └── AtlassianForgePlugin._connect_data_center()
       ├── Validates PAT via GET /rest/api/2/myself
       ├── Persists PAT in plugin_configs.access_token (encrypted at rest)
       └── Syncs internal plugins with instance_url in provider_data

2. API calls use PAT
   └── JiraClient/ConfluenceClient reads access_token + instance_url
   └── All requests go to Data Center REST API
```

---

## Internal Plugin Sync

When `AtlassianForgePlugin.connect()` succeeds, it immediately calls
`_sync_internal_plugins()` which upserts `plugin_configs` rows for:

- `atlassian_forge_jira` (category: `ticket_orchestration`)
- `atlassian_forge_confluence` (category: `knowledge_base`)

Both internal rows contain the same `provider_data` as the shared plugin,
including `forge_installation_id` (Forge mode), OAuth tokens (OAuth mode),
or instance URL + PAT (DC mode).

This design allows:

- The platform to discover connected ticket/KB plugins by category lookup
  without the user configuring each product separately
- Product-specific operations to be isolated in dedicated plugin classes
- The shared plugin to be the single connection management point

---

## Hidden Plugin Mechanism

The two internal plugins have `status: "internal"` in their `manifest.json`.
The `GET /v1/plugins` endpoint filters out all plugins with this status:

```python
plugins = [
    p for p in PluginRegistry.list_all()
    if not (getattr(p, "_manifest", None) and p._manifest.status == "internal")
]
```

This filtering happens at the backend API layer — no client-side logic needed.

---

## Security Design

| Concern | Mitigation |
|---------|------------|
| Forge event authenticity | FIT JWT verification with `FORGE_REMOTE_SIGNING_SECRET` (HS256) |
| Token storage | `appSystemToken` never persisted to DB — in-memory only with TTL |
| Token logging | Tokens are never included in log statements |
| OAuth tokens | Stored encrypted at rest in `plugin_configs.access_token` |
| PAT storage | Stored encrypted at rest in `plugin_configs.access_token` |
| Webhook signature | OAuth/PAT modes use HMAC-SHA256 with `JIRA_WEBHOOK_SECRET` |
| Internal plugin visibility | `status: internal` → filtered from API before reaching frontend |
| Clock drift | FIT verification allows 30 s leeway; requires server time sync |

---

## Database Schema

The `plugin_configs` table stores three rows per connected Atlassian org:

| `plugin_id` | `category` | `forge_installation_id` | Notes |
|-------------|------------|------------------------|-------|
| `atlassian_forge` | `platform` | `ari:cloud:...` | Main visible plugin |
| `atlassian_forge_jira` | `ticket_orchestration` | `ari:cloud:...` | Internal — synced automatically |
| `atlassian_forge_confluence` | `knowledge_base` | `ari:cloud:...` | Internal — synced automatically |

The `forge_installation_id` column is indexed with a partial index
(`WHERE forge_installation_id IS NOT NULL`) for O(log n) webhook routing.
