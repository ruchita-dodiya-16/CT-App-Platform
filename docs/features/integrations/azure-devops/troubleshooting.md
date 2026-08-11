---
title: Azure DevOps Integration — Troubleshooting
tags: [azure-devops, troubleshooting, debug, errors, oauth, service-hooks, webhook, token]
description: Diagnose and fix common Azure DevOps integration problems.
---

# Azure DevOps Integration — Troubleshooting

## OAuth & Connection Issues

### "Azure DevOps is not configured"

**Cause:** Required environment variables are not set.

**Fix:** Set the required vars and restart:

```bash
AZURE_DEVOPS_CLIENT_ID=your-app-id
AZURE_DEVOPS_CLIENT_SECRET=your-client-secret

docker compose restart backend celery-worker
```

Verify:
```bash
docker compose exec backend printenv | grep -E "AZURE|ADO|AZDO"
```

---

### OAuth Redirects to Error Page or "invalid_redirect_uri"

**Cause:** The callback URL registered in the Azure DevOps OAuth app does not match `AZURE_DEVOPS_REDIRECT_URI` (or the auto-constructed value from `API_BASE`).

**Fix:**

1. Check the callback URL in your Azure DevOps app registration at [https://app.vsaex.visualstudio.com/app/register](https://app.vsaex.visualstudio.com/app/register)
2. Compare with the platform's expected callback:
   ```bash
   docker compose exec backend printenv AZURE_DEVOPS_REDIRECT_URI
   # If not set, the expected value is: {API_BASE}/v1/auth/oauth/azure_devops/callback
   ```
3. Update one side to match the other exactly (including `https://`, exact path, no trailing slash)

---

### "Authorization failed" or 401 on OAuth Callback

**Cause:** The client secret is incorrect or expired.

**Fix:**
1. Go to your Azure DevOps OAuth app registration
2. Generate a new client secret
3. Update `AZURE_DEVOPS_CLIENT_SECRET` and restart the backend

---

### "Access denied" During Authorization

**Cause:** The authorizing Microsoft account does not have access to the Azure DevOps organization.

**Fix:**
1. Ensure the user authorizing the connection has access to the Azure DevOps org at `dev.azure.com/{org}`
2. If the user is not in the correct AAD tenant, check `AZURE_DEVOPS_TENANT_ID` — it may be restricting to the wrong directory

---

### Token Refresh Fails

**Symptom:** Integration was working but stops after ~24 hours.

**Cause:** The refresh token expired (Azure DevOps refresh tokens expire after 90 days of inactivity) or the OAuth app secret changed.

**Fix:**
1. Go to **Settings → Integrations → Azure DevOps**
2. Click **Disconnect**
3. Click **Connect with Microsoft** to re-authorize

---

## Service Hook Issues

### Service Hooks Not Auto-Registered

**Cause:** The connecting user does not have **Project Collection Administrator** (PCA) role or explicit service-hook permissions.

**Fix (Option 1 — grant permissions):**
1. A PCA must go to **Organization Settings → Security → Permissions** in Azure DevOps
2. Find the user → add to **Project Collection Administrators** or grant the **Manage service hooks** permission

**Fix (Option 2 — manual setup):**
Follow the [Manual Service Hook Setup](setup.md#manual-service-hook-setup) instructions to create subscriptions yourself.

---

### Events Not Arriving at CognitivTrust

**Diagnose:**

1. Check service hook status in Azure DevOps:
   - **Project Settings → Service hooks** → look for failed deliveries (yellow/red icons)
2. Click on a failed subscription → **View history** → inspect the error
3. Test delivery: click **Test** on the subscription

**Common causes and fixes:**

| Error | Cause | Fix |
|-------|-------|-----|
| `Connection refused` | Backend not reachable | Verify backend HTTPS URL; check firewall |
| `SSL certificate error` | Self-signed cert | Use a valid certificate or expose via reverse proxy with valid cert |
| `404 Not Found` | Wrong URL | Correct the URL to `{API_BASE}/v1/plugins/azure_devops/webhooks?org_id={id}` |
| `401 Unauthorized` | HMAC secret mismatch | Update `ADO_WEBHOOK_SECRET` to match what's in the service hook header |
| Delivery history empty | Hook not triggered | Create/update a PR to trigger the event |

**Check backend logs:**
```bash
docker compose logs backend | grep azure_devops | tail -30
```

---

### Events Arrive but PR Analysis Doesn't Run

**Cause 1:** Celery worker not running or not processing the `default` queue.
```bash
docker compose logs celery-worker | tail -30
docker compose exec celery-worker celery -A celery_app.celery inspect active
```

**Cause 2:** The repository is not enabled in the platform.
**Fix:** Go to **Settings → Integrations → Azure DevOps → Manage** and verify the repository toggle is on.

**Cause 3:** Event type not recognized.
**Fix:** Verify the service hook is subscribed to `git.pullrequest.created` and `git.pullrequest.updated` — not just `git.push`.

---

### Service Hook Delivering to Wrong org_id

**Cause:** The `org_id` query parameter in the service hook URL is wrong or missing.

**Fix:**
1. Check the service hook URL in **Project Settings → Service hooks**
2. Verify the URL includes `?org_id={correct_id}`
3. Find your org_id in: **Settings → Organization → General** in the platform

---

## Repository Access

### Repositories Not Showing After Connect

**Cause 1:** The authorized user does not have access to the project containing those repositories.

**Fix:** Re-authorize with an account that has access to all required projects.

**Cause 2:** Project sync hasn't run.

**Fix:** In **Settings → Integrations → Azure DevOps → Manage**, click **Sync** to refresh the project/repository list.

---

### "Access denied" Fetching Repository Content

**Cause:** The OAuth token was authorized by a user without read access to that repository.

**Fix:** Re-connect with an account that has **Reader** or higher access to all target repositories.

---

## Local Development

### Service Hook Not Delivered to localhost

**Cause:** Azure DevOps cannot reach `localhost`.

**Fix:**
1. Start ngrok: `ngrok http 8000`
2. Set `DEV_WEBHOOK_URL=https://<ngrok-url>/v1/plugins/azure_devops/webhooks` in `.env`
3. Update your service hook subscriptions to use the ngrok URL
4. Restart the backend

---

## Advanced Diagnostics

### Plugin health check

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/azure_devops/checklist
```

### View stored token info

```sql
SELECT
  org_id,
  connected_at,
  last_health_check_at,
  provider_data->>'organization_name' AS ado_org
FROM plugin_configs
WHERE plugin_id = 'azure_devops';
```

### Check recent webhook events

```bash
docker compose logs backend | grep "azure_devops.*webhook" | tail -20
```

### Manually trigger a test event

```bash
curl -X POST https://api.yourdomain.com/v1/plugins/azure_devops/webhooks?org_id=<id> \
  -H "Content-Type: application/json" \
  -d '{"eventType":"git.push","resource":{}}'
# Expect 200 (processed) or 400 (validation error, not 500)
```

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
