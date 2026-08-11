# Atlassian (Jira + Confluence) — Setup Guide

This guide covers the full setup for the Atlassian integration in CognitivTrust.
The integration supports three connection modes:

| Mode | Best for | Auth method |
|------|----------|-------------|
| **Cloud Forge (Recommended)** | Jira Cloud + Confluence Cloud | Forge bot identity |
| **Cloud OAuth (Service Account)** | Jira Cloud + Confluence Cloud | OAuth 2.0 service account |
| **Data Center (PAT)** | Jira/Confluence Data Center (self-hosted) | Personal Access Token |

For a step-by-step operational checklist (register → deploy → install → E2E), see the [Operational Runbook](atlassian-setup-runbook.md).

---

## Option A: Cloud Forge (Recommended)

The Forge app acts as a named bot user — it is not tied to any human Atlassian account. This is the most secure and maintainable integration mode.

### Prerequisites

- **Atlassian Cloud site** with Jira and/or Confluence
- **Site admin access** (required to install the Forge app)
- **CognitivTrust backend** deployed with a public HTTPS URL (use ngrok for local dev)
- **Node.js 24+** and npm (for Forge CLI — admin task only; see `backend/plugins/platform/atlassian_forge/app/.nvmrc`)

### Step 1: Configure Environment Variables

Set the following in your CognitivTrust backend `.env`:

```bash
DEPLOYMENT_MODE=cloud

# From `forge register` output (after Step 3)
FORGE_APP_ID=ari:cloud:ecosystem::app/<uuid>

# Strong random secret — must match Forge Developer Console → Settings → Remote
FORGE_REMOTE_SIGNING_SECRET=<openssl rand -hex 32>

# Distribution → Direct install URL from developer.atlassian.com
FORGE_INSTALL_URL=https://developer.atlassian.com/console/install/<app-id>
```

### Step 2: Install Forge CLI (Admin One-Time Setup)

```bash
nvm use 24   # or: nvm install 24
npm install -g @forge/cli
forge login
```

### Step 3: Register and Deploy the Forge App

```bash
cd backend/plugins/platform/atlassian_forge/app
nvm use
npm install

# Register the app (one time only — generates the app ARI)
forge register
# → Copy the ARI into FORGE_APP_ID and manifest.yml app.id

# Point the remote at your backend (see manifest structure below)
# Then deploy
forge deploy -e development
forge deploy -e production
```

**Manifest remote URL:** set `remotes.cognitivtrust.baseUrl` to your public API prefix. If your backend serves under `/api`, include that suffix (for example `https://tunnel.example.dev/api`). Set `permissions.external.fetch.backend` to the **origin host only** (no path), for example `https://tunnel.example.dev`.

The app uses **Forge Remote**: product and lifecycle events are declared as `trigger` modules with Atlassian AVI strings, and routed through named `endpoint` modules (not inline `remote` blocks). See [Architecture](architecture.md) for the event flow.

After changing scopes or egress URLs, upgrade existing site installs:

```bash
forge install --upgrade --site yourdomain.atlassian.net --product jira
forge install --upgrade --site yourdomain.atlassian.net --product confluence
```

