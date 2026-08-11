---
title: Notion — Limitations
tags: [notion, limitations, known-issues, rate-limit, gaps]
description: Known limitations of the Notion integration and available workarounds.
---

# Notion — Limitations

## API & Rate Limits

### 3 Requests Per Second Hard Limit
Notion enforces a strict **3 requests/second** rate limit per integration token. This is the most restrictive rate limit among all integrated platforms. Under bulk operations (mass page creation, large database queries), all API calls queue behind the token bucket.

**Impact:** Creating 30 pages takes a minimum of 10 seconds even with perfect code. Background jobs that fan out many API calls will be slow.

**Workaround:** Batch content into fewer, larger page create/update calls. Avoid triggering bulk Notion operations from AI agents in user-facing request paths — use background Celery tasks instead.

---

### No Bulk API
Notion does not offer a bulk create or batch API. Every page, database row, and block operation is a separate HTTP request.

**Workaround:** CognitivTrust groups related content into single page create calls with multiple blocks rather than creating many small pages.

---

## Access & Permissions

### Page-Level Access — Not Workspace-Wide
Notion's integration model requires **explicit page sharing**. The integration only sees pages and databases that users have specifically shared with the CognitivTrust integration. There is no way to grant global read access.

**Impact:** AI agents can only search and read content the Org Admin has explicitly shared. Unshared pages are invisible even if the OAuth user has access to them.

**Workaround:** Share a top-level parent page (e.g. a "CognitivTrust" page) — all child pages are automatically inherited. Document this requirement in the onboarding checklist.

### No Permission Inheritance from OAuth User
The integration's access is governed by what is shared with the integration bot, not the OAuth user's personal permissions. Even if the OAuth user is a workspace admin, the integration cannot see unshared content.

---

## Content Limitations

### Block Format — Not HTML
Notion uses its own block-based content model, not standard HTML. Pages created by CognitivTrust use Notion blocks (paragraph, heading, callout, code, etc.). Rich text formatting like tables has limited API support.

**Limitation:** Complex markdown tables and advanced Notion-native blocks (e.g. databases, synced blocks, formulas) cannot be created via the API.

**Workaround:** AI agents use supported blocks: `paragraph`, `heading_1/2/3`, `bulleted_list_item`, `numbered_list_item`, `code`, `callout`, `divider`. Complex structures are created via Notion's UI.

### No Page Body on Update — Append Only
The `update_page` API can update page properties (title, icon, etc.) but cannot replace the full body. Content updates are **append-only** via the blocks API.

**Impact:** AI agents that want to "rewrite" a page must archive the old page and create a fresh one, or append a new section marked with a timestamp.

**Workaround:** Naming convention — agents append dated sections (e.g. `## Update — 2026-05-20`) rather than replacing content.

### Notion Database Formulas — Read Only
Formula-type properties in Notion databases return computed values but cannot be set via the API — formulas are defined in the database schema.

### File Attachments — Not Supported
Uploading or reading file attachments (images, PDFs) is not implemented.

---

## Webhooks

### Webhooks Are in Beta
Notion's webhook system is officially in **public beta** as of 2026. It may have reliability issues, missing event types, or breaking changes.

**Workaround:** CognitivTrust treats Notion webhooks as supplemental and does not rely on them for critical workflows. On-demand API queries are the primary sync mechanism.

### Limited Webhook Event Types (Beta)
Not all Notion operations generate webhook events. Database row inserts, property changes, and some block updates may not trigger events.

### No Webhook Retry Guarantees
Notion's webhook delivery during beta does not guarantee at-least-once delivery.

---

## OAuth & Tokens

### Tokens Do Not Expire — and Cannot Be Refreshed
Notion access tokens are permanent but can be revoked. There is no refresh token mechanism. Once revoked, the only option is a full reconnect.

### One Workspace per Org
A single CognitivTrust org can connect only one Notion workspace. Multiple Notion workspaces are not supported.

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
