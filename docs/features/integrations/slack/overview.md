---
title: Slack Integration — Overview & Features
tags: [slack, oauth, webhook, chat, notifications, bot, pr-analysis]
description: What the Slack integration does, its capabilities, and how it fits into CognitivTrust.
---

# Slack Integration

## What Does This Integration Do?

The Slack integration connects CognitivTrust to a Slack workspace so the platform can deliver PR analysis verdicts, security alerts, and governance notifications to any configured channel — in real time.

**Key capabilities:**

- **Security alert notifications**: Posts a Block Kit card to the configured Slack channel every time a PR analysis pipeline completes with an `approve`, `review`, or `escalate` verdict
- **Verdict-aware styling**: Each alert is color-coded and emoji-tagged: ✅ green (approve), ⚠️ amber (review), 🚨 red (escalate)
- **Channel management**: Admins pick the notification channel from a dropdown in **Settings → Integrations → Slack → Manage**
- **Inbound Events API**: Accepts inbound webhook events from Slack for slash commands, app mentions, and interactivity
- **On-premises BYO mode**: Self-hosted deployments can register their own Slack app using a pre-filled manifest wizard

---

## Connection Modes

### Cloud (OAuth V2)

The platform manages a shared Slack App. Clicking "Add to Slack" installs it into your workspace in seconds via the standard Slack OAuth V2 flow.

- Tokens stored per-org in the database (Fernet-encrypted)
- Tokens auto-refresh as needed
- No manual Slack app creation required

### On-Premises (Bring Your Own Slack App)

For self-hosted deployments, admins create their own Slack app using a pre-filled manifest and connect it via a 3-step wizard.

See [On-Premises Manifest Wizard](on-prem-manifest.md) for the step-by-step guide.

---

## Notification Format

### Security Alert (PR Analysis Verdict)

All PR analysis verdicts are delivered as Slack Block Kit cards:

| Verdict | Emoji | CTA |
|---------|-------|-----|
| `escalate` | 🚨 | "Block merge until resolved." |
| `review` | ⚠️ | "Review before merging." |
| `approve` | ✅ | "Safe to merge." |

```
[section]  🚨 *Security Escalation: <PR Title>*
           repo/name · PR #123 · [View PR]
           Brief summary of findings
           🚨 Block merge until resolved.
[actions]  [View PR] button
[context]  CognitivTrust Security
```

---

## Bot Token Scopes

| Scope | Purpose |
|-------|---------|
| `chat:write` | Post to channels the bot is a member of |
| `chat:write.public` | Post to public channels without joining |
| `channels:read` | List public channels for the channel picker |
| `groups:read` | List private channels the bot is invited to |
| `im:read` | Read DM info |
| `users:read` | List workspace users |
| `team:read` | Read workspace/team info |

---

## API Routes

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/v1/plugins/slack/oauth/install` | JWT | Initiate OAuth V2 install |
| `GET` | `/v1/auth/oauth/slack/callback` | none | OAuth callback — completes install |
| `POST` | `/v1/plugins/slack/webhooks` | Slack signature | Inbound Events API and interactivity |
| `POST` | `/v1/plugins/slack/connect` | JWT | Manual connect with a bot token |
| `POST` | `/v1/plugins/slack/disconnect` | JWT+admin | Revoke and remove |
| `GET` | `/v1/plugins/slack/channels` | JWT | List accessible channels |
| `GET` | `/v1/plugins/slack/chat-config` | JWT | Read notification channel config |
| `PATCH` | `/v1/plugins/slack/chat-config` | JWT+admin | Set notification channel |
| `POST` | `/v1/plugins/slack/send-notification` | JWT+admin | Ad-hoc test notification |
| `GET` | `/v1/plugins/slack/checklist` | JWT | Integration health checklist |

---

## End-to-End Flow

### 1. Install (OAuth V2)

```
Admin clicks "Add to Slack"
  → GET /v1/plugins/slack/oauth/install?org_id=<id>
  → Browser → Slack consent page
  → Slack redirects to GET /v1/auth/oauth/slack/callback?code=...&state=...
  → SlackPlugin.exchange_oauth_code()
  → Bot token + team_id + scopes stored in plugin_configs
  → Redirected to /settings/integrations?connected=slack
```

### 2. Configure Channel

```
Admin opens Settings → Integrations → Slack → Manage
  → Channels loaded via GET /v1/plugins/slack/channels
  → Admin selects channel → Save
  → PATCH /v1/plugins/slack/chat-config { notification_channel: "C0123ABCDEF" }
```

### 3. PR Analysis → Notification

```
PR pushed to GitHub / Azure DevOps
  → Webhook received → run_pr_analysis_pipeline Celery task
  → Phase 3 agent → verdict (approve/review/escalate)
  → ChatIntegrationService.notify_security_alert()
  → SlackPlugin.notify_formatted()
  → POST https://slack.com/api/chat.postMessage
  → Block Kit card in configured channel
```

---

## File Map

| File | Purpose |
|------|---------|
| `backend/plugins/chat/slack/plugin.py` | `SlackPlugin` — OAuth, send_message, Block Kit, webhook handling |
| `backend/plugins/chat/base_chat.py` | `BaseChatPlugin`, message dataclasses |
| `backend/services/chat_integration_service.py` | Provider-agnostic notification service |
| `backend/tasks/pr_analysis_tasks.py` | Wires PR analysis verdict into Slack |
| `backend/api/v1/routes/plugins.py` | OAuth, webhook receiver, chat config routes |

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `slack` |
| **Category** | `chat` |
| **Credential type** | `bot_token` |
| **Auth** | OAuth V2 |
| **Supports refresh** | Yes |

---

## See Also

- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises Manifest Wizard](on-prem-manifest.md)
