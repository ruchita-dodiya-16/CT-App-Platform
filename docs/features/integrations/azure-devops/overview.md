---
title: Azure DevOps Integration — Overview & Features
tags: [azure-devops, ado, azure-repos, pipelines, oauth, service-hooks, vcs, version-control]
description: What the Azure DevOps integration does, its capabilities, and how it fits into CognitivTrust.
---

# Azure DevOps Integration

!!! info "Admin setup required"
    Connecting Azure DevOps requires a CognitivTrust org admin with Project Collection Administrator or service-hook permissions in Azure DevOps. See the [Setup Guide](setup.md).

## What Does This Integration Do?

The Azure DevOps integration connects CognitivTrust to your Azure DevOps organization so the platform can receive real-time push and pull request events, access repository code and branches, and trigger security analysis on every PR — the same way it does for GitHub.

When connected, CognitivTrust:

- **Analyses every pull request** — triggering the security analysis pipeline on `pull_request.created` and `pull_request.updated` events
- **Receives repository events** via Azure DevOps **service hooks** (Azure's equivalent of webhooks)
- **Lists repositories and branches** for project setup and code navigation
- **Posts analysis verdicts** to the configured Slack notification channel

---

## Authentication

Azure DevOps uses **OAuth 2.0** via a Microsoft/Azure DevOps OAuth App. Users authorize with their Microsoft account; CognitivTrust stores a per-org access token that is automatically refreshed.

- Tokens refresh automatically using the OAuth refresh token flow
- OAuth scopes are the minimum required (no write access to code or pipelines)
- Access is controlled by the authorizing user's Azure DevOps permissions

---

## Capabilities

| Capability | Details |
|---|---|
| **OAuth** | Connect via Microsoft OAuth 2.0 authorization flow |
| **Service hooks** | Receive push and PR events from Azure DevOps |
| **Fetch repositories** | List all repos accessible in the authorized organization |
| **Fetch branches** | List branches for a given repository |
| **Clone (metadata)** | Access repository metadata and file trees |
| **Verify token** | Health-check the active credential |

---

## Supported Event Types

Azure DevOps uses **service hooks** to deliver events. CognitivTrust subscribes to:

| Azure DevOps Event | Platform Event | Trigger |
|-------------------|----------------|---------|
| `git.push` | `push` | Any code push |
| `git.pullrequest.created` | `pull_request.opened` | PR opened |
| `git.pullrequest.updated` | `pull_request.updated` | PR updated |
| `git.pullrequest.merged` | `pull_request.merged` | PR merged |
| `build.complete` | `build.completed` | Pipeline build finished |

---

## PR Analysis Flow

```
PR opened or updated on Azure Repos
    → Azure DevOps service hook → POST /v1/plugins/azure_devops/webhooks?org_id={id}
    → Service hook payload verified (HMAC-SHA256)
    → run_pr_analysis_pipeline Celery task queued
    → Phase 1–3: AI analysis pipeline runs
    → Verdict (approve / review / escalate) posted to Slack
    → Result stored in CognitivTrust dashboard
```

---

## Azure DevOps Scopes

CognitivTrust requests the following scopes during OAuth:

| Scope | Purpose |
|-------|---------|
| `vso.code` | Read access to source code and repository metadata |
| `vso.build` | Read access to build pipelines and results |
| `vso.hooks_write` | Create and manage service hook subscriptions |
| `vso.project` | Read access to projects and teams |

---

## Security Design

| Feature | Details |
|---|---|
| **OAuth tokens** | Stored Fernet-encrypted at rest |
| **Service hook HMAC** | Payloads verified with per-org HMAC-SHA256 secret |
| **Minimal scopes** | No write access to code or pipelines |
| **Per-org isolation** | Each CognitivTrust org has its own token and service hook configuration |
| **Token refresh** | Automatic refresh prevents session expiry |

---

## Deployment Modes

### Cloud (Recommended)

Standard OAuth 2.0 flow connecting to `dev.azure.com`. Setup takes a few minutes.

### Azure DevOps Server (On-Premises)

For self-hosted Azure DevOps Server instances. Requires network access between the CognitivTrust backend and the on-premises server. OAuth App must be registered at the on-prem server's registration URL.

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `azure_devops` |
| **Category** | `version_control` |
| **Credential type** | `oauth` |
| **Auth** | OAuth 2.0 (Microsoft/Azure DevOps) |
| **API base** | `https://dev.azure.com` / `https://vssps.dev.azure.com` |

---

## See Also

- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
