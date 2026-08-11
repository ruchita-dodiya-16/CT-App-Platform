---
title: Notion — Overview & Features
tags: [notion, knowledge-base, oauth, rest-api, webhook, rate-limiting]
description: What the Notion integration does, its capabilities, and how it fits into CognitivTrust.
---

# Notion Integration

!!! info "Public Integration — OAuth 2.0"
    Notion uses an OAuth 2.0 Public Integration flow. Access tokens do not expire. Webhooks are in beta and use per-org HMAC-SHA256 signing keys.

## What Does This Integration Do?

The Notion integration connects CognitivTrust to your Notion workspace so that AI agents can search pages, read databases, and create or update documentation — all programmatically. Notion serves as a flexible knowledge base where security runbooks, compliance checklists, and project documentation live alongside structured databases.

---

## Features

### Page & Content Management

| Capability | Details |
|---|---|
| **List pages** | Enumerate top-level pages and databases accessible to the integration |
| **Search pages** | Full-text search across all shared content |
| **Read pages** | Retrieve page blocks in Notion block format |
| **Create pages** | Create pages under any accessible parent page or database |
| **Update pages** | Update page title (properties) and append content blocks |
| **List comments** | Read all comments on a page |

### Database Operations

| Capability | Details |
|---|---|
| **Query databases** | Filter and sort Notion databases using Notion filter DSL |
| **Read database rows** | Treat database rows as structured data for AI context |

### Real-Time Sync

| Capability | Details |
|---|---|
| **Webhooks (beta)** | Notion pushes events on page and database changes |
| **Per-org webhook secret** | Each org has its own HMAC-SHA256 signing key |
| **Token bucket rate limiter** | Client-side rate limiting to stay within Notion's 3 req/s limit |

### Security & Compliance

| Capability | Details |
|---|---|
| **Encrypted tokens** | Access tokens stored Fernet-encrypted |
| **Per-org isolation** | Each org has its own token, rate limiter, and webhook key |
| **Page-level access** | Notion's access model is page-scoped — the integration only sees pages explicitly shared with it |

---

## Use Cases

- **Living security runbooks** — AI agent creates a Notion page for each new incident type and updates it as the incident evolves.
- **Compliance checklists** — Security policies mapped to Notion databases; CognitivTrust queries and updates compliance status rows.
- **Context injection** — Agents search Notion for service documentation before generating recommendations.
- **Weekly security summaries** — A weekly Notion page is automatically generated with new findings, closed tickets, and trend data.

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `notion` |
| **Category** | `knowledge_base` |
| **Base class** | `BaseKnowledgeBasePlugin` |
| **Auth** | OAuth 2.0 (Public Integration) |
| **API type** | Notion REST API v1 |
| **Rate limit** | 3 requests/second (client-side token bucket) |
| **Webhook secret** | Per-org HMAC-SHA256 key |
| **Token expiry** | Access tokens do not expire |

---

## See Also

- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