!!! note "Runs on Atlassian"
    Remote apps that call an external backend are **not** eligible for the [Runs on Atlassian](https://go.atlassian.com/runs-on-atlassian) program. That is expected for CognitivTrust and does not block deploy or install.

### Step 4: Fill Backend `.env` (after register)

Merge from `integration_creds/.env.atlassian.cloud_forge` or set manually in the repo root `.env`:

```bash
FORGE_APP_ID=ari:cloud:ecosystem::app/<uuid>          # must match manifest.yml app.id
FORGE_REMOTE_SIGNING_SECRET=<openssl rand -hex 32>   # generate once; see Step 5
FORGE_INSTALL_URL=https://developer.atlassian.com/console/install/<uuid>
```

| Variable | Where to get it |
|----------|-----------------|
| `FORGE_APP_ID` | Output of `forge register` (same as `manifest.yml` → `app.id`) |
| `FORGE_REMOTE_SIGNING_SECRET` | You generate it; must be identical in `.env` and Developer Console |
| `FORGE_INSTALL_URL` | Developer Console → **Distribution** → Direct install URL |

Restart the backend after changing `.env` so FIT verification and install redirects pick up the new values.

### Step 5: Configure Remote Signing Secret (Developer Console)

1. Generate a secret if you have not already: `openssl rand -hex 32`
2. Put it in root `.env` as `FORGE_REMOTE_SIGNING_SECRET`
3. Go to [Atlassian Developer Console](https://developer.atlassian.com/console/myapps/)
4. Select your app → **Settings** → **Remote**
5. Paste the **same** value — a mismatch causes `fit_invalid` on every webhook

### Step 6: Install the Forge App on Your Atlassian Site

```bash
forge install --site yourdomain.atlassian.net --product jira
forge install --site yourdomain.atlassian.net --product confluence
```

### Step 7: Grant Bot User Permissions

After installation, grant the Forge app bot user the required permissions:

**Jira:**
1. Navigate to your Jira project → **Project Settings** → **People**
2. Add the bot user (search for your app name, e.g. "CognitivTrust") → assign **Developer** or **Service Account** role

**Confluence:**
1. Navigate to your space → **Space Settings** → **Permissions**
2. Add the bot user → grant **Read** and **Write** access

### Step 8: Connect in CognitivTrust

1. In CognitivTrust, go to **Settings** → **Integrations**
2. Click **Atlassian (Jira + Confluence)** → **Connect**
3. Select **Cloud (Forge Bot)** → **Recommended**
4. Click **Install Forge App** — the browser opens your Atlassian install URL
5. After installation, return to CognitivTrust → the pending installation appears
6. Click **Link** to complete the connection

---

## Option B: Cloud OAuth (Service Account)

Use this mode if you prefer OAuth 2.0 with a dedicated service account user.

### Prerequisites

- Atlassian OAuth 2.0 app registered at [developer.atlassian.com](https://developer.atlassian.com)
- A dedicated service account in your Atlassian organization
- `ATLASSIAN_CLIENT_ID`, `ATLASSIAN_CLIENT_SECRET`, `ATLASSIAN_OAUTH_CALLBACK_URL` set in `.env`

### OAuth App Scopes

Register the following scopes in your Atlassian OAuth app:

```
read:jira-work
write:jira-work
read:jira-user
manage:jira-webhook
read:confluence-content.all
write:confluence-content
read:confluence-user
read:confluence-space.summary
offline_access
```

### Callback URL

Register this callback URL in your OAuth app:

```
https://api.yourdomain.com/v1/auth/oauth/atlassian_forge/callback
```

### Connect in CognitivTrust

1. Go to **Settings** → **Integrations** → **Atlassian** → **Connect**
2. Select **Cloud (OAuth Service Account)**
3. Click **Connect via OAuth** — authenticate with your service account
4. Grant the requested permissions

---

## Option C: Data Center (PAT)

Use this mode for self-hosted Jira/Confluence Data Center instances. See also [On-Premises PAT](../atlassian/on-prem-pat.md).

### Prerequisites

- Jira or Confluence Data Center 8.x+ (supports PAT authentication)
- A service account user in your Data Center instance
- Network connectivity from CognitivTrust backend to your instance

### Generate a Personal Access Token

1. Log in to Jira/Confluence as the service account
2. **Profile** → **Personal Access Tokens** → **Create token**
3. Set a descriptive name and no expiry (or a long expiry)
4. Copy the token value

### Connect in CognitivTrust

1. Go to **Settings** → **Integrations** → **Atlassian** → **Connect**
2. Select **Data Center (PAT)**
3. Fill in:
   - **Instance URL**: `https://jira.yourcompany.com`
   - **Personal Access Token**: the token you generated
   - **Products**: Jira + Confluence, Jira only, or Confluence only
4. Click **Connect Data Center**

---

## Verifying the Connection

After connecting, verify the integration is healthy:

1. Go to **Settings** → **Integrations** → **Atlassian**
2. Click the **Health Check** button — should show ✓ healthy
3. Check the **Checklist** section for any outstanding permissions

For Forge mode, confirm lifecycle delivery in backend logs (`event_type=avi:forge:installed:app`) and run `forge logs` if events are missing.

---

## Post-register checklist

Use this after `forge register` and `forge deploy` succeed:

- [ ] `manifest.yml` `app.id` matches `FORGE_APP_ID` in `.env`
- [ ] `FORGE_REMOTE_SIGNING_SECRET` set in `.env` **and** Developer Console → Remote (identical)
- [ ] `FORGE_INSTALL_URL` matches Distribution → direct install URL
- [ ] `remotes.cognitivtrust.baseUrl` = `{API_BASE}` (include `/api` if your API uses that prefix)
- [ ] `permissions.external.fetch.backend` = ngrok/host **without** the `/api` path suffix
- [ ] `forge install` (or `forge install --upgrade`) on Jira + Confluence sites
- [ ] Backend restarted after `.env` changes
- [ ] Forge bot user granted Jira project + Confluence space access
- [ ] Lifecycle webhook received at `POST /v1/plugins/atlassian_forge/webhooks`
- [ ] Pending installation linked in CognitivTrust UI

Local credential templates: `integration_creds/.env.atlassian.cloud_forge` and [integration_creds/README.md](../../../../integration_creds/README.md).

---

## Environment Variable Reference

| Variable | Required | Description |
|----------|----------|-------------|
| `DEPLOYMENT_MODE` | Yes (cloud) | Set to `cloud` for Forge/OAuth modes |
| `FORGE_APP_ID` | Forge mode | Forge app ARI from `forge register` |
| `FORGE_REMOTE_SIGNING_SECRET` | Forge mode | Shared secret for FIT verification |
| `FORGE_INSTALL_URL` | Forge mode | Direct install URL from Developer Console |
| `ATLASSIAN_CLIENT_ID` | OAuth mode | Atlassian OAuth app client ID |
| `ATLASSIAN_CLIENT_SECRET` | OAuth mode | Atlassian OAuth app client secret |
| `ATLASSIAN_OAUTH_CALLBACK_URL` | OAuth mode | Must match OAuth app registration |

See [Environment Variables](../../../development/environment-variables.md#atlassian-forge) for platform-wide context.
