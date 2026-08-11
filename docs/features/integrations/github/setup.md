---
title: GitHub Integration — Setup Guide
tags: [github, github-app, setup, developer, webhook, environment-variables, private-key, oauth]
description: Full setup guide for the GitHub integration — GitHub App creation, environment variables, and on-prem PAT mode.
---

# GitHub Integration — Setup Guide

CognitivTrust integrates with GitHub via a **GitHub App** (not an OAuth App). This gives fine-grained, org-level access with short-lived tokens.

!!! note "Two separate flows"
    Platform **login** (user identity) uses a separate, minimal-scope GitHub OAuth App. The **org integration** (PR analysis, repos, webhooks) uses the GitHub App described here. They are completely independent.

---

## Prerequisites

- A GitHub account with access to create GitHub Apps (under your account or org)
- Org owner or admin access on at least one GitHub organization to install the App
- A publicly reachable backend URL (for webhook delivery — use ngrok locally)

---

## Part 1: Platform Login (GitHub OAuth App)

Required only if you want users to be able to **log in with GitHub**.

### Step 1 — Create a GitHub OAuth App

1. Go to **GitHub → Settings → Developer Settings → OAuth Apps → New OAuth App**
2. Fill in:
   - **Application name**: `CognitivTrust` (or your branding)
   - **Homepage URL**: `https://app.cognitivtrust.com`
   - **Authorization callback URL**: `{API_BASE}/v1/auth/oauth/github/callback`
3. Click **Register application**
4. Copy the **Client ID** and generate a **Client secret**

### Step 2 — Set Login Environment Variables

```bash
# GitHub OAuth — platform LOGIN only (read:user user:email scopes)
GH_CLIENT_ID=your_oauth_client_id
GH_CLIENT_SECRET=your_oauth_client_secret
```

---

## Part 2: GitHub App (Org Integration)

Required for repository access, PR analysis, and webhook delivery.

### Step 1 — Create the GitHub App

1. Go to **GitHub → Settings → Developer Settings → GitHub Apps → New GitHub App**
2. Fill in:
   - **GitHub App name**: `CognitivTrust` (must be globally unique on GitHub)
   - **Homepage URL**: `https://app.cognitivtrust.com`
   - **Webhook URL**: `{API_BASE}/v1/plugins/github/webhooks`
   - **Webhook secret**: generate a strong random secret:
     ```bash
     openssl rand -hex 32
     ```
     Save this value — you will set it as `GH_APP_WEBHOOK_SECRET`.

3. Set **Repository permissions**:

   | Permission | Access level |
   |------------|-------------|
   | Contents | **Read** |
   | Pull requests | **Write** |
   | Issues | **Write** |
   | Metadata | **Read** (mandatory, auto-selected) |
   | Checks | **Read** |
   | Commit statuses | **Read** |
   | Webhooks | **Read and Write** |

4. Under **Subscribe to events**, enable:
   - `pull_request`
   - `push`
   - `installation`
   - `installation_repositories`
   - `check_run`
   - `check_suite`

5. Under **Where can this GitHub App be installed?** → select **Any account** (required for multi-org support).

6. Click **Create GitHub App**.

### Step 2 — Generate the Private Key

1. On the GitHub App's settings page, scroll to **Private keys**
2. Click **Generate a private key** — a `.pem` file downloads automatically
3. Base64-encode it for the environment variable:
   ```bash
   base64 -w 0 your-app-private-key.pem
   ```
   On macOS:
   ```bash
   base64 -i your-app-private-key.pem | tr -d '\n'
   ```
4. Note the **App ID** shown at the top of the App settings page
5. Note the **App slug** from the App's public URL: `https://github.com/apps/{slug}`

### Step 3 — Set GitHub App Environment Variables

```bash
# GitHub App — org VCS integration
GH_APP_ID=123456
GH_APP_PRIVATE_KEY=<base64-encoded PEM private key, no newlines>
GH_APP_WEBHOOK_SECRET=your_webhook_secret_matching_app_settings
GH_APP_SLUG=your-app-slug
```

