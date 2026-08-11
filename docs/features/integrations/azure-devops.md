---
title: Azure DevOps Integration — Developer Setup
tags: [azure-devops, oauth, service-hooks, vcs, version-control, developer, setup, webhook, env]
---

# Azure DevOps Integration — Developer Setup

## Prerequisites

- An Azure DevOps organization at `dev.azure.com`
- A **Microsoft Entra ID (Azure AD) tenant** — register apps at [portal.azure.com](https://portal.azure.com), **not** at `app.vsaex.visualstudio.com`
- Permission to create App Registrations in Entra ID

## Registering a Microsoft Entra ID App

> **Important:** CognitivTrust uses the Microsoft Identity Platform (Entra ID) OAuth 2.0 flow. App registration is done in the **Azure Portal**, not in the legacy Azure DevOps OAuth system.

1. Sign in to [https://portal.azure.com](https://portal.azure.com)
2. Navigate to **Microsoft Entra ID → App registrations → New registration**
3. Fill in:
   - **Name**: `CognitivTrust`
   - **Supported account types**: Accounts in any organizational directory (Multitenant)
   - **Redirect URI** (Web): `{API_BASE}/v1/auth/oauth/azure_devops/callback`
4. Click **Register** — copy the **Application (client) ID**
5. Go to **Certificates & secrets → New client secret** — copy the value immediately
6. Go to **API permissions → Add a permission → Azure DevOps → Delegated permissions** and add:
   - `vso.code` (Code read)
   - `vso.build` (Build read)
   - `vso.project` (Project and team read)
   - `vso.hooks_write` (Service Hooks read and write)

## Environment Variables

| Variable | Aliases | Required | Description |
|----------|---------|----------|-------------|
| `AZURE_DEVOPS_CLIENT_ID` | `ADO_CLIENT_ID`, `AZDO_CLIENT_ID` | Yes | OAuth App ID (all three aliases are equivalent — use any one). |
| `AZURE_DEVOPS_CLIENT_SECRET` | `ADO_CLIENT_SECRET`, `AZDO_CLIENT_SECRET` | Yes | OAuth client secret. |
| `AZURE_DEVOPS_TENANT_ID` | — | No | AAD tenant scope. Default: `organizations` (multi-tenant). Set to a specific tenant GUID to restrict to one AAD directory. |
| `AZURE_DEVOPS_REDIRECT_URI` | `AZURE_REDIRECT_URI` | No | Override the OAuth redirect URI. Auto-constructed from `API_BASE` if not set. |
| `ADO_WEBHOOK_SECRET` | — | No | HMAC secret for verifying service hook payloads. Defaults to `ct_ado_wh_<org_id>` per org. Set explicitly for a predictable testing secret. |
| `DEV_WEBHOOK_URL` | — | Dev only | Override the service hook URL registered with Azure DevOps (e.g. your ngrok URL). See [Local Development](#local-development) below. |

After setting, restart the backend:

```bash
docker compose up -d backend celery-worker
```

> See [Environment Variables — Plugin Dev & Testing](../../development/environment-variables.md#azure-devops-plugin) for full details and examples.

## Connecting in the Platform

1. Navigate to **Integrations → Azure DevOps**
2. Click **Connect**
3. Authorize via OAuth
4. Select the organization and projects

## Setting Up Service Hooks

Azure DevOps uses **service hooks** rather than HTTP webhooks for event delivery.

### Auto-registration

The platform can auto-register service hooks during the connection flow. Check **Service Hook Configuration** on the setup page.

### Manual setup

In Azure DevOps: **Project Settings → Service hooks → Create subscription**:

1. Select **Web Hooks** as the service
2. Choose the trigger event:
   - **Code pushed** — for push events
   - **Pull request created/updated/merged** — for PR events
   - **Build completed** — for build events
3. Set the URL to: `https://<your-api-domain>/v1/plugins/azure_devops/webhooks?org_id={your_org_id}`
4. Set **Content type** to `application/json`

## Supported Event Types

| Azure DevOps event | Platform event_type |
|-------------------|---------------------|
| `git.push` | `push` |
| `git.pullrequest.created` | `pull_request.opened` |
| `git.pullrequest.merged` | `pull_request.merged` |
| `git.pullrequest.updated` | `pull_request.updated` |
| `build.complete` | `build.complete` |

## Local Development

To receive Azure DevOps service hooks locally, use ngrok:

```bash
ngrok http 8000
```

Set `DEV_WEBHOOK_URL` to your tunnel URL — this overrides the service hook endpoint the plugin registers without changing your OAuth redirect URI:

```bash
# In .env
DEV_WEBHOOK_URL=https://abc123.ngrok.io
ADO_WEBHOOK_SECRET=my_ado_test_secret

docker compose up -d backend
```

Connect the integration in the UI. The plugin auto-registers service hooks pointing at your ngrok URL. Verify:

```bash
curl https://abc123.ngrok.io/v1/plugins/azure_devops/webhooks?org_id=1 \
  -X POST -H "Content-Type: application/json" -d '{"eventType": "git.push"}'
```

## Troubleshooting

**`redirect_uri_mismatch`**: Verify the callback URL in the Azure DevOps app registration exactly matches `{API_BASE}/v1/auth/oauth/azure_devops/callback`.

**Service hooks not firing**: Verify the hook is enabled in **Project Settings → Service hooks** and that the endpoint URL is correct.

**Token expiry**: Azure DevOps OAuth tokens expire after 1 hour. The platform refreshes them automatically using the refresh token. If refresh fails, reconnect the integration.

## See Also

- [Integrations User Guide](user-guide.md)
- [Authentication — OAuth flow](../authentication/developer-guide.md)
- [Environment Variables — Azure DevOps plugin](../../development/environment-variables.md#azure-devops-plugin)
