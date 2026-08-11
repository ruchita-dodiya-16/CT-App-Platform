---
title: Integrations Overview
tags: [integrations, github, slack, atlassian, jira, confluence, linear, notion, azure-devops, cursor, claude-code, plugin, webhook]
---

# Integrations

## What Is This Feature?

Integrations connect CognitivTrust to the tools your team already uses. Each integration is a plugin that registers capabilities, manages credentials, processes webhooks, and exposes data to the platform. The integration UI is fully dynamic — all screens, connect flows, setup guides, and configuration panels are driven by backend `manifest.json` files, so adding a new integration requires zero frontend changes.

---

## Credential Types

| Credential Type | Examples | Notes |
|----------------|---------|-------|
| `forge_system_token` | Atlassian (Forge mode) | Bot identity token from Forge invocations — never persisted |
| `oauth` | Azure DevOps, Slack, Atlassian (OAuth mode), Linear, Notion | User authorizes via browser redirect |
| `pat` | Atlassian Data Center, GitHub (on-prem) | Personal Access Token — entered directly |
| `app_private_key` | GitHub | App-based installation — short-lived installation tokens |
| `bot_token` | Slack | Static bot token after OAuth install |
| `api_key` | Cursor, Claude Code | Long-lived key stored per-user in DB |

---

## Plugin Categories

| Category | Purpose | Integrations |
|----------|---------|-------------|
| **Platform** | Unified connectors spanning multiple products | Atlassian (Jira + Confluence) |
| **Version Control** | Repository access, PR events, code review | GitHub, Azure DevOps |
| **Chat** | Governance alerts, team notifications | Slack |
| **IDE** | Editor extensions, AI agent hooks, governance | Cursor, Claude Code |
| **Ticket Orchestration** | Security ticket creation and tracking | Linear *(Atlassian Jira via platform plugin)* |
| **Knowledge Base** | Wiki pages, runbooks, documentation | Notion *(Atlassian Confluence via platform plugin)* |

---

## Available Integrations

### Platform Integrations

| Integration | Auth | Key Features |
|---|---|---|
| **[Atlassian (Jira + Confluence)](atlassian-forge/overview.md)** | Forge bot / OAuth 2.0 / PAT | Covers Jira + Confluence in one connection; three deployment modes (Cloud Forge, Cloud OAuth, Data Center PAT) |

### Version Control

| Integration | Auth | Key Features |
|---|---|---|
| **[GitHub](github/overview.md)** | GitHub App (cloud) / Fine-grained PAT (on-prem) | PR analysis pipeline, multi-org support, webhook events, short-lived installation tokens |
| **[Azure DevOps](azure-devops/overview.md)** | OAuth 2.0 (Microsoft) | Azure Repos PR analysis, service hooks, pipeline events |

### Chat & Notifications

| Integration | Auth | Key Features |
|---|---|---|
| **[Slack](slack/overview.md)** | Bot token (OAuth V2) | PR verdict notifications, Block Kit cards, inbound Events API, BYO app for on-prem |

### IDE & AI Agent Governance

| Integration | Auth | Key Features |
|---|---|---|
| **[Cursor](cursor/overview.md)** | API key (extension OAuth) | Governance hooks (PreToolUse, PostToolUse, UserPromptSubmit), MCP tools, session logging |
| **[Claude Code](claude-code/overview.md)** | API key (CLI OAuth) | Hook-based governance via Node.js sidecar, MCP tools, zero-install with `npx` |

### Ticket Orchestration

| Integration | Auth | Key Features |
|---|---|---|
| **[Linear](linear/overview.md)** | OAuth 2.0 app-only / Personal API Key | Issue CRUD, cycles, team routing, GraphQL API, HMAC webhooks, Agent Session events |

### Knowledge Base

| Integration | Auth | Key Features |
|---|---|---|
| **[Notion](notion/overview.md)** | OAuth 2.0 Public Integration | Page/database CRUD, full-text search, token bucket rate limiting, beta webhooks |

---

## Integration Checklist

Every connected plugin has a **diagnostic checklist** accessible from its setup page. Run it any time to verify the connection is healthy:

| Status | Meaning |
|--------|---------|
| **Pass** ✅ | Check succeeded |
| **Warn** ⚠️ | Partial success — something may need attention |
| **Fail** ❌ | Check failed — needs fixing |
| **Info** ℹ️ | Informational context (e.g. webhook URL to configure) |

---

## Quick Navigation

### Atlassian (Jira + Confluence)
[Overview](atlassian-forge/overview.md) · [Setup](atlassian-forge/setup.md) · [Runbook](atlassian-forge/atlassian-setup-runbook.md) · [User Guide](atlassian-forge/user-guide.md) · [Architecture](atlassian-forge/architecture.md) · [On-Prem PAT](atlassian/on-prem-pat.md) · [Troubleshooting](atlassian-forge/troubleshooting.md)

### GitHub
[Overview](github/overview.md) · [Setup](github/setup.md) · [User Guide](github/user-guide.md) · [On-Prem PAT](github/on-prem-pat.md) · [Troubleshooting](github/troubleshooting.md)

### Azure DevOps
[Overview](azure-devops/overview.md) · [Setup](azure-devops/setup.md) · [User Guide](azure-devops/user-guide.md) · [Troubleshooting](azure-devops/troubleshooting.md)

### Slack
[Overview](slack/overview.md) · [Setup](slack/setup.md) · [User Guide](slack/user-guide.md) · [On-Prem Manifest](slack/on-prem-manifest.md) · [Troubleshooting](slack/troubleshooting.md)

### Linear
[Overview](linear/overview.md) · [Setup](linear/setup.md) · [User Guide](linear/user-guide.md) · [Limitations](linear/limitations.md) · [Troubleshooting](linear/troubleshooting.md)

### Notion
[Overview](notion/overview.md) · [Setup](notion/setup.md) · [User Guide](notion/user-guide.md) · [Limitations](notion/limitations.md) · [Troubleshooting](notion/troubleshooting.md)

### Cursor
[Overview](cursor/overview.md) · [Setup](cursor/setup.md) · [User Guide](cursor/user-guide.md) · [Troubleshooting](cursor/troubleshooting.md)

### Claude Code
[Overview](claude-code/overview.md) · [Setup](claude-code/setup.md) · [User Guide](claude-code/user-guide.md) · [Troubleshooting](claude-code/troubleshooting.md) · [Detailed Install](claude-install.md)

---

## See Also

- [User Guide — connecting integrations from the UI](user-guide.md)
- [Plugin System — building new integrations](../plugin-system/developer-guide.md)
- [IDE Integration Developer Guide](../ide-integration/developer-guide.md)
- [Environment Variables reference](../../development/environment-variables.md)
