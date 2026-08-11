# Atlassian Forge App — Operational Setup Runbook

**Phase H: Register → Deploy → Install → E2E Verify → Production**

This runbook is for the CognitivTrust platform admin setting up the Atlassian Forge app for the first time or migrating to a new environment.

See also the [Setup Guide](setup.md) for connection-mode overview and CognitivTrust UI steps.

---

## Pre-flight Checklist

Before starting:

- [ ] Node.js **24+** installed (`nvm use` in `backend/plugins/platform/atlassian_forge/app`)
- [ ] npm 8+ installed
- [ ] Atlassian account with **site admin** access to a Jira/Confluence Cloud dev site
- [ ] CognitivTrust backend deployed and reachable at a public HTTPS URL (or ngrok for local dev)
- [ ] `FORGE_REMOTE_SIGNING_SECRET` generated: `openssl rand -hex 32`

---

## H.1: Install Forge CLI and Login

```bash
nvm install 24
npm install -g @forge/cli
forge login
```

---

## H.2: Register the Forge App (First Time Only)

```bash
cd backend/plugins/platform/atlassian_forge/app
nvm use
npm install
forge register
```

When prompted:

- **App name**: `CognitivTrust`
- **Developer Space**: create or select your org space

Copy the printed ARI:

```
ari:cloud:ecosystem::app/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

Update `.env`:

```bash
FORGE_APP_ID=ari:cloud:ecosystem::app/<your-uuid>
```

Update `manifest.yml`:

```yaml
app:
  id: ari:cloud:ecosystem::app/<your-uuid>
  runtime:
    name: nodejs24.x
```

---

## H.3: Configure the Remote URL

Update `manifest.yml`:

```yaml
remotes:
  - key: cognitivtrust
    baseUrl: https://api.yourdomain.com/api   # include /api if your API uses that prefix

permissions:
  external:
    fetch:
      backend:
        - https://api.yourdomain.com   # host only — no /api path
```

For local development with ngrok:

```bash
ngrok http 8000
# Set baseUrl to https://<id>.ngrok-free.dev/api if API_BASE ends with /api
# Set fetch.backend to https://<id>.ngrok-free.dev
```

The manifest uses **trigger + endpoint modules** (Forge Remote). Do not use inline `endpoint: { remote: ... }` on triggers — `forge lint` will fail.

---

## H.4: Configure Root `.env` and Remote Signing Secret

### 4a — Backend `.env`

In the repo root `.env` (merge from `integration_creds/.env.atlassian.cloud_forge`):

```bash
DEPLOYMENT_MODE=cloud
FORGE_APP_ID=ari:cloud:ecosystem::app/<your-uuid>
FORGE_REMOTE_SIGNING_SECRET=<openssl rand -hex 32>
FORGE_INSTALL_URL=https://developer.atlassian.com/console/install/<your-uuid>
API_BASE=https://<your-ngrok-or-api-host>/api   # if applicable
```

`FORGE_APP_ID` must match `manifest.yml` → `app.id`.

### 4b — Atlassian Developer Console

1. [developer.atlassian.com/console/myapps/](https://developer.atlassian.com/console/myapps/)
2. Your app → **Settings** → **Remote**
3. **Signing secret** = **byte-for-byte identical** to `FORGE_REMOTE_SIGNING_SECRET` in `.env`
4. **Distribution** → copy direct install URL → `FORGE_INSTALL_URL`

Restart the backend container after updating `.env`.

---

## H.5: Deploy the Forge App

```bash
cd backend/plugins/platform/atlassian_forge/app
forge lint
forge deploy -e development
forge list
```

If deploy reports new scopes or egress URLs, upgrade installs after H.6 (see [Upgrade Procedure](#upgrade-procedure) below).

---

## H.6: Install on Your Dev Atlassian Site

```bash
forge install --site yourdevsite.atlassian.net --product jira
forge install --site yourdevsite.atlassian.net --product confluence
```

---

## H.7: Grant Bot User Permissions

### Jira

1. **Project Settings** → **People** (per project)
2. Add the Forge bot user → **Developer** or **Service Account**

### Confluence

1. **Space Settings** → **Permissions** (per space)
2. Grant the app **Read** and **Create/edit pages**

---

## H.8: Verify Lifecycle Event Delivery

After installation, check backend logs:

```bash
grep "atlassian_forge lifecycle" /var/log/ct-backend/app.log
# Expected:
# atlassian_forge lifecycle event_type=avi:forge:installed:app installation_id=...
```

If not received:

```bash
forge logs --tail 50
```

Confirm `remotes.cognitivtrust.baseUrl` is reachable and `forge lint` passes.

---

## H.9: E2E Verification Checklist

### 9.1 Lifecycle and Pending Installation

- [ ] Forge install → `POST /v1/plugins/atlassian_forge/webhooks` received
- [ ] Log shows `event_type=avi:forge:installed:app` (or legacy `avi:forge:app:installed` in older payloads)
- [ ] `GET /v1/plugins/atlassian_forge/app/installations` (org_id=0) returns pending installation

### 9.2 Admin Links the Installation

- [ ] `POST /v1/plugins/atlassian_forge/connect` with `deployment_type: cloud_forge` and `installation_id`
- [ ] Response: `{"ok": true, "status": "connected", ...}`

### 9.3 Internal Plugin Rows Created

```sql
SELECT plugin_id, category, status, forge_installation_id
FROM plugin_configs
WHERE org_id = <your-org-id>
  AND plugin_id IN ('atlassian_forge', 'atlassian_forge_jira', 'atlassian_forge_confluence');
```

Expected: 3 rows, all `status = 'connected'`, same `forge_installation_id`.

### 9.4 Health Check Passes

`GET /v1/plugins/atlassian_forge/test` → `{"healthy": true, "auth_mode": "forge", ...}`

### 9.5 Create Jira Issue as Bot

- [ ] Issue created; author is the Forge bot user, not a human account

### 9.6 Create Confluence Page as Bot

- [ ] Page created under bot identity

### 9.7 Product Events Route Correctly

- [ ] Create a Jira issue → backend log shows `event_type=avi:jira:created:issue` (normalized to internal `issue.created`)
- [ ] Update a Confluence page → `avi:confluence:updated:page`

### 9.8 Heartbeat Works

- [ ] Within ~1 hour, or after scheduled trigger fires: `atlassian_forge heartbeat token_refreshed`

### 9.9–9.12 OAuth, PAT, Disconnect, Other Plugins

As in the [Setup Guide](setup.md) — verify alternate modes and that disconnect clears all three plugin rows.

---

## H.10: Production Deployment

```bash
cd backend/plugins/platform/atlassian_forge/app
forge deploy -e production
```

Set production `FORGE_INSTALL_URL` from Developer Console → **Distribution** → Direct install URL.

---

## Upgrade Procedure

When `manifest.yml` changes (scopes, triggers, remote URL):

```bash
cd backend/plugins/platform/atlassian_forge/app
forge lint
forge deploy -e development   # or production

forge install --upgrade --site yoursite.atlassian.net --product jira
forge install --upgrade --site yoursite.atlassian.net --product confluence
```

---

## Rollback

Forge has no one-click rollback. Fix `manifest.yml` and redeploy:

```bash
forge deploy -e production
```
