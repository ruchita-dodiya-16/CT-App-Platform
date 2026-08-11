---
title: GitHub Integration — Troubleshooting
tags: [github, troubleshooting, debug, errors, github-app, webhook, token, installation]
description: Diagnose and fix common GitHub integration problems for both App and PAT modes.
---

# GitHub Integration — Troubleshooting

## Configuration Issues

### "GitHub App is not configured"

**Symptom:** The GitHub tile in Settings shows an error, or the backend logs show `GitHub App not configured`.

**Cause:** One or more required environment variables are missing.

**Fix:** Set all four GitHub App env vars and restart the backend:

```bash
GH_APP_ID=123456
GH_APP_PRIVATE_KEY=<base64-encoded PEM, no newlines>
GH_APP_WEBHOOK_SECRET=your_webhook_secret
GH_APP_SLUG=your-app-slug

docker compose restart backend celery-worker
```

Verify the vars are loaded:
```bash
docker compose exec backend printenv | grep GH_APP
```

---

### "Token generation failed" / "authentication failed" (401)

**Cause:** `GH_APP_PRIVATE_KEY` is incorrect or malformatted.

**Diagnose:**
```bash
# Decode and inspect the key
echo "$GH_APP_PRIVATE_KEY" | base64 -d | head -3
# First line should be a valid PEM header (RSA or PKCS#8 format)
```

**Fix:**
```bash
# Re-encode the key correctly (no trailing newline)
base64 -w 0 your-private-key.pem     # Linux
base64 -i your-private-key.pem | tr -d '\n'  # macOS
```

Update `GH_APP_PRIVATE_KEY` and restart.

---

## Installation Issues

### "Installation not found" (404 from GitHub)

**Cause:** The GitHub App is not installed on this org, or the `installation_id` is stale.

**Fix:**
1. Ask the GitHub org admin to go to `https://github.com/apps/{your-slug}` and install the App
2. After installation, GitHub delivers an `installation.created` event to the platform
3. The connection is updated automatically — no manual steps needed

If the installation appears to exist but the 404 persists:
```bash
# Check stored installation IDs
docker compose exec postgres psql -U ct_user ct_platform -c \
  "SELECT provider_data->'installations' FROM plugin_configs WHERE plugin_id='github' AND org_id=<id>;"
```

---

### "Suspended installation"

**Cause:** A GitHub org admin suspended the App on their org.

**Fix:** The GitHub org admin must go to `https://github.com/settings/installations`, find CognitivTrust, and unsuspend it. The platform automatically receives an `installation.unsuspend` event and restores access.

---

### Repositories Not Showing After Connect

**Cause 1:** The GitHub App's repository access is set to **Selected repositories** and the repos weren't included during install.

**Fix:** A GitHub org admin must go to **GitHub → Settings → Applications → Installed GitHub Apps → CognitivTrust → Configure** and either:
- Switch to **All repositories**, or
- Add the specific repositories in the **Repository access** section

**Cause 2:** The repository sync hasn't completed yet.

**Fix:** In **Settings → Integrations → GitHub → Manage**, click **Sync repositories** to trigger a refresh.

---

## Webhook Issues

### "Webhook signature invalid"

**Cause:** `GH_APP_WEBHOOK_SECRET` in the environment does not match the secret configured in GitHub App settings.

**Fix:**
1. Go to **GitHub App Settings → Webhooks**
2. Find the webhook secret field — update it to match `GH_APP_WEBHOOK_SECRET`, or update the env var to match what's in GitHub
3. They must be **identical**
4. Restart the backend: `docker compose restart backend`

**Verify:**
```bash
docker compose logs backend | grep "signature" | tail -20
```

---

### Webhooks Not Delivered

**Diagnose:**
1. Check GitHub App delivery history: **GitHub App Settings → Advanced → Recent Deliveries**
2. Look for failed deliveries (non-200 responses)
3. Check that your backend URL is reachable from the internet (not just localhost)