After setting these variables, restart the backend:

```bash
docker compose restart backend celery-worker
```

### Step 4 — Verify Configuration

```bash
# Health check
curl https://api.yourdomain.com/v1/health

# Verify GitHub App is recognized (returns plugin info, not 404)
curl -H "Authorization: Bearer <admin-jwt>" \
  https://api.yourdomain.com/v1/plugins/github/checklist
```

---

## Part 3: Connecting in the Platform UI

After environment variables are set:

1. Navigate to **Settings → Integrations → GitHub** in the web app
2. Click **Install GitHub App**
3. GitHub redirects you to select which **organization** and which **repositories** to grant access
4. After granting access, GitHub sends an `installation.created` webhook to the platform
5. The platform automatically links the installation to your CognitivTrust org and syncs repositories
6. The GitHub tile shows a green "Connected" status

No manual webhook setup is needed — the GitHub App webhook URL is configured globally.

### Selecting Repositories

After the App installs, return to **Settings → Integrations → GitHub → Manage** to see the list of available repositories and mark which ones to include in PR analysis.

### Adding Another GitHub Org

A single CognitivTrust org can connect multiple GitHub orgs:

1. Go to **Settings → Integrations → GitHub** and click **Add org**
2. Repeat the connection flow for the new GitHub org
3. The new installation is appended to your existing connection — no data is lost

---

## On-Premises Mode (PAT)

For self-hosted deployments where installing the GitHub App on every customer org is impractical.

See [GitHub On-Premises PAT Setup](on-prem-pat.md) for the complete guide.

**Summary:**

1. Generate a fine-grained PAT with `Contents: Read`, `Pull requests: Read & Write`, `Webhooks: Read & Write`
2. In **Settings → Integrations → GitHub**, enter the PAT and optionally the default org/user
3. Click **Test Connection**, then **Connect with PAT**
4. Select repositories — webhooks are automatically registered per-repo

---

## Environment Variables Reference

### GitHub App (Org Integration)

| Variable | Required | Description |
|----------|----------|-------------|
| `GH_APP_ID` | Yes | App ID shown on the GitHub App settings page |
| `GH_APP_PRIVATE_KEY` | Yes | Base64-encoded PEM private key (no newlines) |
| `GH_APP_WEBHOOK_SECRET` | Yes | Webhook secret matching the GitHub App settings |
| `GH_APP_SLUG` | Yes | App slug from the App's public URL |

### Platform Login (OAuth App)

| Variable | Required | Description |
|----------|----------|-------------|
| `GH_CLIENT_ID` | Yes (if login enabled) | OAuth App client ID |
| `GH_CLIENT_SECRET` | Yes (if login enabled) | OAuth App client secret |

---

## Local Development with ngrok

GitHub cannot deliver webhooks to `localhost`. Use ngrok:

```bash
ngrok http 8000
# e.g. https://abc123.ngrok.io
```

Before creating the GitHub App, set:
```bash
API_BASE=https://abc123.ngrok.io
```

If the App is already created, update the webhook URL in **GitHub App Settings** to:
```
https://abc123.ngrok.io/v1/plugins/github/webhooks
```

And add the ngrok URL to your CORS config:
```bash
EXTRA_CORS_ORIGINS=https://abc123.ngrok.io
```

---

## Webhook Delivery Verification

GitHub App webhooks include a signature header that CognitivTrust verifies on every request:

- Header: `X-Hub-Signature-256`
- Algorithm: HMAC-SHA256 with `GH_APP_WEBHOOK_SECRET`
- If verification fails → HTTP 403, event discarded

To test webhook delivery manually:
1. Go to **GitHub App Settings → Advanced → Recent Deliveries**
2. Find a recent delivery and click **Redeliver**
3. Check backend logs: `docker compose logs backend | grep github`

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises PAT Setup](on-prem-pat.md)
- [Environment Variables reference](../../development/environment-variables.md)
