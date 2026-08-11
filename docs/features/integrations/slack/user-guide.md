---
title: Slack Integration — User Guide
tags: [slack, user-guide, notifications, alerts, channels, pr-analysis]
description: Day-to-day guide for using Slack notifications from CognitivTrust — understanding alerts, managing channels, and team workflows.
---

# Slack Integration — User Guide

Once your admin has connected Slack, CognitivTrust automatically sends security alerts and PR analysis verdicts to your team's Slack channel. This guide explains what you'll receive and how to manage your notification settings.

---

## What You'll Receive in Slack

### PR Analysis Verdicts

Every time a pull request is opened or updated on a connected repository, CognitivTrust runs an analysis and posts the result to Slack:

**Approve ✅** — No security concerns found, safe to merge:
```
✅ Approved: Add OAuth middleware to API
cognitivtrust/platform · PR #234
No policy violations detected.
✅ Safe to merge.
[View PR]
```

**Review ⚠️** — Potential concerns that should be reviewed:
```
⚠️ Review Requested: Update user permissions handling
cognitivtrust/platform · PR #235
Potential privilege escalation pattern detected in permissions.py
⚠️ Review before merging.
[View PR]
```

**Escalate 🚨** — Security risk found, merge should be blocked:
```
🚨 Security Escalation: Add new payment endpoint
cognitivtrust/platform · PR #236
Hardcoded API key detected in payment_client.py (line 47)
SQL injection vector in query builder (lines 82-91)
🚨 Block merge until resolved.
[View PR]
```

---

## Setting Up Your Notification Channel

An org admin can configure which Slack channel receives notifications:

1. Go to **Settings → Integrations → Slack → Manage**
2. In the **Notification Channel** dropdown, select your desired channel
3. Click **Save**

### Adding the Bot to a Private Channel

CognitivTrust can only post to channels it is a member of. For private channels:

1. Open the private channel in Slack
2. Type `/invite @CognitivTrust` and press Enter
3. The CognitivTrust bot joins the channel
4. The channel now appears in the notification channel dropdown

### Sending a Test Notification

To verify the bot can post to the configured channel:

1. Go to **Settings → Integrations → Slack → Manage**
2. Click **Send Test Notification**
3. A test message appears in the configured channel within a few seconds

---

## Managing the Integration

### Checking Connection Status

Go to **Settings → Integrations** — the Slack tile shows:
- **Connected** (green dot): bot is active and can post messages
- **Disconnected**: the bot token is missing or revoked

### Reconnecting

If the Slack connection breaks (bot token revoked, workspace changed):

1. Go to **Settings → Integrations → Slack**
2. Click **Disconnect** (if shown)
3. Click **Add to Slack** to re-authorize

### Disconnecting

1. Go to **Settings → Integrations → Slack → Manage**
2. Click **Disconnect** → confirm

The bot is removed from the workspace and notifications stop. PR analysis continues but results are only visible in the dashboard.

---

## Channel Best Practices

**Recommended channel setup:**

| Channel | Purpose |
|---------|---------|
| `#security-alerts` | Escalations and high-priority findings |
| `#dev-pr-reviews` | All PR verdicts (approve + review + escalate) |
| `#security-ops` | High-signal channel for the security team only |

You can only configure one notification channel at a time. For multiple channels, consider using Slack's native channel forwarding or routing based on keywords.

---

## Understanding the Notification Format

Each Slack notification contains:

1. **Verdict indicator** — emoji and label (✅ Approved / ⚠️ Review Requested / 🚨 Security Escalation)
2. **PR title and link** — the pull request title with a direct link
3. **Repository reference** — `org/repo · PR #N`
4. **Findings summary** — a brief description of what was found (or "No issues" for approvals)
5. **Call to action** — guidance on what to do next
6. **View PR button** — one-click link to the pull request

---

## Permissions Required

| Action | Required Role |
|--------|--------------|
| Connect / disconnect Slack | Org Admin |
| Set notification channel | Org Admin |
| Send test notification | Org Admin |
| View connection status | Any member |
| Receive Slack notifications | Anyone in the configured channel |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises Manifest Wizard](on-prem-manifest.md)
