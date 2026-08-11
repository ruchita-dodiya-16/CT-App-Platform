---
title: Slack Integration — Setup Guide
tags: [slack, setup, developer, oauth, environment-variables, bot-token, webhook, event-subscriptions]
description: Full setup guide for the Slack integration — creating the Slack App, configuring scopes, setting environment variables, and going live.
---

# Slack Integration — Setup Guide

This guide is for **platform engineers** setting up the Slack integration.

**Prerequisites:**
- A Slack workspace where you can create apps
- Your `API_BASE_URL` (the public-facing backend URL, e.g. `https://api.yourdomain.com`)
- For local development: ngrok

---

## Step 1 — Create the Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and click **Create New App**
2. Choose **From scratch**
3. **App Name**: `CognitivTrust` (or your preferred name)
4. **Select workspace**: your development workspace
5. Click **Create App**

You land on the **Basic Information** page.

---

## Step 2 — Copy Credentials into `.env`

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

---

## Step 3 — Add Bot Token Scopes

1. In the left sidebar, click **OAuth & Permissions**
2. Scroll to **Scopes → Bot Token Scopes**
3. Add the following required scopes:

   | Scope | Purpose |
   |-------|---------|
   | `chat:write` | Post to channels the bot is a member of |
   | `chat:write.public` | Post to public channels without joining |
   | `channels:read` | List public channels for the channel picker |
   | `groups:read` | List private channels the bot is invited to |
   | `im:read` | Read DM metadata |
   | `mpim:read` | Read group DM metadata |
   | `users:read` | List workspace users |
   | `team:read` | Read workspace info |

??? "Optional scopes for advanced features"
    | Scope | Purpose |
    |-------|---------|
    | `app_mentions:read` | Receive `app_mention` events |
    | `channels:history` | Read message history (opt-in analysis only) |
    | `channels:join` | Auto-join public channels |
    | `commands` | Register slash commands |
    | `files:read` | Read files shared in channels |
    | `groups:history` | Read private channel history |
    | `im:history` | Read DM history |
    | `im:write` | Open DMs with users |
    | `users:read.email` | Map Slack users to platform accounts |

---

## Step 4 — Configure the Redirect URL

1. On **OAuth & Permissions**, scroll to **Redirect URLs**
2. Click **Add New Redirect URL** and enter:
   ```
   {API_BASE_URL}/v1/auth/oauth/slack/callback
   ```
   Example: `https://api.yourdomain.com/v1/auth/oauth/slack/callback`

   !!! warning "Correct path"
       The path is `/v1/auth/oauth/slack/callback` — **not** `/v1/plugins/slack/oauth/callback`. The URL must be HTTPS for any non-localhost workspace.

3. Click **Add** → **Save URLs**

---

## Step 5 — Enable Event Subscriptions

1. Click **Event Subscriptions** in the left sidebar
2. Toggle **Enable Events** to **On**
3. Set **Request URL** to:
   ```
   {API_BASE_URL}/v1/plugins/slack/webhooks
   ```
4. Slack sends a `url_verification` challenge immediately — the platform handles it automatically. The URL shows ✅ Verified when successful.
5. Under **Subscribe to bot events**, add:
   - `app_home_opened`
   - `app_mention`
   - `app_uninstalled`
   - `tokens_revoked`
   - `message.im`
6. Click **Save Changes**

---

## Step 6 — Configure Interactivity

1. Click **Interactivity & Shortcuts** in the left sidebar
2. Toggle **Interactivity** to **On**
3. Set **Request URL** to:
   ```
   {API_BASE_URL}/v1/plugins/slack/webhooks
   ```
4. Click **Save Changes**

---

## Step 7 — Set App Home (Optional)

For a polished user experience:

1. Click **App Home** in the left sidebar
2. Under **Show Tabs**, enable **Home Tab** and **Messages Tab**
3. Check **Allow users to send Slash commands and messages from the messages tab**

---

## Step 8 — Restart the Backend

After updating `.env`:

```bash
docker compose restart backend celery-worker
```

Verify the variables loaded:
```bash
docker compose exec backend printenv | grep SLACK
```

---

## Step 9 — Install the App to Your Workspace

1. Navigate to **Settings → Integrations → Slack** in the platform UI
2. Click **Add to Slack**
3. You are redirected to Slack's consent page — authorize the bot
4. You are redirected back to the platform with a green **Connected** status

---

## Step 10 — Configure the Notification Channel

1. In the platform, go to **Settings → Integrations → Slack → Manage**
2. The **Notification Channel** dropdown shows all channels the bot can post to
3. Select your desired notification channel
4. Click **Save**

To add the bot to a private channel: run `/invite @CognitivTrust` inside the channel, then the channel appears in the dropdown.

---

## Environment Variables Reference

### Required

| Variable | Description |
|----------|-------------|
| `SLACK_CLIENT_ID` | OAuth V2 client ID from **Basic Information → App Credentials** |
| `SLACK_CLIENT_SECRET` | OAuth V2 client secret |
| `SLACK_SIGNING_SECRET` | Request signing secret — used to verify inbound webhook signatures |

### Optional

| Variable | Description |
|----------|-------------|
| `SLACK_BOT_SCOPES` | Override the default OAuth scope list for the install URL |

### Dev/Test Only (Never Use in Production)

| Variable | Description |
|----------|-------------|
| `SLACK_DEV_MODE=true` | Bypass DB token lookup; use `SLACK_BOT_TOKEN` directly |
| `SLACK_BOT_TOKEN=xoxb-...` | Static bot token for local testing |
| `SLACK_DEV_ORG_ID=1` | Fallback org_id when no `team_id` match in DB |
| `SLACK_DEV_CHANNEL=#channel-id` | Fallback channel ID when none configured in DB |

---

## On-Premises Mode (Bring Your Own Slack App)

For self-hosted deployments where users register their own Slack app using a pre-filled manifest wizard built into the platform.

See [On-Premises Manifest Wizard](on-prem-manifest.md).

---

## Local Development

### Expose localhost with ngrok

Slack requires a public HTTPS URL for event subscriptions:

```bash
ngrok http 8000
# e.g. https://abc123.ngrok.io
```

Set the Event Subscriptions URL to:
```
https://abc123.ngrok.io/v1/plugins/slack/webhooks
```

For local OAuth, set the redirect URL to:
```
https://abc123.ngrok.io/v1/auth/oauth/slack/callback
```

!!! note "Each ngrok restart changes the URL"
    Update both the Slack app settings and your `.env` each time ngrok restarts. Use a paid ngrok plan for a stable subdomain during development.

### Dev Mode Testing

Set these in `.env` to test notifications without going through the full OAuth flow:

```bash
SLACK_DEV_MODE=true
SLACK_BOT_TOKEN=xoxb-your-static-token
SLACK_DEV_CHANNEL=C0123ABCDEF    # use channel ID, not #name
```

---

## Verification Checklist

- [ ] `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_SIGNING_SECRET` set in backend env
- [ ] Bot token scopes added in Slack App settings
- [ ] Redirect URL configured (HTTPS, exact path)
- [ ] Event Subscriptions URL verified (green checkmark in Slack)
- [ ] Interactivity URL set
- [ ] Backend restarted after env changes
- [ ] App installed via **Add to Slack** from platform UI
- [ ] Notification channel configured in **Settings → Integrations → Slack → Manage**
- [ ] Test notification sent successfully

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises Manifest Wizard](on-prem-manifest.md)
- [Environment Variables reference](../../development/environment-variables.md)
