---
title: Slack Integration
tags: [slack, oauth, webhook, chat, notifications, developer, setup, bot, pr-analysis, troubleshooting]
---

# Slack Integration

The Slack integration connects CognitivTrust to a Slack workspace so the platform can deliver PR analysis verdicts, security alerts, and governance notifications to any configured channel.

**What it does:**

- Sends a Block Kit card to the configured notification channel every time a PR analysis pipeline completes (`approve` / `review` / `escalate` verdict)
- Sends security alerts with verdict-aware styling: ✅ green (approve), ⚠️ amber (review), 🚨 red (escalate)
- Lets admins pick the notification channel from a dropdown in **Settings → Integrations → Slack → Manage**
- Accepts inbound Events API webhooks from Slack (event routing, `url_verification` challenge)

**Credential type**: `BOT_TOKEN` (obtained via OAuth V2 install; stored per-org in `plugin_configs`)

---

## How It Works — End-to-End Flow

### 1. Install (OAuth V2)

```
Admin clicks "Install" in the platform UI
  → GET /v1/plugins/slack/oauth/install?org_id=<id>
  → SlackPlugin.get_oauth_install_url() builds Slack authorize URL
  → Browser → Slack consent page
  → Slack redirects to GET /v1/auth/oauth/slack/callback?code=...&state=...
  → _complete_plugin_oauth() calls SlackPlugin.exchange_oauth_code()
  → SlackPlugin.connect() persists bot token + team_id + scopes to plugin_configs
  → Browser redirected to /settings/integrations?connected=slack
```

### 2. Configure notification channel

```
Admin opens Settings → Integrations → Slack → Manage
  → SlackChatConfig component loads channels via GET /v1/plugins/slack/channels
  → Admin picks a channel and clicks Save
  → PATCH /v1/plugins/slack/chat-config { notification_channel: "C0123ABCDEF" }
  → SlackPlugin.update_config() writes channel to plugin_configs.config
```

### 3. PR analysis → Slack notification

```
PR push on GitHub
  → GitHub App webhook → run_pr_analysis_pipeline Celery task
  → Phase 3 agent produces recommendation.action (approve/review/escalate)
  → _handle_phase3_outputs() → _send_chat_alert()
  → ChatIntegrationService.notify_security_alert()
  → SlackPlugin.notify_formatted()
  → SlackPlugin._get_notification_channel() reads channel from DB
  → SlackPlugin.send_message() → POST https://slack.com/api/chat.postMessage
  → Block Kit card appears in the configured channel
```

### 4. Inbound Events API webhooks

```
Slack POSTs signed event to POST /v1/plugins/slack/webhooks
  → receive_webhook() reads body
  → SlackPlugin.resolve_org_id() maps team_id → org_id
  → SlackPlugin.handle_webhook()
    ├─ url_verification → returns {"challenge": "..."} inline (not persisted)
    └─ all other events → {"status": "processed", "event_type": "..."}
```

> **Note on signature verification**: Inbound Slack Events API webhooks are currently routed through the generic webhook endpoint. The `verify_slack_signature()` method (HMAC-SHA256 with `SLACK_SIGNING_SECRET`) is implemented on the plugin but is not yet wired into the route-level `_verify_webhook_signature` helper. For production use, ensure `SLACK_SIGNING_SECRET` is set and that inbound events are sent over HTTPS.

---

## File Map

| File | Purpose |
|------|---------|
| `backend/plugins/chat/slack/plugin.py` | `SlackPlugin` — OAuth, send_message, format_message (Block Kit), handle_webhook, verify_slack_signature |
| `backend/plugins/chat/base_chat.py` | `BaseChatPlugin`, message dataclasses (`PREventMessage`, `SecurityAlertMessage`, …) |
| `backend/services/chat_integration_service.py` | Provider-agnostic service used by Celery tasks and AI agents |
| `backend/tasks/pr_analysis_tasks.py` | `_send_chat_alert()`, `_handle_phase3_outputs()` — wires PR analysis verdict into Slack |
| `backend/api/v1/routes/plugins.py` | Routes: OAuth install, webhook receiver, chat config, send notification |
| `frontend/src/pages/IntegrationSetupPage.jsx` | `SlackChatConfig` component — channel picker + test notification UI |

---

## Message Formats

### SecurityAlertMessage (PR analysis verdict)

Rendered by `SlackPlugin._fmt_security_alert()`. Verdict drives emoji and CTA:

| Verdict | Emoji | CTA |
|---------|-------|-----|
| `escalate` | 🚨 | "Block merge until resolved." |
| `review` | ⚠️ | "Review before merging." |
| `approve` | ✅ | "Safe to merge." |

Block Kit structure:
```
[section] {emoji} *{title}*
           {repo} · {PR link}
           {findings_summary}
           {CTA line}
[actions]  [View PR] button
[context]  CognitivTrust Security
```