**Common causes:**
- Backend is behind a firewall blocking GitHub IP ranges
- ngrok tunnel expired (local dev)
- Backend is returning 500 errors — check `docker compose logs backend`

**For local dev:**
```bash
# Check ngrok is running and the URL is correct
curl https://abc123.ngrok.io/v1/plugins/github/webhooks \
  -X POST -H "Content-Type: application/json" -d '{}'
# Expect 400/403, not connection refused
```

---

### Events Arrive but PR Analysis Doesn't Run

**Cause 1:** Celery worker not processing the `default` queue.

```bash
docker compose logs celery-worker | tail -50
docker compose exec celery-worker celery -A celery_app.celery inspect active
```

**Cause 2:** The repository is not enabled in the platform.

**Fix:** Go to **Settings → Integrations → GitHub → Manage** and verify the repository toggle is enabled.

**Cause 3:** The PR event type is not `opened` or `synchronize`.

**Fix:** Only `pull_request.opened` and `pull_request.synchronize` trigger analysis. `pull_request.labeled` and similar events are tracked but don't trigger analysis.

---

## Token & Authentication

### Installation Token Expired

**Cause:** Redis cache was cleared and the token refresh failed.

**Symptom:** API calls fail with `401` but the App is still installed.

**Fix:** Installation tokens refresh automatically when the cache is empty. If refresh is failing:

```bash
# Check Redis connectivity
docker compose exec redis redis-cli ping
# Expected: PONG

# Clear the cached token to force a fresh fetch
docker compose exec redis redis-cli del "github:installation_token:<installation_id>"
```

Then retry the operation — it will generate a new token.

---

### "Bad credentials" from GitHub API

**Diagnose:**
```bash
# Manually generate a JWT and test it
APP_ID=<your_app_id>
# Use the API endpoint to verify the App config
curl -H "Authorization: Bearer <jwt>" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/app
```

If this returns 401, the JWT generation is failing — check `GH_APP_ID` and `GH_APP_PRIVATE_KEY`.

---

## On-Premises PAT Mode

### "401 Unauthorized" on Connect

**Cause:** The PAT is invalid, expired, or lacks required permissions.

**Fix:**
1. Go to **GitHub → Settings → Personal access tokens → Fine-grained tokens**
2. Check the PAT has the required permissions: `Contents: Read`, `Pull requests: Read & Write`, `Webhooks: Read & Write`
3. If expired, regenerate and reconnect

### PAT Webhooks Not Delivering

**Cause:** The backend URL is not reachable from GitHub (firewall, private network).

**Fix:**
1. Allow [GitHub's webhook IP ranges](https://api.github.com/meta) through your firewall
2. Check that the webhook URL is correct: `https://api.yourdomain.com/v1/plugins/github/webhooks/<org_id>`

---

## Multi-Org Issues

### "Wrong org receiving events"

**Cause:** Webhook routing uses `installation.id` from the payload. If the installation map in Redis is stale, events may route incorrectly.

**Fix:**
```bash
# Flush the installation map cache
docker compose exec redis redis-cli del "github:installation_map:*"
```

Events after this will rebuild the map correctly.

---

### Orgs Overlap (Same GitHub Org in Two CognitivTrust Orgs)

This is not supported. A GitHub installation can only be linked to one CognitivTrust org at a time.

**Fix:** Uninstall the GitHub App from the GitHub org, then reinstall it while logged in to the correct CognitivTrust org.

---

## Advanced Diagnostics

### Plugin health check

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/github/checklist
```

### View stored installation IDs

```sql
SELECT
  org_id,
  provider_data->'installations' AS installations,
  connected_at,
  last_health_check_at
FROM plugin_configs
WHERE plugin_id = 'github';
```

### Check recent webhook events

```bash
docker compose logs backend | grep "github.*webhook" | tail -30
```

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [On-Premises PAT Setup](on-prem-pat.md)
