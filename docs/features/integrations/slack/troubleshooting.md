---
title: Slack Integration — Troubleshooting
tags: [slack, troubleshooting, debug, errors, oauth, webhook, bot-token, signature, events]
description: Diagnose and fix common Slack integration problems — connection, webhooks, notifications, and dev mode.
---

# Slack Integration — Troubleshooting

## Connection Issues

### "Slack is not configured" / Missing Credentials

**Cause:** `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, or `SLACK_SIGNING_SECRET` are not set.

**Fix:**
```bash
# Verify variables are set
docker compose exec backend printenv | grep SLACK

# Set them in .env and restart
SLACK_CLIENT_ID=12345678901.98765432109
SLACK_CLIENT_SECRET=abcdef...
SLACK_SIGNING_SECRET=abcdef...

docker compose restart backend
```

---

### OAuth Install Redirects to Error Page

**Cause 1:** Redirect URL mismatch — the URL in Slack App Settings doesn't match the backend.

**Fix:**
1. In Slack App → **OAuth & Permissions → Redirect URLs**, verify the URL is exactly:
   `{API_BASE}/v1/auth/oauth/slack/callback`
2. The path must be `/v1/auth/oauth/slack/callback` (not `/v1/plugins/slack/oauth/callback`)
3. Must be HTTPS for non-localhost

**Cause 2:** Slack App is not installed to the workspace yet.

**Fix:** In Slack App Settings → **Install App** → click **Install to Workspace** before using the platform's Add to Slack flow.

---

### "invalid_client_id" or "invalid_code"

**Cause:** `SLACK_CLIENT_ID` or `SLACK_CLIENT_SECRET` is wrong.

**Fix:** Re-copy both values from **Slack App → Basic Information → App Credentials** and update `.env`.

---

### Bot Token Revoked

**Symptom:** Notifications stop; logs show "token_revoked" or "invalid_auth".

**Cause:** The Slack App was uninstalled from the workspace, or the bot token was manually revoked.

**Fix:**
1. Go to **Settings → Integrations → Slack → Disconnect**
2. Go back and click **Add to Slack** to reconnect

---

## Webhook Issues

### URL Verification Fails (No Green Checkmark in Slack)

**Symptom:** The Event Subscriptions URL shows a red error instead of ✅ Verified.

**Fix:**
1. Verify the backend is running: `curl https://api.yourdomain.com/v1/health`
2. Confirm the URL in Event Subscriptions has no trailing slash
3. For local dev, verify ngrok is running and the URL is current
4. Check backend logs:
   ```bash
   docker compose logs backend | grep url_verification
   ```
5. The URL should be `{API_BASE}/v1/plugins/slack/webhooks` — not a different path

---

### "Invalid signature" on Incoming Webhooks

**Cause 1:** `SLACK_SIGNING_SECRET` doesn't match the app's signing secret.

**Fix:**
1. Go to **Slack App → Basic Information → App Credentials → Signing Secret**
2. Copy the value and update `SLACK_SIGNING_SECRET` in `.env`
3. Restart backend: `docker compose restart backend`

**Cause 2:** Server clock skew > 5 minutes.

**Fix:** Sync the server clock:
```bash
sudo ntpdate -u pool.ntp.org
# or ensure your NTP daemon is running
```

---

### Events Arrive (HTTP 200) but Nothing Happens

**Cause 1:** Celery worker not processing the `webhooks` queue.
```bash
docker compose logs celery-worker | tail -50
docker compose exec celery-worker celery -A celery_app.celery inspect active
docker compose restart celery-worker
```

**Cause 2:** Event type not recognized or not subscribed.

**Fix:** Verify in **Slack App → Event Subscriptions → Subscribe to bot events** that the required bot events are added: `app_mention`, `app_uninstalled`, `tokens_revoked`, `message.im`.

---

### Events Arrive but org_id Can't Be Resolved

**Symptom:** Logs show `resolve_org_id: team_id=T0123 not matched in DB`.

**Cause:** The OAuth flow was not completed for this workspace, so the `team_id` → `org_id` mapping doesn't exist.

**Fix:**
1. Reconnect via OAuth — the full OAuth flow stores `team_id` in `provider_data`
2. Or for local dev, set `SLACK_DEV_ORG_ID=1` as a temporary workaround

---

## Notification Issues

### No Notifications Being Sent

**Diagnose:**

1. Verify the Slack integration is connected (green dot in Settings → Integrations)
2. Verify a notification channel is configured: **Settings → Integrations → Slack → Manage**
3. Check that PR analysis is completing successfully:
   ```bash
   docker compose logs celery-worker | grep "pr_analysis" | tail -20
   ```
4. Send a test notification: **Settings → Integrations → Slack → Manage → Send Test Notification**

---

### Bot Posts to Wrong Channel

**Cause:** The configured `notification_channel` in the database is outdated.

**Fix:** Go to **Settings → Integrations → Slack → Manage**, reselect the correct channel, and click **Save**.

To force-clear the cached channel for testing:
```bash
docker compose exec postgres psql -U ct_user ct_platform -c \
  "UPDATE plugin_configs SET config = config - 'notification_channel' WHERE plugin_id = 'slack';"
```

---

### Bot Can't Post to a Private Channel

**Symptom:** "channel_not_found" or "not_in_channel" error in logs.

**Fix:** The bot must be a member of private channels. In Slack:
```
/invite @CognitivTrust
```
in the target channel. Then reselect the channel in **Settings → Integrations → Slack → Manage**.

---

## Bot Scopes & Permissions

### "missing_scope" Error from Slack API

**Cause:** A required bot scope was not added when the app was created.

**Fix:**
1. Go to **Slack App → OAuth & Permissions → Bot Token Scopes**
2. Add the missing scope (refer to the [required scopes list](setup.md#step-3--add-bot-token-scopes))
3. After adding scopes, you must **reinstall** the app to your workspace:
   - **Slack App → Install App → Reinstall to workspace**
4. After reinstall, reconnect from the platform if prompted

---

### Bot Doesn't Appear in Channel List

**Cause:** `channels:read` scope is missing.

**Fix:** Add `channels:read` scope and reinstall the app.

---

## Dev Mode Issues

### "No bot_token or webhook_url available"

**Cause:** Dev mode is enabled but the required env vars aren't set.

**Fix:** Set all three dev mode variables:
```bash
SLACK_DEV_MODE=true
SLACK_BOT_TOKEN=xoxb-your-token-here
SLACK_DEV_CHANNEL=C0123ABCDEF    # channel ID, not display name
```

!!! warning
    Never set `SLACK_DEV_MODE=true` in production. It bypasses the database token lookup.

---

### Dev Mode Token Sending to Wrong Channel

**Cause:** The database has a `notification_channel` set that overrides `SLACK_DEV_CHANNEL`.

**Fix:** Clear the DB value to force the env var fallback:
```bash
docker compose exec postgres psql -U ct_user ct_platform -c \
  "UPDATE plugin_configs SET config = config - 'notification_channel' WHERE plugin_id = 'slack';"
```

---

## Advanced Diagnostics

### Plugin health check

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/slack/checklist
```

### Check stored bot token info

```sql
SELECT
  org_id,
  connected_at,
  provider_data->>'team_id' AS slack_team_id,
  config->>'notification_channel' AS channel
FROM plugin_configs
WHERE plugin_id = 'slack';
```

### Test a notification manually

```bash
# Replace <admin-token> with a valid JWT
curl -X POST https://api.yourdomain.com/v1/plugins/slack/send-notification \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"message": "Test notification from CognitivTrust"}'
```

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [On-Premises Manifest Wizard](on-prem-manifest.md)
