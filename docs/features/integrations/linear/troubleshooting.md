---
title: Linear — Troubleshooting
tags: [linear, troubleshooting, debug, errors, oauth, api-key, graphql, webhook, admin]
description: Diagnose and fix common Linear integration problems for both OAuth App and API Key modes.
---

# Linear — Troubleshooting

## Shared Issues (Both Modes)

### "Connect" Button is Greyed Out

**Cause:** Your CognitivTrust account does not have the org admin (Owner or Admin) role required to initiate the Linear connection.

**Fix:** Ask a CognitivTrust org owner or admin to navigate to **Settings → Integrations → Linear** and complete the connection on your behalf.

---

### Backend Logs Show `403` on Webhook Requests

**Cause:** The webhook signing secret stored in CognitivTrust does not match the signing secret configured in Linear. The HMAC signature verification is failing.

**Fix:**

- **OAuth App mode:** Verify that `LINEAR_WEBHOOK_SECRET` in your backend environment matches the signing secret shown in the Linear OAuth app settings. Restart the backend after updating the variable.
- **API Key mode:** Go to **Settings → Integrations → Linear → Manage** and confirm that the webhook signing secret matches the one shown in **Linear → Settings → API → Webhooks → [your webhook]**.

---

### Issues Created in the Wrong Team

**Cause:** The default team is not configured, or the team ID passed by the AI agent is incorrect.

**Fix:**

1. Go to **Settings → Integrations → Linear → Manage** and set the correct **Default Team**.
2. If calling programmatically, confirm the `team_id` matches the Linear team ID (not the display name).

---

### `RateLimitError` or `Too Many Requests`

**Fix:**

1. CognitivTrust backs off automatically. Wait 60 seconds and retry.
2. If persistent, reduce the frequency of background polling via the `LINEAR_SYNC_INTERVAL_MINUTES` environment variable.
3. Check whether a bulk import job is running simultaneously and pause it.

---

### GraphQL Query Complexity Error

**Symptoms:** Specific API calls fail with "query complexity exceeds maximum".

**Fix:** This is handled internally by the plugin, which uses selective field queries. If you are calling plugin methods directly, ensure you are not using deeply nested `include_` options.

---

### Duplicate Events Being Processed

**Cause:** Linear may deliver duplicate webhooks during infrastructure events.

**Fix:** This is handled automatically via Redis deduplication. If you continue to see duplicates, verify that Redis is available:

```bash
redis-cli ping
# Expected: PONG
```

---

## OAuth App — Issues

### "You Are Not Authorized" on the Linear OAuth Page

**Cause:** The person completing the OAuth step does not have **Workspace Admin** role on the Linear workspace. Linear requires workspace admin privileges to approve an app installation.

**Fix:** A Linear workspace admin must be the person who completes the OAuth authorisation page. Either:

1. Have a Linear workspace admin click **Connect** in the CognitivTrust Settings UI, or
2. Share the authorisation URL with a Linear workspace admin for them to approve from their own browser session.

---

### Issues Not Creating in a Team (OAuth App mode)

**Cause:** The CognitivTrust app user has not been granted access to that team in Linear.

**Fix:**

1. A Linear workspace admin must go to **Linear → Settings → Applications → CognitivTrust**.
2. Under **Team access**, add the CognitivTrust app to the team in question.
3. Repeat for any other teams where issue creation is needed.

---

### Webhooks Not Arriving (OAuth App mode)

**Diagnose:**

1. Confirm that `LINEAR_WEBHOOK_SECRET` is set in your environment:

```bash
printenv LINEAR_WEBHOOK_SECRET
```

2. Check that the webhook URL in the Linear OAuth app settings is exactly `https://api.yourdomain.com/v1/plugins/linear/webhooks` with no trailing query parameters.

3. Verify that the required webhook categories are enabled in the Linear OAuth app settings: Agent session events, Issues, Comments, Cycles, OAuthApp revoked, Permission changes.

4. Check that Celery workers are running and processing the `webhooks` queue:

```bash
celery -A backend.celery_app inspect active -Q webhooks
```

5. Check backend logs for webhook delivery:

```bash
grep "linear.*webhook" /var/log/cognitivtrust/api.log | tail -30
```

6. Review delivery history in **Linear → Settings → API → OAuth Applications → [CognitivTrust] → Recent deliveries**.

---

### Agent Session Webhook Not Triggering (OAuth App mode)

