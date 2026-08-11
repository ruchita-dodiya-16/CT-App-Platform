---
title: GitHub Integration — Overview & Features
tags: [github, github-app, webhook, vcs, version-control, pull-request, pr-analysis]
description: What the GitHub integration does, its capabilities, and how it fits into CognitivTrust.
---

# GitHub Integration

## What Does This Integration Do?

The GitHub integration connects CognitivTrust to one or more GitHub organizations using a **GitHub App** — not OAuth. This gives fine-grained, org-level access with short-lived installation tokens and no user credential sharing.

When connected, CognitivTrust:

- **Analyses every pull request** automatically — triggering a multi-phase AI analysis pipeline that produces `approve`, `review`, or `escalate` verdicts posted to Slack and visible in the dashboard.
- **Receives real-time webhook events** for push, PR open/close/merge, and installation changes.
- **Fetches repository metadata** (branches, repo list) for project setup and governance.
- **Supports multiple GitHub orgs** — a single CognitivTrust org can connect multiple GitHub organizations simultaneously.

---

## Two Separate GitHub Flows

CognitivTrust uses two completely decoupled GitHub integrations:

| Flow | Credential | Scopes | Purpose |
|------|-----------|--------|---------|
| **Platform Login** | GitHub OAuth App (`GH_CLIENT_ID`/`GH_CLIENT_SECRET`) | `read:user user:email` | Identify platform users who log in with GitHub |
| **Org Integration** | GitHub App (`GH_APP_*`) | Repo, PR, webhook access | PR analysis, code review, security governance |

A user can log in with GitHub without connecting a GitHub org, and vice versa.

---

## Connection Modes

### Cloud (GitHub App — Recommended)

The platform manages a shared GitHub App. Users install it on their GitHub organization with a few clicks — no manual token management.

- Fine-grained permissions per repository
- Short-lived installation tokens (1-hour TTL, cached in Redis)
- Webhook delivery managed by GitHub App settings
- No credentials stored in the database (only installation IDs)
- Multiple GitHub orgs can connect to one CognitivTrust org

### On-Premises (Personal Access Token)

For self-hosted deployments where the platform's GitHub App cannot be installed, CognitivTrust connects via a fine-grained **Personal Access Token (PAT)** from a dedicated service account.

- Works on private/air-gapped networks
- PAT stored encrypted at rest
- Webhooks registered automatically per-repo when repos are selected
- PAT must be rotated manually before expiry

---

## Capabilities

| Capability | Details |
|---|---|
| **App install / PAT** | Connect via GitHub App installation or fine-grained PAT |
| **Webhooks** | Receive push, PR, installation, and CI events in real time |
| **Fetch repositories** | List all repos accessible to the installation or PAT |
| **Fetch branches** | List branches for a given repository |
| **List pull requests** | Enumerate open and merged PRs by repository |
| **Verify token** | Health-check the active credential |
| **PR analysis trigger** | Every `pull_request.opened/synchronize` event triggers the security analysis pipeline |
| **Multi-org support** | Multiple GitHub orgs linked to one CognitivTrust org |

---

## PR Analysis Flow

```
PR opened or pushed to on GitHub
    → GitHub App webhook → POST /v1/plugins/github/webhooks
    → Webhook signature verified (HMAC-SHA256)
    → run_pr_analysis_pipeline Celery task queued
    → Phase 1: PR diff fetched, code analyzed
    → Phase 2: Policy rules evaluated
    → Phase 3: AI agent produces verdict (approve / review / escalate)
    → Verdict posted to Slack notification channel
    → Result stored in dashboard for the PR
```

---

## Webhook Events

| GitHub Event | Platform Trigger |
|-------------|-----------------|
| `pull_request.opened` | PR analysis pipeline starts |
| `pull_request.synchronize` | New commit pushed — re-analysis |
| `pull_request.closed` (merged) | PR closed/merged — result finalized |
| `push` | Commit push tracked |
| `installation.created` | New GitHub org connected |
| `installation.deleted` | GitHub org disconnected |
| `installation_repositories.added` | Repos added to installation |
| `installation_repositories.removed` | Repos removed from installation |

---

## Security Design

| Feature | Details |
|---|---|
| **No long-lived tokens** | Installation tokens are short-lived (1hr TTL); only installation IDs stored in DB |
| **Private key in env only** | GitHub App private key lives in env vars, never in the database |
| **Webhook HMAC** | Every incoming webhook verified with HMAC-SHA256 and `GH_APP_WEBHOOK_SECRET` |
| **Per-org isolation** | Each CognitivTrust org has its own GitHub installation records |
| **Redis token cache** | Installation tokens cached with distributed lock to prevent concurrent refresh |

---

## Multi-Org Architecture

```
CognitivTrust Org (acme)
├── GitHub Org: acme-corp     (installation_id: 1234567)
└── GitHub Org: acme-labs     (installation_id: 7654321)
```

All installations are stored in a single `plugin_configs` row under `provider_data.installations[]`. Incoming webhooks route to the correct org via the `installation.id` in the payload.

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `github` |
| **Category** | `version_control` |
| **Credential type** | `app_private_key` (cloud) / `pat` (on-prem) |
| **Auth** | GitHub App Installation Token (RS256 JWT exchange) |
| **API base** | `https://api.github.com` |
| **API version** | `2022-11-28` |

---

## See Also

- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises PAT Setup](on-prem-pat.md)
