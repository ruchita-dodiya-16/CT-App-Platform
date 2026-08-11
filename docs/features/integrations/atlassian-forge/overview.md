---
title: Atlassian (Jira + Confluence) — Overview & Features
tags: [atlassian, jira, confluence, forge, oauth, pat, platform, ticket-orchestration, knowledge-base]
description: What the Atlassian integration does, its capabilities, and how it fits into CognitivTrust.
---

# Atlassian (Jira + Confluence) Integration

!!! info "Admin setup required"
    Connecting Atlassian requires a CognitivTrust org admin with Jira/Confluence site admin privileges. See the [Setup Guide](setup.md) for the full process.

## What Does This Integration Do?

The Atlassian integration connects CognitivTrust to both **Jira** and **Confluence** simultaneously through a single connection. It enables AI agents to create and manage security tickets in Jira, search and create documentation in Confluence, and receive real-time events via webhooks — all without any manual handoff.

This is a **platform integration**: one connection covers both Jira ticket orchestration and Confluence knowledge base functionality, managed under a single set of credentials.

---

## Connection Modes

CognitivTrust supports three ways to connect Atlassian:

| Mode | Best for | Bot identity | Auth method |
|------|----------|-------------|-------------|
| **Cloud Forge (Recommended)** | Jira Cloud + Confluence Cloud | Named Forge bot user | Forge invocation token |
| **Cloud OAuth (Service Account)** | Jira Cloud + Confluence Cloud | Service account user | OAuth 2.0 |
| **Data Center (PAT)** | Jira/Confluence Data Center (self-hosted) | Service account user | Personal Access Token |

### Cloud Forge (Recommended)

CognitivTrust connects as a **dedicated Forge bot user** — an application identity that is not tied to any human Atlassian account. All Jira tickets and Confluence pages created by the integration appear under the "CognitivTrust" bot user.

- The bot identity persists regardless of admin turnover.
- Forge invocation tokens (FIT) are short-lived and verified on every request via HMAC.
- Works with Atlassian Cloud sites only.
- Requires a Jira/Confluence site admin to install the Forge app.

### Cloud OAuth (Service Account)

CognitivTrust connects using OAuth 2.0 credentials on behalf of a dedicated Atlassian service account. Actions appear under the service account user.

- Works with Atlassian Cloud.
- Requires creating and maintaining a dedicated Atlassian service account.
- Tokens are automatically refreshed.

### Data Center (PAT)

CognitivTrust connects using a Personal Access Token (PAT) for Jira/Confluence Data Center (self-hosted).

- Works on private networks and air-gapped environments.
- No OAuth app or Forge deployment required.
- Requires a dedicated service account with appropriate permissions.
- PAT must be rotated manually before expiry.

---

## Architecture

The Atlassian integration uses a **three-plugin architecture**:

- **`atlassian_forge`** (platform plugin, visible in UI) — manages the connection lifecycle, handles webhook routing, and dispatches events to the two internal plugins.
- **`atlassian_forge_jira`** (internal, hidden) — handles all Jira-specific ticket operations.
- **`atlassian_forge_confluence`** (internal, hidden) — handles all Confluence-specific page operations.

This architecture keeps Jira and Confluence logic cleanly separated while presenting a single connection to users and admins.

See [Architecture](architecture.md) for the full diagram and data flow details.

---

## Jira Capabilities

| Capability | Details |
|---|---|
| **Create tickets** | Open security findings, incidents, or tasks as Jira issues with project, issue type, summary, description, labels, and priority |
| **Read tickets** | Fetch issues by ID, JQL query, or project |
| **Update tickets** | Modify status, assignee, description, and fields |
| **List projects** | Enumerate accessible Jira projects |
| **Webhook events** | Receive real-time issue created, updated, deleted, and comment events (via Forge Remote) |

### Supported Issue Types

- Bug
- Task
- Story
- Subtask
- Custom issue types (if configured in the project)

---

## Confluence Capabilities

| Capability | Details |
|---|---|
| **Create pages** | Generate incident reports, runbooks, or policy documents in any accessible space |
| **Read pages** | Retrieve page content by ID or search |
| **Update pages** | Append content to existing pages or update properties |
| **Search content** | Full-text search across accessible spaces |
| **List spaces** | Enumerate accessible Confluence spaces |
| **Webhook events** | Receive real-time page created and updated events |

---

## Use Cases

- **Automated security ticketing** — AI agent converts CVE, SAST, or incident findings into Jira issues with correct priority, project assignment, and labelling.
- **Incident documentation** — At incident start, a Confluence page is automatically created and updated as the incident evolves.
- **Compliance runbooks** — Security policies and SOPs are created and indexed in Confluence; AI agents query them for real-time guidance.
- **State-driven remediation** — When a Jira issue is closed, CognitivTrust marks the linked finding as remediated.
- **Context injection** — Before generating recommendations, AI agents search Confluence for architecture and service documentation.

---

## Security & Compliance

| Feature | Details |
|---|---|
| **Encrypted credentials** | PATs and OAuth tokens stored Fernet-encrypted at rest |
| **Per-org isolation** | Each org has its own credential, rate bucket, and event routing |
| **FIT verification** | In Forge mode, every invocation token is cryptographically verified (HMAC-SHA256) |
| **No admin scope** | Only the minimum permissions required are requested |
| **Short-lived tokens** | Forge invocation tokens have a short TTL; OAuth tokens auto-refresh |

---

## Setup Requirements

| Mode | Role | Responsibility |
|------|------|---------------|
| **Cloud Forge** | Platform engineer | Deploy and register the Forge app, set environment variables |
| **Cloud Forge** | CognitivTrust org admin | Initiate the connection from Settings → Integrations |
| **Cloud Forge** | Jira/Confluence site admin | Install the Forge app and grant bot user permissions |
| **Cloud OAuth** | Platform engineer | Create service account, configure OAuth, set env vars |
| **Cloud OAuth** | CognitivTrust org admin | Initiate OAuth flow from Settings → Integrations |
| **Data Center (PAT)** | Jira/Confluence admin | Create service account, generate PAT, grant permissions |
| **Data Center (PAT)** | CognitivTrust org admin | Enter PAT and instance URL in Settings → Integrations |

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `atlassian_forge` |
| **Category** | `platform` |
| **Internal Jira plugin** | `atlassian_forge_jira` (`ticket_orchestration`) |
| **Internal Confluence plugin** | `atlassian_forge_confluence` (`knowledge_base`) |
| **Auth (Cloud Forge)** | Forge Invocation Token (FIT) |
| **Auth (Cloud OAuth)** | OAuth 2.0 service account |
| **Auth (Data Center)** | Personal Access Token (PAT) |
| **Credential type** | `forge_system_token` |

---

## See Also

- [Setup Guide](setup.md)
- [Operational Runbook](atlassian-setup-runbook.md)
- [User Guide](user-guide.md)
- [Architecture](architecture.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises PAT Setup](../atlassian/on-prem-pat.md)