**Cause:** The "Agent session events" webhook category is not enabled in the Linear OAuth app settings.

**Fix:**

1. Go to the Linear OAuth app settings (**Linear → Settings → API → OAuth Applications → CognitivTrust**).
2. Under **Webhooks**, enable the **Agent session events** category.
3. Save the app.

---

### "Reconnect Required" Status

**Cause:** The existing connection is a legacy user-mode connection (connected as a personal Linear account rather than as the application). This connection type is no longer supported.

**Fix:**

1. A CognitivTrust org admin must click **Disconnect** on the Linear tile.
2. Then click **Connect** and select **OAuth App** mode.
3. A Linear workspace admin must approve the new connection and re-grant team access.

---

### OAuth Redirects to an Error Page or "invalid_redirect_uri"

**Cause:** The redirect URI registered in the Linear OAuth app does not match the `LINEAR_OAUTH_CALLBACK_URL` environment variable.

**Fix:**

1. Verify `LINEAR_OAUTH_CALLBACK_URL` is set correctly in your environment:

```bash
printenv | grep LINEAR
```

2. Confirm the same URL is registered exactly in the Linear OAuth app's **Redirect URI** field (including `https://`, exact path, no trailing slash).
3. If using ngrok for local development, update both the Linear app settings and the environment variable to match the ngrok URL.

---

### Token Expired or Auth Failures (OAuth App mode)

**Cause:** The access token has expired and the automatic refresh failed, or the Linear app install was revoked.

**Fix:**

1. A CognitivTrust org admin must go to **Settings → Integrations → Linear**.
2. Click **Disconnect**, then click **Connect** to reconnect using OAuth App mode.
3. A Linear workspace admin must re-approve the connection and re-grant team access.

---

## API Key — Issues

### "Could Not Authenticate" on Connect

**Cause:** The API key entered is invalid or has been revoked in Linear.

**Fix:**

1. Log in to Linear as the service account.
2. Go to **Settings → API → Personal API keys**.
3. Delete the old key and generate a new one.
4. Return to CognitivTrust **Settings → Integrations → Linear** and reconnect with the new key.

---

### Issues Not Creating in a Team (API Key mode)

**Cause:** The service account is not a member of that Linear team.

**Fix:**

1. A Linear workspace admin must add the service account to the required team via **Linear → Settings → Members** or the team's member settings.
2. After adding the service account, retry issue creation from CognitivTrust.

---

### Webhooks Not Arriving (API Key mode)

**Diagnose:**

1. Confirm the webhook was created in **Linear → Settings → API → Webhooks** and is active.
2. Verify the webhook URL is exactly `https://api.yourdomain.com/v1/plugins/linear/webhooks`.
3. Check that the signing secret in the webhook settings matches what you entered in CognitivTrust **Settings → Integrations → Linear → Manage → Webhook signing secret**.
4. Review delivery history in **Linear → Settings → API → Webhooks → [your webhook] → Recent deliveries**.
5. Check backend logs:

```bash
grep "linear.*webhook" /var/log/cognitivtrust/api.log | tail -30
```

---

### Agent Session Events Not Triggering (API Key mode)

**Cause:** Agent Session events require the CognitivTrust application identity, which is only available in OAuth App mode. They are not available in API Key mode.

**Fix:** If Agent Session events are required, disconnect the API Key connection and reconnect using OAuth App mode. See the [Setup Guide](setup.md).

---

### Service Account Deleted or Key Revoked

**Cause:** The Linear service account was deleted or its API key was revoked, breaking the integration.

**Fix:**

1. Create a new Linear service account (or generate a new API key for an existing account).
2. Add the account to all required Linear teams.
3. In CognitivTrust, go to **Settings → Integrations → Linear**, click **Disconnect**, then reconnect with the new API key.

---

### API Key Exposure Risk

If you suspect the API key has been exposed:

1. Go to **Linear → Settings → API → Personal API keys** (logged in as the service account).
2. Revoke the existing key immediately.
3. Generate a new key.
4. Update the connection in CognitivTrust **Settings → Integrations → Linear**.

---

## Advanced Diagnostics

### Plugin health check

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/linear/checklist
```

### Manual GraphQL test

```bash
curl -X POST https://api.linear.app/graphql \
  -H "Authorization: Bearer <stored-access-token-or-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"query": "{ viewer { id name } }"}'
```

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
