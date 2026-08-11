---
title: Linear — Overview & Features
tags: [linear, ticket-orchestration, graphql, oauth, api-key, webhook, app-only]
description: What the Linear integration does, its capabilities, and how it fits into CognitivTrust.
---

# Linear Integration

> **Admin setup required:** Connecting Linear requires a CognitivTrust org admin. See the [Setup Guide](setup.md) for the full process.

## What Does This Integration Do?

The Linear integration connects CognitivTrust to your Linear workspace so that security issues, engineering tasks, and cycle data flow automatically between the two platforms. AI agents can open and update Linear issues, query cycle progress, and receive real-time push events via Linear webhooks — without any manual handoff.

CognitivTrust supports two connection modes: **OAuth App** (recommended for cloud deployments) and **API Key** (recommended for on-premises or air-gapped environments).

---

## Connection Modes

### OAuth App (Recommended for Cloud)

CognitivTrust connects as an **application (bot identity)**. All issues, comments, and updates appear in Linear as authored by the **CognitivTrust app user** — not as any individual team member.

- The connection persists independently of any individual's Linear account.
- One connection covers the entire CognitivTrust organisation.
- Agent Session events (delegate assignments, @mentions) are supported.
- Tokens expire approximately every 24 hours and are automatically refreshed.
- Requires: Linear workspace admin approval + CognitivTrust org admin setup.

### API Key (On-Prem / Manual)

CognitivTrust connects using a Linear Personal API key belonging to a **dedicated service account**. All issues and comments appear in Linear as authored by that service account user.

- No OAuth app, callback URL, or platform-level environment variables required.
- Works on private networks and air-gapped environments.
- API keys do not expire; no automatic refresh.
- Agent Session events are not available in this mode.
- Webhooks are optional and must be configured manually.
- Requires: CognitivTrust org admin setup only.

### Side-by-Side Comparison

| | OAuth App | API Key |
|---|---|---|
| **Bot identity** | CognitivTrust application | Service account user |
| **Token expiry** | ~24h, auto-refreshed | Never expires |
| **Agent Session events** | Supported | Not available |
| **OAuthApp revoked events** | Supported | Not available |
| **Webhooks** | Configured at OAuth app level (global) | Manual, per-org webhook secret |
| **Network requirements** | Backend must be reachable by Linear | Works on private/air-gapped networks |
| **Admin requirements** | CognitivTrust org admin + Linear workspace admin | CognitivTrust org admin only |

---

## Setup Requirements

| Mode | Role | Responsibility |
|------|------|---------------|
| **OAuth App** | Platform engineer | Configures the Linear OAuth app and backend environment variables |
| **OAuth App** | CognitivTrust org admin | Initiates the OAuth flow from Settings → Integrations |
| **OAuth App** | Linear workspace admin | Approves the app install and grants team access |
| **API Key** | CognitivTrust org admin | Enters the API key and optional webhook secret in Settings → Integrations |

---

## Features

### Issue Management

| Capability | Details |
|---|---|
| **Read issues** | Fetch issues by ID, team, label, or full-text search |
| **Create issues** | Open security findings as Linear issues with labels, priority, and estimates |
| **Update issues** | Modify title, description, state, assignee, and priority |
| **List states** | Enumerate workflow states per team |
| **Search issues** | Full-text search across all accessible teams |

### Team & Cycle Metrics

| Capability | Details |
|---|---|
| **List teams** | Enumerate all Linear teams the integration has access to |
| **List cycles** | Active and past cycles (Linear's equivalent of sprints) |
| **Cycle issues** | Fetch all issues in a specific cycle |

### Real-Time Sync

| Capability | OAuth App | API Key |
|---|---|---|
| **Issue events** (create/update/delete) | Supported | Supported (webhooks optional) |
| **Comment events** | Supported | Supported (webhooks optional) |
| **Cycle events** | Supported | Supported (webhooks optional) |
| **Agent Session events** | Supported | Not available |
| **OAuthApp revoked events** | Supported | Not available |
| **Webhook verification** | HMAC-SHA256 (OAuth app signing secret) | HMAC-SHA256 (per-org signing secret, optional) |

### Security & Compliance

| Capability | Details |
|---|---|
| **OAuth 2.0** | Server-side Authorization Code flow (OAuth App mode only) |
| **Encrypted credentials** | Access tokens and API keys stored Fernet-encrypted at rest |
| **Per-org isolation** | Each org has its own credential, rate bucket, and webhook verification key |
| **No admin scope** | The `admin` scope is not requested in OAuth App mode |

---

## Token Lifecycle

### OAuth App

Linear access tokens expire approximately every 24 hours. CognitivTrust automatically refreshes tokens using rotating refresh tokens, so normal operation is uninterrupted. If a refresh fails (for example, if the app is revoked in Linear), the integration will enter a degraded state and an org admin must reconnect.

### API Key

Personal API keys do not expire. The integration will continue to work as long as the service account exists and the API key has not been revoked in Linear. If the service account is deleted or the key is revoked, a CognitivTrust org admin must generate a new key and reconnect.

---

## Use Cases

- **Security backlog management** — AI agent converts CVE/SAST findings into Linear issues, assigns them to the security team, and sets the priority.
- **Cycle security coverage** — Pull open security issues per cycle into the CognitivTrust dashboard for sprint health reporting.
- **State-driven remediation** — When a Linear issue moves to "Done", CognitivTrust marks the linked finding as remediated.
- **Cross-team routing** — AI agent creates issues in the correct Linear team based on the service owner mapping.
- **Agent Sessions** (OAuth App mode) — CognitivTrust can be assigned as a delegate on Linear issues via the Agent Sessions feature, receiving and processing those events in real time.

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `linear` |
| **Category** | `ticket_orchestration` |
| **Base class** | `BaseTicketPlugin` |
| **Auth** | OAuth 2.0 (app-only) or Personal API Key |
| **API type** | GraphQL (Linear API v1) |
| **Pagination** | Relay cursor (GraphQL) |

---

## See Also

- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
