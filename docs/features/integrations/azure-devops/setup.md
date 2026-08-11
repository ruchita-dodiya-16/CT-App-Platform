---
title: Azure DevOps Integration — Setup Guide
tags: [azure-devops, setup, developer, oauth, service-hooks, environment-variables, webhook, admin]
description: Full setup guide for the Azure DevOps integration — OAuth App registration, environment variables, service hook configuration, and local development.
---

# Azure DevOps Integration — Setup Guide

## Prerequisites

- An Azure DevOps organization at `dev.azure.com`
- Permissions to register OAuth applications in Azure DevOps
- **Project Collection Administrator** role (required to manage service hooks) or explicit service-hook permissions granted to your account
- CognitivTrust backend reachable over HTTPS (for service hook delivery)
- For local development: ngrok

---

## Part 1: Register the OAuth Application

Azure DevOps uses its own OAuth app registration system at `https://app.vsaex.visualstudio.com/app/register`.

### Step 1 — Register the App

1. Go to [https://app.vsaex.visualstudio.com/app/register](https://app.vsaex.visualstudio.com/app/register)
2. Fill in:
   - **Company name**: Your company or `CognitivTrust`
   - **Application website**: `https://app.cognitivtrust.com` (or your platform URL)
   - **Authorization callback URL**: `{API_BASE}/v1/auth/oauth/azure_devops/callback`
     - Example: `https://api.yourdomain.com/v1/auth/oauth/azure_devops/callback`
     - Local dev: `https://abc123.ngrok.io/v1/auth/oauth/azure_devops/callback`
3. Select the following **Authorized scopes** (check the boxes):
   - `Code (read)` — maps to `vso.code`
   - `Build (read)` — maps to `vso.build`
   - `Project and team (read)` — maps to `vso.project`
   - `Service Hooks (read and write)` — maps to `vso.hooks_write`
4. Click **Create Application**
5. Copy the **App ID** (Client ID) and **Client Secret** shown on the confirmation page

!!! warning "Client secret shown once"
    The client secret is only shown once at creation time. Copy it immediately and store it securely.

### Step 2 — Note the App Details

| Item | Where to find it |
|------|-----------------|
| App ID (Client ID) | Shown after app creation, or at [app list](https://app.vsaex.visualstudio.com/app/register) |
| Client Secret | Shown once at creation — copy immediately |

---

## Part 2: Set Environment Variables

```bash
# Required
AZURE_DEVOPS_CLIENT_ID=your-app-id
AZURE_DEVOPS_CLIENT_SECRET=your-client-secret

# Optional — override if needed
AZURE_DEVOPS_TENANT_ID=organizations          # Default: multi-tenant. Set to a specific GUID to restrict to one AAD directory.
AZURE_DEVOPS_REDIRECT_URI=https://api.yourdomain.com/v1/auth/oauth/azure_devops/callback  # Auto-constructed from API_BASE if not set
ADO_WEBHOOK_SECRET=your-signing-secret        # Optional: set an explicit HMAC secret. Default: derived per-org.
DEV_WEBHOOK_URL=https://abc123.ngrok.io/v1/plugins/azure_devops/webhooks  # Local dev only
```

**Variable aliases** (any one of these works — they are all equivalent):

| Canonical name | Aliases |
|---------------|---------|
| `AZURE_DEVOPS_CLIENT_ID` | `ADO_CLIENT_ID`, `AZDO_CLIENT_ID` |
| `AZURE_DEVOPS_CLIENT_SECRET` | `ADO_CLIENT_SECRET`, `AZDO_CLIENT_SECRET` |

After setting these variables, restart the backend:

```bash
docker compose restart backend celery-worker
```

### Verify the Variables Are Loaded

```bash
docker compose exec backend printenv | grep -E "AZURE|ADO|AZDO"
```

---

## Part 3: Connect in the Platform UI

After environment variables are set:

1. Navigate to **Settings → Integrations → Azure DevOps** in the web app
2. Click **Connect with Microsoft**
3. You are redirected to Microsoft's authorization page — sign in with the Azure DevOps account that has Project Collection Administrator permissions
4. Authorize CognitivTrust to access your Azure DevOps organization
5. You are redirected back to the platform — the Azure DevOps tile shows **Connected**

### Selecting Projects and Repositories

After connecting:

1. Go to **Settings → Integrations → Azure DevOps → Manage**
2. Your Azure DevOps projects and repositories appear in the list
3. Enable the repositories you want to include in PR analysis

---

## Part 4: Configure Service Hooks

Azure DevOps uses **service hooks** instead of standard webhooks. CognitivTrust can auto-register them or you can configure them manually.

### Auto-Registration (Recommended)

During the connection flow, CognitivTrust attempts to automatically register service hooks for each project. This requires the connected account to have service-hook permissions.

If auto-registration succeeds, a green checkmark appears next to each project in the setup page.

### Manual Service Hook Setup

If auto-registration fails, configure service hooks manually in Azure DevOps:

1. In Azure DevOps, go to **Project Settings → Service hooks → Create subscription**
2. Select **Web Hooks** as the service → click **Next**
3. Choose the trigger event:

   | For this event | Select |
   |----------------|--------|
   | Code push | **Code pushed** |
   | PR created | **Pull request created** |
   | PR updated | **Pull request updated** |
   | PR merged | **Pull request merge attempted** |

4. Configure filters (optional — leave blank to receive all events):
   - Repository: leave blank for all, or select specific repos
   - Branch: leave blank for all branches, or filter to `main` / `master`
5. Click **Next** → configure the action:
   - **URL**: `https://api.yourdomain.com/v1/plugins/azure_devops/webhooks?org_id={your_org_id}`
   - **HTTP headers**: `Content-Type: application/json`
   - **Message**: leave default (JSON)
   - **Detailed messages**: enable for debugging
6. Click **Finish** → the subscription is active

!!! tip "Finding your org_id"
    Your `org_id` is shown in **Settings → Organization → General** or in the platform URL when logged in.

### Service Hook HMAC Secret (Optional)

Azure DevOps service hooks can include a basic authentication header. CognitivTrust uses a per-org HMAC secret for signature verification. The secret is auto-generated if `ADO_WEBHOOK_SECRET` is not set.

If you set `ADO_WEBHOOK_SECRET` explicitly:
1. Set the env var in your backend
2. In the service hook **Resource details**, set the HTTP header:
   ```
   Authorization: Bearer {ADO_WEBHOOK_SECRET}
   ```

---

## Part 5: Verify the Connection

### Platform Checklist

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/azure_devops/checklist
```

A healthy connection returns all checks as `pass`.

### Test a Service Hook

In Azure DevOps, test each service hook subscription:
1. Go to **Project Settings → Service hooks**
2. Click on a subscription → **Test**
3. Azure DevOps sends a test payload
4. Check backend logs: `docker compose logs backend | grep azure_devops`

---

## Local Development with ngrok

Azure DevOps cannot deliver service hooks to `localhost`. Use ngrok:

```bash
ngrok http 8000
# e.g. https://abc123.ngrok.io
```

Set the following in your `.env`:
```bash
DEV_WEBHOOK_URL=https://abc123.ngrok.io/v1/plugins/azure_devops/webhooks
AZURE_DEVOPS_REDIRECT_URI=https://abc123.ngrok.io/v1/auth/oauth/azure_devops/callback
```

Update the **Authorization callback URL** in your Azure DevOps OAuth app registration to include the ngrok URL.

---

## Environment Variables Reference

| Variable | Aliases | Required | Default | Description |
|----------|---------|----------|---------|-------------|
| `AZURE_DEVOPS_CLIENT_ID` | `ADO_CLIENT_ID`, `AZDO_CLIENT_ID` | Yes | — | OAuth App ID from app registration |
| `AZURE_DEVOPS_CLIENT_SECRET` | `ADO_CLIENT_SECRET`, `AZDO_CLIENT_SECRET` | Yes | — | OAuth client secret |
| `AZURE_DEVOPS_TENANT_ID` | — | No | `organizations` | AAD tenant scope; set to a GUID to restrict to one directory |
| `AZURE_DEVOPS_REDIRECT_URI` | `AZURE_REDIRECT_URI` | No | `{API_BASE}/v1/auth/oauth/azure_devops/callback` | OAuth redirect URI |
| `ADO_WEBHOOK_SECRET` | — | No | `ct_ado_wh_{org_id}` | HMAC secret for service hook payloads |
| `DEV_WEBHOOK_URL` | — | No (dev only) | — | Override webhook URL for local development |

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [Environment Variables reference](../../development/environment-variables.md)
