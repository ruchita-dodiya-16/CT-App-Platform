---
title: Linear — Setup Guide
tags: [linear, setup, oauth, api-key, webhook, environment-variables, admin]
description: Setup guide for the Linear integration — choose between OAuth App (cloud) and API Key (on-prem) modes.
---

# Linear Integration Setup

CognitivTrust supports two ways to connect Linear. Choose the mode that matches your deployment.

|  | OAuth App | API Key |
|---|---|---|
| **Best for** | Cloud-hosted deployments | On-premises / air-gapped |
| **Bot identity** | CognitivTrust application | Service account user |
| **Setup complexity** | Two admins required | One admin, manual token |
| **Webhooks** | Auto-configured (OAuth app level) | Manual (optional) |
| **Token expiry** | ~24h, auto-refreshed | Never expires |

## Prerequisites (both modes)

- You must be a **CognitivTrust org admin** (Owner or Admin role) to connect Linear.

---

## Mode A: OAuth App (Recommended for Cloud)

All actions in Linear (issue creation, comments, assignments) appear as the **CognitivTrust application**. Setup requires three roles acting in sequence:

1. A **platform engineer** who configures the Linear OAuth application and backend environment.
2. A **CognitivTrust org admin** who initiates the connection from the Settings UI.
3. A **Linear workspace admin** who approves the app install and grants team access in Linear.

> **Note:** A single person can fulfil more than one of these roles if they hold both CognitivTrust org admin and Linear workspace admin access.

### Step 1 — Platform engineer: Set up the Linear OAuth Application