### Additional message types

`PREventMessage`, `DeploymentMessage`, `AttachmentMessage` — available via `ChatIntegrationService`. See `base_chat.py` for dataclass fields.

---

## API Routes

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/v1/plugins/slack/oauth/install` | JWT | Initiate OAuth V2 install; requires `?org_id=` |
| `GET` | `/v1/auth/oauth/slack/callback` | none | OAuth callback (unified); completes install |
| `POST` | `/v1/plugins/slack/webhooks` | Slack signature | Inbound Events API, slash commands, interactivity |
| `POST` | `/v1/plugins/slack/connect` | JWT | Manual connect with a bot token |
| `POST` | `/v1/plugins/slack/disconnect` | JWT+admin | Revoke and remove |
| `GET` | `/v1/plugins/slack/channels` | JWT | List accessible channels |
| `GET` | `/v1/plugins/slack/chat-config` | JWT | Read notification channel config |
| `PATCH` | `/v1/plugins/slack/chat-config` | JWT+admin | Set notification channel |
| `POST` | `/v1/plugins/slack/send-notification` | JWT+admin | Ad-hoc test notification |
| `GET` | `/v1/plugins/slack/checklist` | JWT | Integration health checklist |

---

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SLACK_CLIENT_ID` | Yes (OAuth) | OAuth V2 client ID from **Slack App → Basic Information** |
| `SLACK_CLIENT_SECRET` | Yes (OAuth) | OAuth V2 client secret |
| `SLACK_SIGNING_SECRET` | Yes (webhooks) | Request signing secret — webhooks rejected if missing |
| `SLACK_BOT_SCOPES` | No | Override default scope list for the OAuth authorize URL |

**Dev/test-only variables** (never enable in production):

| Variable | Description |
|----------|-------------|
| `SLACK_DEV_MODE=true` | Bypass DB token lookup; use `SLACK_BOT_TOKEN` directly |
| `SLACK_BOT_TOKEN=xoxb-...` | Static bot token for local testing |
| `SLACK_DEV_ORG_ID=1` | Fallback org_id when webhook has no recognizable `team_id` |
| `SLACK_DEV_CHANNEL=#channel-id` | Fallback notification channel when none is configured in DB |

---

## Bot Token Scopes Required

| Scope | Why |
|-------|-----|
| `chat:write` | Post to channels the bot is a member of |
| `chat:write.public` | Post to any public channel without joining |
| `channels:read` | List public channels for the channel picker |
| `groups:read` | List private channels the bot is invited to |
| `im:read` | Read DM info |
| `mpim:read` | Read group DM info |
| `users:read` | List workspace users |
| `team:read` | Read workspace/team info |

---

## App Setup Walkthrough

Complete these steps once per deployment environment (dev, staging, prod).

**Prerequisites**: A Slack workspace where you can create apps, and your `API_BASE_URL` (the base URL of your backend, e.g. `https://api.example.com`).

### Step 1 — Create the Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and click **Create New App**
2. Choose **From scratch**
3. App Name: `CognitivTrust` (or your preferred name)
4. Select your development workspace → **Create App**

You land on the **Basic Information** page.

### Step 2 — Copy credentials into your `.env`

On the **Basic Information** page, under **App Credentials**, copy:

- **Client ID** → `SLACK_CLIENT_ID`
- **Client Secret** → `SLACK_CLIENT_SECRET`
- **Signing Secret** → `SLACK_SIGNING_SECRET`

```bash
# .env (backend)
SLACK_CLIENT_ID=12345678901.98765432109
SLACK_CLIENT_SECRET=abcdef1234567890abcdef1234567890
SLACK_SIGNING_SECRET=abcdef1234567890abcdef1234567890
```

### Step 3 — Add Bot Token Scopes

