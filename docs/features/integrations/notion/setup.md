---
title: Notion — Setup Guide
tags: [notion, setup, developer, oauth, rest-api, webhook, rate-limiting, environment-variables]
description: Platform engineering setup guide for the Notion integration — OAuth app, rate limiting, webhooks, env vars, and local dev.
---

# Notion — Setup Guide

This guide is for **platform engineers** configuring the Notion integration.

---

## Prerequisites

- Notion workspace with admin access
- CognitivTrust backend reachable over HTTPS
- For local development: ngrok

---

## Part 1 — Create the Notion Public Integration

1. Go to [notion.so/my-integrations](https://www.notion.so/my-integrations).
2. Click **New integration**.
3. Fill in:
    - **Name:** `CognitivTrust`
    - **Associated workspace:** your workspace
    - **Type:** **Public** (required for OAuth — Internal integrations do not support OAuth)
4. Under **Capabilities**, enable:
    - Read content
    - Update content
    - Insert content
    - Read comments
5. Under **OAuth Domain & URIs**, set:
    - **Redirect URI:** `https://api.yourdomain.com/v1/auth/oauth/notion/callback`
    - For local dev: `https://<ngrok-id>.ngrok-free.app/v1/auth/oauth/notion/callback`
6. Click **Save** and copy:
    - **OAuth client ID**
    - **OAuth client secret**

!!! note "Public vs Internal"
    **Public** integrations use OAuth (multi-tenant). **Internal** integrations use a fixed token and are single-workspace. CognitivTrust requires Public integrations.

!!! warning "Page sharing is mandatory"
    Notion does **not** grant workspace-wide access at OAuth time. After connecting, users must manually share each page or database with the integration: open the page in Notion → click **•••** menu → **Connections** → select the CognitivTrust integration. Only shared pages/databases are visible to the API. The `list_spaces` and `search_content` methods will return empty results until at least one page is shared.

---

## Part 2 — Environment Variables

```env
NOTION_CLIENT_ID=your-notion-oauth-client-id
NOTION_CLIENT_SECRET=your-notion-oauth-client-secret
NOTION_OAUTH_CALLBACK_URL=https://api.yourdomain.com/v1/auth/oauth/notion/callback
```

Notion access tokens **do not expire**, so there is no webhook secret env var needed globally — the per-org webhook secret is generated and stored at connect time.

---

## Part 3 — Rate Limiting Architecture

Notion enforces a limit of **3 requests per second** per integration. CognitivTrust implements a client-side **Token Bucket** rate limiter in `_NotionApiClient`:

```python
class _TokenBucket:
    rate = 3        # tokens per second
    capacity = 10   # burst capacity
```

All API calls go through `self._throttle()` which blocks when the bucket is empty. This prevents `429 Too Many Requests` under normal usage. For burst loads (bulk page creation), the limiter queues requests automatically.

---

## Part 4 — Webhook Setup (Beta)

Notion webhooks are in **public beta** as of 2026. To enable them:

1. In your Notion integration settings, navigate to **Webhooks**.
2. Add the endpoint: `https://api.yourdomain.com/v1/plugins/notion/webhooks`
3. Notion provides a signing secret — store it per-org in `provider_data.webhook_secret`.
4. Select event types: `page.created`, `page.updated`, `database.updated`, `comment.created`
5. Click **Save**.

!!! warning "Webhooks are beta — not production-critical"
    Notion's webhook system is still in beta. CognitivTrust treats Notion webhooks as supplemental — the primary sync mechanism is on-demand API calls. Do not rely solely on webhooks for critical workflows.

---

## Part 5 — Local Development

### Expose localhost

```bash
ngrok http 8000
# e.g. https://abc123.ngrok-free.app
```

Update the Notion integration redirect URI to include the ngrok URL.

### Start backend and workers

```bash
uvicorn backend.api.app:app --reload --port 8000
celery -A backend.celery_app worker -Q webhooks,default -l info
```

### Test OAuth flow

1. Open `http://localhost:5173/settings/integrations`
2. Click **Connect** on Notion
3. Select pages to share in Notion → **Allow access**
4. Green dot appears on Notion tile in CognitivTrust

### Test webhook (beta)

```bash
PAYLOAD='{"type":"page.updated","page":{"id":"abc123","title":"Test"}}'
WEBHOOK_SECRET="<stored-webhook-secret>"
SIG=$(echo -n "$PAYLOAD" | openssl dgst -sha256 -hmac "$WEBHOOK_SECRET" -hex | cut -d' ' -f2)

curl -X POST http://localhost:8000/v1/plugins/notion/webhooks \
  -H "Content-Type: application/json" \
  -H "X-Notion-Signature: sha256=$SIG" \
  -d "$PAYLOAD"
```

---

## Part 6 — Deployment Checklist

- [ ] `NOTION_CLIENT_ID` and `NOTION_CLIENT_SECRET` set in secrets manager
- [ ] `NOTION_OAUTH_CALLBACK_URL` set and matches Notion integration
- [ ] Backend HTTPS reachable from Notion's servers
- [ ] Celery `webhooks` queue workers running
- [ ] Rate limiter token bucket configured (default 3 req/s)
- [ ] Health check passes: `GET /v1/plugins/notion/checklist`

---

## Implementation Reference

### Plugin file layout

```
backend/plugins/knowledge_base/notion/
└── plugin.py    # NotionPlugin — OAuth + Token Bucket rate limiter + page/db CRUD + webhooks
```

### Key plugin methods

| Method | Purpose |
|---|---|
| `connect(org_id, config)` | OAuth code exchange; stores token; verifies workspace access |
| `disconnect(org_id)` | Removes credential entry (no webhook to delete — Notion manages them) |
| `health_check(org_id)` | Calls `GET /v1/users/me` to verify token |
| `list_spaces(org_id)` | Returns top-level shared pages and databases |
| `search_pages(org_id, query)` | Notion search API with text filter |
| `get_page(org_id, page_id)` | Fetches page properties and block children |
| `create_page(org_id, parent_id, title, blocks)` | Creates a page with rich text blocks |
| `update_page(org_id, page_id, title, blocks)` | Updates title and appends new blocks |
| `list_comments(org_id, page_id)` | Lists all comments on a page |
| `query_database(org_id, database_id, filter)` | Queries a Notion database with a filter object |

### Notion API base URL

```
https://api.notion.com/v1
Authorization: Bearer {access_token}
Notion-Version: 2022-06-28
```

### provider_data schema

```json
{
  "workspace_id": "ws_abc123",
  "workspace_name": "Acme Corp",
  "workspace_icon": "https://...",
  "bot_id": "bot_abc123",
  "owner_type": "user",
  "webhook_secret": "<encrypted>"
}
```

### Block format for page creation

```json
{
  "object": "block",
  "type": "paragraph",
  "paragraph": {
    "rich_text": [
      { "type": "text", "text": { "content": "Hello from CognitivTrust" } }
    ]
  }
}
```

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
