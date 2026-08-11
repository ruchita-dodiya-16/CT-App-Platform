---
title: Plugin System — API Reference
tags: [plugin, api, rest, webhook, connect, disconnect, checklist, ide, vcs, chat]
---

# Plugin System — API Reference

Base path: `/v1/plugins/`

All endpoints require a valid JWT and org membership. Plugin management requires `plugins:write` permission.

---

## Core Endpoints (All Plugins)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins` | List all available plugins |
| GET | `/v1/plugins/{plugin_id}` | Get plugin metadata and capabilities |
| POST | `/v1/plugins/{plugin_id}/connect` | Connect plugin for an organization |
| DELETE | `/v1/plugins/{plugin_id}/disconnect` | Disconnect plugin |
| POST | `/v1/plugins/{plugin_id}/test` | Health check |
| POST | `/v1/plugins/{plugin_id}/webhooks` | Receive webhook event (public, uses `?org_id=`) |
| GET | `/v1/plugins/{plugin_id}/checklist` | Run integration diagnostic checklist |

### List Plugins

```http
GET /v1/plugins
Authorization: Bearer <token>
```

> **Note**: Plugins with `status: "internal"` are filtered from this response at the API layer. Internal plugins (e.g. `atlassian_forge_jira`, `atlassian_forge_confluence`) are managed by a parent shared plugin and are never visible in the frontend or API responses.

**Response:**
```json
{
  "plugins": [
    {
      "id": "github",
      "name": "GitHub",
      "description": "Version control, pull requests, and webhooks via GitHub App",
      "category": "version_control",
      "capabilities": ["app_install", "webhooks", "fetch_repos", "fetch_branches", "clone_repo", "list_pull_requests", "verify_token"],
      "credential_type": "app_key",
      "supports_refresh": true,
      "order": 10,
      "status": "available",
      "icon_url": "/static/plugin-icons/github.svg",
      "color": "#181717",
      "icon_needs_light_bg": true,
      "admin_required": true,
      "admin_note": "Requires GitHub organization admin to install the GitHub App.",
      "connect_flow": {
        "type": "app_install",
        "button_label": "Install GitHub App",
        "button_icon": "external_link",
        "admin_warning": {
          "title": "GitHub Organization Admin Required",
          "message": "..."
        }
      },
      "scopes_display": [
        { "scope": "Repository access", "description": "Read access to code and metadata" }
      ],
      "setup_sections": [
        { "type": "app_installations" },
        { "type": "repositories" }
      ],
      "config_schema": {},
      "connection": { "connected": true }
    }
  ],
  "count": 10,
  "categories": [
    { "key": "version_control", "label": "Version Control", "icon": "git_branch", "order": 10, "description": "Source code hosting and version control systems." },
    { "key": "ide", "label": "IDE & Code Editors", "icon": "code", "order": 20, "description": "..." },
    { "key": "chat", "label": "Communication", "icon": "message_square", "order": 30, "description": "..." },
    { "key": "ticket_orchestration", "label": "Project Management", "icon": "kanban", "order": 40, "description": "..." },
    { "key": "knowledge_base", "label": "Knowledge Base", "icon": "book_open", "order": 50, "description": "..." },
    { "key": "deployment", "label": "Deployment", "icon": "rocket", "order": 60, "description": "..." }
  ]
}
```

The `categories` array is always present and sorted by `order`. It provides display labels and icons for grouping plugins in the UI. Plugin metadata is driven by `manifest.json` files — see the [Developer Guide](developer-guide.md#plugin-manifest-manifestjson) for the full manifest schema.

### Connect Plugin

```http
POST /v1/plugins/{plugin_id}/connect
Authorization: Bearer <token>
Content-Type: application/json

{
  "org_id": 7,
  "config": {}
}
```

For OAuth-based plugins, this initiates the OAuth flow. The response contains a `redirect_url` to send the user to.

### Checklist

```http
GET /v1/plugins/{plugin_id}/checklist?org_id={org_id}
Authorization: Bearer <token>
```

**Response:**
```json
{
  "checks": [
    { "name": "connection_active", "status": "pass", "message": "Plugin is connected" },
    { "name": "credential_valid", "status": "pass", "message": "Token is valid" },
    { "name": "webhook_configured", "status": "warn", "message": "No webhook found for this repo" },
    { "name": "can_list_repos", "status": "pass", "message": "Listed 5 repositories" }
  ]
}
```

**Status values**: `pass`, `warn`, `fail`, `info`

---

## IDE Endpoints (BaseIDEPlugin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/v1/plugins/{id}/setup/complete` | Browser OAuth handoff — mark nonce resolved, issue API key |
| GET | `/v1/plugins/{id}/setup/poll` | Poll for API key by nonce (`?nonce=<uuid>`) |
| POST | `/v1/plugins/{id}/token/refresh` | Rotate API key |
| POST | `/v1/plugins/{id}/heartbeat` | Session heartbeat |
| POST | `/v1/plugins/{id}/session/end` | Explicitly end a session |
| GET | `/v1/plugins/{id}/sessions` | List active sessions for org |
| GET | `/v1/plugins/{id}/hooks` | Get hook configuration |
| GET | `/v1/plugins/ide/all-hooks` | Get hook config for all connected IDE plugins |

### Poll for API Key

```http
GET /v1/plugins/{id}/setup/poll?nonce=<uuid>
Authorization: Bearer <token>
```

**Response (pending):**
```json
{ "status": "pending" }
```

**Response (resolved):**
```json
{
  "status": "complete",
  "token": "<api-key>",
  "expires_at": "2026-05-15T10:00:00Z"
}
```

---

## VCS Endpoints (BaseVCSPlugin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins/{id}/repos` | List repositories |
| GET | `/v1/plugins/{id}/branches` | List branches |
| GET | `/v1/plugins/{id}/pulls` | List pull requests |
| GET | `/v1/plugins/{id}/organizations` | List provider organizations |
| GET | `/v1/plugins/{id}/projects` | List projects |
| GET | `/v1/plugins/{id}/webhooks/config` | Get webhook configuration info |

---

## Chat Endpoints (BaseChatPlugin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins/{id}/channels` | List channels |
| POST | `/v1/plugins/{id}/send-message` | Send a message |
| POST | `/v1/plugins/{id}/send-notification` | Send a notification |
| GET | `/v1/plugins/{id}/chat-config` | Get chat configuration (notification channel, etc.) |
| PATCH | `/v1/plugins/{id}/chat-config` | Update chat configuration |

---

## Ticket Endpoints (BaseTicketPlugin only)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/v1/plugins/{id}/projects` | List ticket projects |

---

## Webhook Ingestion

Webhook payloads from external services are received at:

```http
POST /v1/plugins/{plugin_id}/webhooks?org_id={org_id}
Content-Type: application/json

{ ...provider-specific payload... }
```

The endpoint:
1. Verifies the webhook signature (if configured)
2. Deduplicates by `payload_hash` within a 1-hour window
3. Persists to `webhook_events`
4. Dispatches a Celery task for async processing

---

## See Also

- [Plugin System Overview](overview.md)
- [Plugin Developer Guide](developer-guide.md)
- [Plugin Troubleshooting](troubleshooting.md)
