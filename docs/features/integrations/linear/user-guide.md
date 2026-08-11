---
title: Linear — User Guide
tags: [linear, user-guide, ticket-orchestration, oauth, api-key]
description: How the Linear integration works and how to use it day-to-day in CognitivTrust.
---

# Linear — User Guide

## Who Should Read This?

**All CognitivTrust users** who want to understand what the Linear integration does and how to get the most from it in their day-to-day work.

> **Note:** The Linear integration is configured by admins. Regular users cannot connect or disconnect it. If you need the integration set up or changed, contact a CognitivTrust org admin. See the [Setup Guide](setup.md) for the full admin setup process.

---

## How the Integration Works

CognitivTrust connects to Linear using one of two modes, chosen by your org admin at setup time. The mode affects how actions appear in Linear, but your day-to-day experience in CognitivTrust is the same either way.

### OAuth App Mode (Cloud)

All issues, comments, and updates created by the integration appear in Linear as authored by the **CognitivTrust application**. You will see "CognitivTrust" as the author in Linear's activity history. This is expected — the integration acts as a shared application identity, not as any individual user's account.

### API Key Mode (On-Prem)

All issues, comments, and updates appear in Linear as authored by a **dedicated service account** (for example, `cognitivtrust-bot@yourcompany.com`). The service account acts like a bot user. You can identify it by the account name chosen by your admin.

---

## What the Integration Does

### Issue Creation and Management

AI agents automatically create Linear issues for detected security findings. Each issue includes:

- A title derived from the finding name
- A description with full context and remediation steps
- A `security` label (created if it does not already exist)
- Priority mapped from finding severity (Critical → Urgent, High → High, Medium → Medium, Low → Low)

You can also trigger issue creation manually from any finding card:

1. Open a finding.
2. Click **Create Ticket → Linear**.
3. Choose the target team and click **Create**.

### Issue Updates and Comments

The integration can update issue fields (title, description, state, priority) and add comments to existing Linear issues. These updates appear as actions by the CognitivTrust application (OAuth App mode) or the service account (API Key mode).

### @Mentions and Agent Sessions (OAuth App Mode Only)

If your workspace is using OAuth App mode, you can @mention the CognitivTrust app in a Linear issue comment to bring it into a conversation. If your Linear workspace has Agent Sessions enabled, you can assign CognitivTrust as a delegate on an issue, and it will receive and process those events in real time.

> **Note:** @mention and Agent Session functionality is only available in OAuth App mode. In API Key mode, the service account is a regular user account and does not receive Agent Session events.

### Status Sync

When a Linear issue moves to a completed state (for example, "Done"), CognitivTrust receives the webhook event and marks the linked finding as remediated.

### Cycle Metrics

Active cycle data is available in the **Engineering Metrics** dashboard under *Cycle Security Coverage*.

---

## Day-to-Day Usage

### Viewing Linked Issues

From any finding card in CognitivTrust, you can see the linked Linear issue (if one exists), its current status, and when it was last updated.

### Viewing Webhook Activity

All Linear events received by CognitivTrust are logged in **Settings → Integrations → Linear → Manage → Webhook Log**.

### Setting a Default Team

Org admins can configure a default Linear team for new issues:

1. Go to **Settings → Integrations → Linear → Manage**.
2. Set **Default Team** from the dropdown.
3. Save.

---

## Permissions

| Action | Who Can Do It |
|--------|--------------|
| Connect Linear | CognitivTrust org admin only |
| Disconnect Linear | CognitivTrust org admin only |
| View connection status | Any member |
| Read issues via CognitivTrust | Any member |
| Create / update issues | Org Admin or Analyst |
| Trigger manual sync | Org Admin |

---

## Frequently Asked Questions

**Can I connect my own Linear account?**
No. The integration uses a shared identity — either the CognitivTrust application (OAuth App mode) or a dedicated service account (API Key mode). Individual users cannot connect their own Linear accounts. If you need the integration set up, ask a CognitivTrust org admin.

**Why do issues in Linear show as authored by "CognitivTrust" or a bot account?**
This is expected behaviour. In OAuth App mode, all actions appear as the CognitivTrust app. In API Key mode, all actions appear as the service account your admin configured. Either way, the attribution makes it clear that an automated integration created or updated the issue.

**Can I disconnect the integration myself?**
No. Only a CognitivTrust org admin can connect or disconnect the Linear integration.

**The integration was working before, but now it shows "Reconnect required". What happened?**
Your organisation may have been using an older connection method. A CognitivTrust org admin needs to disconnect and reconnect. See the [Troubleshooting guide](troubleshooting.md) for details.

**I @mentioned the CognitivTrust app in a Linear issue but nothing happened.**
@mention and Agent Session events require OAuth App mode. If your org is using API Key mode, these events are not available. Ask your CognitivTrust org admin which mode is configured.

**Why are some events not triggering in real time?**
Real-time events require webhooks to be configured. In API Key mode, webhooks are optional and may not be set up. Ask your org admin to check the webhook configuration in **Settings → Integrations → Linear → Manage**.

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