1. Go to [https://linear.app/settings](https://linear.app/settings), navigate to **API → OAuth Applications**.
2. Click **New Application** (or edit your existing CognitivTrust app).
3. Fill in the application details:
    - **Name:** `CognitivTrust`
    - **Description:** Security and engineering integration
    - **Redirect URI:** `https://api.yourdomain.com/v1/auth/oauth/linear/callback`
      - For local development: `https://<ngrok-id>.ngrok-free.app/v1/auth/oauth/linear/callback`
4. Under **Scopes**, select **only** the following — do not add `admin`:
    - `read` — Read access to issues, teams, cycles, and users
    - `write` — Create and update issues and comments
    - `issues:create` — Explicit issue creation permission
    - `app:assignable` — Allow the app to be assigned to issues
    - `app:mentionable` — Allow the app to be @mentioned in issues and comments

    > **Warning:** Do not request the `admin` scope. It is incompatible with app-only mode. Webhooks are configured directly in the OAuth app settings, not via the API.

5. Under **Webhooks**, configure the webhook settings:
    - **Webhook URL:** `https://api.yourdomain.com/v1/plugins/linear/webhooks`
      - Do not append query parameters to this URL.
    - Enable the following webhook categories:
        - Agent session events
        - Issues
        - Comments
        - Cycles
        - OAuthApp revoked
        - Permission changes
    - Copy the **Webhook signing secret** that Linear generates.

6. Save the application. Copy the **Client ID** and **Client Secret**.

#### Environment Variables

Set the following variables in your backend environment (secrets manager, `.env`, etc.):

```env
LINEAR_CLIENT_ID=your-linear-oauth-client-id
LINEAR_CLIENT_SECRET=your-linear-oauth-client-secret
LINEAR_OAUTH_CALLBACK_URL=https://api.yourdomain.com/v1/auth/oauth/linear/callback
LINEAR_WEBHOOK_SECRET=your-linear-webhook-signing-secret
```

Restart or redeploy the backend after setting these variables. The backend will not pick up changes without a restart.

#### Deployment Checklist

- [ ] `LINEAR_CLIENT_ID` set in secrets manager
- [ ] `LINEAR_CLIENT_SECRET` set in secrets manager
- [ ] `LINEAR_OAUTH_CALLBACK_URL` set and matches the redirect URI in the Linear app
- [ ] `LINEAR_WEBHOOK_SECRET` set from the Linear OAuth app webhook settings
- [ ] Backend HTTPS is reachable from Linear's servers
- [ ] Celery `webhooks` queue workers are running
- [ ] Health check passes: `GET /v1/plugins/linear/checklist`

---

### Step 2 — CognitivTrust org admin: Connect from Settings

> **Who completes this step:** A user with **Owner** or **Admin** role on the CognitivTrust organisation. Non-admin users will see the connect button disabled.

1. Log in to CognitivTrust and navigate to **Settings → Integrations**.
2. Locate **Linear** in the Ticket Orchestration section.
3. Click **Connect**.
   - If the button is greyed out, your account does not have org admin privileges. Ask an org owner or admin to complete this step.
4. When prompted to choose a connection mode, select **OAuth App**.
5. You are redirected to Linear's OAuth authorisation page.

---

### Step 3 — Linear workspace admin: Approve the app install

> **Who completes this step:** A user with **Workspace Admin** role on the Linear workspace. If a non-admin reaches this page, Linear will display an authorisation error.

1. On the Linear OAuth authorisation page, review the requested permissions.
2. Click **Authorize** to approve the installation.
3. After authorisation, you are redirected back to CognitivTrust and the connection is established.

The integration now connects as the **CognitivTrust application** — not as any personal Linear account.

---

### Step 4 — Linear workspace admin: Grant team access

After the OAuth flow completes, the CognitivTrust app exists in your Linear workspace but does not yet have access to any teams. You must explicitly grant access for each team where the integration should be able to create and read issues.

1. In Linear, go to **Settings → Applications → CognitivTrust**.
2. Under **Team access**, add the CognitivTrust app to each team it needs access to.
3. Repeat for all relevant teams.

> **Warning:** Without this step, the integration cannot create issues in or read data from any Linear team. Issue creation attempts for teams where the app lacks access will fail silently or return a permission error.

---

## Mode B: API Key (On-Prem / Manual)

In API Key mode, a dedicated Linear service account acts as the integration identity. Actions in Linear appear as that service account user. No OAuth app, callback URL, or platform-level environment variables are required.

> **Note:** This mode is best suited for on-premises deployments or air-gapped networks where the Linear OAuth flow cannot reach back to your CognitivTrust instance.

### Step 1 — Create a dedicated Linear service account

> **Who completes this step:** A **Linear workspace admin**.

Create a separate Linear user account to act as the integration identity (for example, `cognitivtrust-bot@yourcompany.com`). Using a dedicated account ensures that:

- The integration does not break if an individual team member leaves.
- Actions are clearly attributed to the bot account rather than a personal account.
- You can control the account's team memberships independently.

Add the service account to every Linear team where CognitivTrust needs to create or read issues.

---

### Step 2 — Generate a Personal API key

> **Who completes this step:** The owner of the service account (or a Linear workspace admin acting on its behalf).

1. Log in to Linear as the service account.
2. Go to **Settings → API → Personal API keys**.
3. Click **Create key**, give it a descriptive label (for example, `CognitivTrust`), and copy the key immediately — it is not shown again.

> **Warning:** Treat this API key like a password. Anyone with this key can act as the service account in Linear. Store it securely.

---

### Step 3 — CognitivTrust org admin: Connect from Settings

> **Who completes this step:** A user with **Owner** or **Admin** role on the CognitivTrust organisation.

1. Log in to CognitivTrust and navigate to **Settings → Integrations**.
2. Locate **Linear** in the Ticket Orchestration section.
3. Click **Connect**.
4. When prompted to choose a connection mode, select **API Key**.
5. Paste the Personal API key from Step 2.
6. Optionally, paste a webhook signing secret (see Step 4).
7. Click **Save**.

No backend environment variables or restarts are required — the API key is stored securely in the database.

---

### Step 4 — Configure webhooks (optional but recommended)

Without webhooks, the integration still works for creating and reading issues, but CognitivTrust will not receive real-time event notifications (such as status changes or new comments).

> **Note:** Agent Session events (assigned delegate, @mention activities) are not available in API Key mode. They require OAuth App mode.

1. In Linear, go to **Settings → API → Webhooks → Create webhook**.
2. Set the following:
    - **Webhook URL:** `https://api.yourdomain.com/v1/plugins/linear/webhooks`
    - Enable the following event categories: Issues, Comments, Cycles, Documents
3. Copy the **Signing secret** Linear generates for this webhook.
4. Return to CognitivTrust → **Settings → Integrations → Linear → Manage** and paste the signing secret into the **Webhook signing secret** field.
5. Save.

> **Note:** If you skip the signing secret, webhook delivery will still work but the signatures will not be verified. Setting the signing secret is strongly recommended for security.

---

## Verification (both modes)

After completing all steps, verify the connection:

1. In CognitivTrust, go to **Settings → Integrations → Linear**.
2. The status should read **Connected** (OAuth App mode shows "Connected as application"; API Key mode shows "Connected as [service account name]").
3. Click **Test** to run a health check — a green result confirms the integration is working.

If the status shows an error, see the [Troubleshooting guide](troubleshooting.md).

---

## Local Development (OAuth App mode)

### Expose localhost with ngrok

```bash
ngrok http 8000
# e.g. https://abc123.ngrok-free.app
```

Update the Linear OAuth app redirect URI and webhook URL to use your ngrok URL. Remember to also update `LINEAR_OAUTH_CALLBACK_URL` in your local environment.

### Start backend and workers

```bash
uvicorn backend.api.app:app --reload --port 8000

celery -A backend.celery_app worker -Q webhooks,default -l info
```

### Test a webhook locally

```bash
PAYLOAD='{"type":"Issue","action":"create","data":{"id":"abc","title":"Test"}}'
WEBHOOK_SECRET="<your-webhook-signing-secret>"
SIG=$(echo -n "$PAYLOAD" | openssl dgst -sha256 -hmac "$WEBHOOK_SECRET" -hex | cut -d' ' -f2)

curl -X POST http://localhost:8000/v1/plugins/linear/webhooks \
  -H "Content-Type: application/json" \
  -H "Linear-Signature: $SIG" \
  -d "$PAYLOAD"
```

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