1. In the left sidebar, click **OAuth & Permissions**
2. Scroll to **Scopes → Bot Token Scopes**
3. Add all scopes from the [Bot Token Scopes Required](#bot-token-scopes-required) table above, plus any additional scopes your use case requires (see full scope list below)

??? "Full scope list for advanced features"
    | Scope | Purpose |
    |-------|---------|
    | `app_mentions:read` | Receive `app_mention` events |
    | `channels:history` | Read message history (opt-in analysis only) |
    | `channels:join` | Auto-join public channels |
    | `commands` | Register slash commands |
    | `files:read` | Read files shared in channels |
    | `groups:history` | Read private channel history (opt-in analysis only) |
    | `groups:write` | Create and manage private channels |
    | `im:history` | Read DM history |
    | `im:write` | Open DMs with users |
    | `incoming-webhook` | Post via incoming webhook URLs |
    | `users:read.email` | Map Slack users to platform accounts |

### Step 4 — Configure the Redirect URL

1. On **OAuth & Permissions**, scroll to **Redirect URLs**
2. Click **Add New Redirect URL** and enter:

```
{API_BASE_URL}/v1/auth/oauth/slack/callback
```

> The path is `/v1/auth/oauth/slack/callback` — **not** `/v1/plugins/slack/oauth/callback`. The URL must be HTTPS for any non-localhost workspace.

### Step 5 — Enable Event Subscriptions

1. Click **Event Subscriptions** in the sidebar
2. Toggle **Enable Events** to On
3. Set the **Request URL** to `{API_BASE_URL}/v1/plugins/slack/webhooks`

Slack immediately sends a `url_verification` challenge — the platform handles it automatically.

4. Under **Subscribe to bot events**, add at minimum: `app_home_opened`, `app_mention`, `app_uninstalled`, `tokens_revoked`, `message.im`

### Step 6 — Configure Interactivity

1. Click **Interactivity & Shortcuts** in the sidebar
2. Toggle **Interactivity** to On
3. Set **Request URL** to `{API_BASE_URL}/v1/plugins/slack/webhooks` (same endpoint as Event Subscriptions)

### Step 7 — Connect in the Platform

1. Navigate to **Settings → Integrations**
2. Find **Slack** and click **Install**
3. Click **Allow** on Slack's consent screen
4. Back in the platform, click **Manage** on the Slack card
5. Select a **Notification Channel** from the dropdown → **Save**
6. Click **Send Test Notification** to verify

### URL Reference

| Where in Slack Developer Console | URL |
|----------------------------------|-----|
| OAuth & Permissions → Redirect URLs | `{API_BASE_URL}/v1/auth/oauth/slack/callback` |
| Event Subscriptions → Request URL | `{API_BASE_URL}/v1/plugins/slack/webhooks` |
| Interactivity → Request URL | `{API_BASE_URL}/v1/plugins/slack/webhooks` |
| Slash Commands → Request URL | `{API_BASE_URL}/v1/plugins/slack/webhooks` |

### Local Development with ngrok

```bash
ngrok http 8000
```

Use the HTTPS ngrok URL wherever `{API_BASE_URL}` appears in the Slack Developer Console. Then set dev mode in your `.env`:

```bash
SLACK_DEV_MODE=true
SLACK_BOT_TOKEN=xoxb-your-installed-bot-token
SLACK_DEV_ORG_ID=1
SLACK_DEV_CHANNEL=C0123ABCDEF
SLACK_SIGNING_SECRET=your-signing-secret
```

> Point ngrok directly at port 8000 (the FastAPI backend), not port 80/443. Do **not** use the `/api/` prefix when pointing ngrok at port 8000.

---

## Testing

```bash
cd backend

# All chat/Slack tests (no DB or network required — fully mocked)
python -m pytest tests/test_chat_message_formatting.py tests/test_chat_integration_service_formatted.py -v

# With coverage
python -m pytest tests/test_chat_message_formatting.py tests/test_chat_integration_service_formatted.py \
  --cov=plugins.chat --cov=services.chat_integration_service --cov-report=term-missing -v
```

For full end-to-end testing, set dev mode variables and trigger via the platform UI:

```
Settings → Integrations → Slack → Manage → Send Test Notification
```

---

## Troubleshooting

### Quick checklist

```bash
# 1. Slack connected?
curl -H "Authorization: Bearer <jwt>" http://localhost/api/v1/plugins/slack/checklist

# 2. Channel configured?
curl -H "Authorization: Bearer <jwt>" http://localhost/api/v1/plugins/slack/chat-config

# 3. Send test notification
curl -X POST -H "Authorization: Bearer <jwt>" \
  -H "Content-Type: application/json" \
  -d '{"text":"smoke test"}' \
  http://localhost/api/v1/plugins/slack/send-notification

# 4. Worker queue health
docker compose exec celery-worker celery -A celery_app.celery inspect active_queues

# 5. Recent logs
docker compose logs backend | grep -i slack | tail -30
docker compose logs celery-worker | grep -i slack | tail -30
```

---

### OAuth & Install

**"redirect_uri_mismatch" after clicking Allow**

The Redirect URL configured in Slack Developer Console doesn't match. The URL must be exactly `{API_BASE_URL}/v1/auth/oauth/slack/callback` — not `/v1/plugins/slack/oauth/callback`, not HTTP, no trailing slash.

**OAuth callback returns "no_token" or "connect_failed"**

```bash
docker compose logs backend | grep "Plugin OAuth"
```

Common causes: `SLACK_CLIENT_ID` or `SLACK_CLIENT_SECRET` wrong (restart backend after env changes), authorization code expired (retry the flow), server clock skew (ensure NTP).

**"Plugin 'slack' not connected" after a successful install**

```bash
docker compose exec backend python -c "
from database.db import get_db_session
from database.repositories.plugin_repo import PluginConfigRepository
with get_db_session() as s:
    rows = PluginConfigRepository(s).list_connected(org_id=1)
    print([(r.plugin_id, r.status) for r in rows])
"
```

If no `slack` row exists, check backend logs for `SlackPlugin.connect` errors around install time.

---

### Notifications

**PR analysis completes but no Slack message arrives**

Work through this checklist:

1. **Is Slack connected?** — Settings → Integrations should show a green dot
2. **Is a notification channel configured?** — Settings → Integrations → Slack → Manage → channel must be selected
3. **Is the bot in the channel?** — For private channels, run `/invite @CognitivTrust` inside the channel
4. **Did the Celery task finish?**

   ```bash
   docker compose logs celery-worker | grep "PR analysis notification"
   ```

5. **Test the send path:**

   ```bash
   curl -X POST http://localhost/api/v1/plugins/slack/send-notification \
     -H "Authorization: Bearer <your-jwt>" \
     -H "Content-Type: application/json" \
     -d '{"text": "test from troubleshooting"}'
   ```

6. **Check backend logs:**

   ```bash
   docker compose logs backend | grep -E "chat\.postMessage|slack.*failed" | tail -20
   ```

**"No notification channel configured"**

Navigate to Settings → Integrations → Slack → Manage, select a channel from the dropdown, and click Save. If the dropdown is empty, the bot token may lack `channels:read` scope — reinstall after adding the scope.

**"channel_not_found" or "not_in_channel"**

| Error | Fix |
|-------|-----|
| `channel_not_found` | Re-pick the channel in the Manage UI (channel may have been deleted) |
| `not_in_channel` | Add `chat:write.public` scope and reinstall |
| `is_archived` | Unarchive the channel or pick a different one |

**Test notification works but PR analysis notifications don't**

Check that Phase 3 is completing and Celery `analysis` queue is healthy:

```bash
docker compose exec celery-worker celery -A celery_app.celery inspect active_queues
docker compose logs celery-worker | grep "Phase 3" | tail -10
```

---

### Webhooks & Events

**405 Method Not Allowed on `/v1/plugins/slack/webhooks`**

Cause: nginx redirecting `POST` → HTTPS with a `301` (which may become a `GET`). The proxy now uses `308 Permanent Redirect`. Rebuild the proxy:

```bash
docker compose build proxy && docker compose up -d proxy
```

For local dev, bypass the proxy by pointing ngrok directly at port 8000.

**Slack URL verification fails (no green checkmark)**

1. Verify the backend is running: `curl http://localhost/api/health`
2. Verify ngrok tunnel is active
3. Confirm the URL in Event Subscriptions has no trailing slash and no `/api/` prefix when using ngrok on port 8000
4. Check logs: `docker compose logs backend | grep url_verification`

**"Invalid signature" on incoming webhooks**

Copy the Signing Secret from Slack Developer Console → **Basic Information → App Credentials → Signing Secret** and update `SLACK_SIGNING_SECRET`. Restart the backend. Also triggers on clock skew (> 5 minutes) or body modification in transit.

**Events arrive (HTTP 200) but nothing happens**

```bash
docker compose logs celery-worker | tail -50
docker compose exec celery-worker celery -A celery_app.celery inspect active
docker compose restart celery-worker
```

**Events arrive but org_id can't be resolved** (`resolve_org_id: team_id=T0123 not matched in DB`)

Reconnect via OAuth — the full OAuth flow stores `team_id` in `provider_data`. Or set `SLACK_DEV_ORG_ID=1` as a dev workaround.

---

### Bot Scopes & Permissions

**"missing_scope" error from Slack API**: Add the missing scope in Slack Developer Console → OAuth & Permissions → Bot Token Scopes, then reinstall the app.

**Bot doesn't appear in channel list**: Add `channels:read` scope and reinstall.

**Bot can't post to a private channel**: Run `/invite @CognitivTrust` inside the channel. `chat:write.public` only applies to public channels.

---

### Dev Mode

**"No bot_token or webhook_url available"**: Ensure `SLACK_DEV_MODE=true`, `SLACK_BOT_TOKEN=xoxb-...`, and `SLACK_DEV_CHANNEL=C0123ABCDEF` (channel ID, not display name) are all set.

**Dev mode token sends to wrong channel**: `SLACK_DEV_CHANNEL` is only a fallback when `notification_channel` is not in the database. To force the env var, clear the DB value:

```bash
docker compose exec postgres psql -U ct_user ct_platform -c \
  "UPDATE plugin_configs SET config = config - 'notification_channel' WHERE plugin_id = 'slack';"
```

---

## See Also

- [Integrations Troubleshooting](troubleshooting.md)
- [Plugin System — BaseChatPlugin](../plugin-system/developer-guide.md)
- [Environment Variables reference](../../development/environment-variables.md)
- [Testing Guide](../../development/testing.md)
