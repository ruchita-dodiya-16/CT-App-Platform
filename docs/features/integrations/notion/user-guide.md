---
title: Notion — User Guide
tags: [notion, user-guide, connect, oauth, knowledge-base]
description: How to connect Notion and use the knowledge base integration day-to-day in CognitivTrust.
---

# Notion — User Guide

## Who Should Read This?

**Org Admins** connecting Notion, and **team members** who use AI features that read or write Notion pages and databases.

---

## Connecting Notion

### Step 1 — Go to Integrations

Navigate to **Settings → Integrations**. Locate **Notion** in the Knowledge Base section.

### Step 2 — Start OAuth Flow

Click **Connect** on the Notion tile. You are redirected to Notion's authorisation page.

### Step 3 — Choose What to Share

Notion's access model is page-based. The consent screen asks you to:

1. **Select the pages and databases** you want CognitivTrust to access.
2. Click **Allow access**.

!!! important "Notion only sees what you share"
    Unlike Jira or Linear which grant workspace-wide access, Notion requires you to explicitly share individual pages or databases. CognitivTrust cannot see anything you have not shared.

### Step 4 — Complete Connection

You are redirected back to CognitivTrust. The Notion tile moves to the Connected section with a green dot.

---

## Expanding Access to More Pages

Notion access is additive. To share more pages with CognitivTrust:

1. Open the page in Notion.
2. Click **Share** in the top right.
3. Click **Invite** and search for your CognitivTrust integration name (e.g. `CognitivTrust`).
4. Select **Full access** and click **Invite**.

The page is immediately accessible to AI agents without reconnecting.

---

## Verifying the Connection

After connecting, click **Test** next to Notion in the Connected section. A healthy connection means CognitivTrust can search and list shared pages.

---

## Day-to-Day Usage

### AI Agent Page Creation

When an AI agent generates documentation (runbooks, reports, policy pages):

1. The agent calls `create_page` under a shared parent page or database.
2. The page appears in Notion instantly.
3. A Notion link is shown in the CognitivTrust activity feed.

### Searching Notion Content

From the **AI Assistant**:

> "Find our incident response runbook for ransomware."

The agent searches all pages CognitivTrust has access to and surfaces relevant content.

### Database Queries

CognitivTrust can query Notion databases with filters:

> "List all compliance items where status is 'Not Started'."

The agent issues a filtered database query and formats the result in the chat response.

### Viewing Sync Activity

All Notion webhook events are logged in **Settings → Integrations → Notion → Manage → Webhook Log**.

---

## Managing the Integration

### Adding or Removing Page Access

Add pages: share them with the CognitivTrust integration in Notion (see above).

Remove pages: in Notion, open the page → **Share** → remove the CognitivTrust integration from the access list.

### Disconnecting

1. In the Connected section, click **Manage** next to Notion.
2. Click **Disconnect** → confirm.

!!! warning
    Disconnecting removes the stored token. Any AI agent actions that need Notion will fail until reconnected. Notion pages themselves are not modified or deleted.

### Reconnecting

Click **Connect** on the Notion tile. You will be shown Notion's OAuth screen again — re-share any pages you want CognitivTrust to access.

---

## Permissions Required

| Action | Required Role |
|---|---|
| Connect Notion | Org Admin |
| Disconnect | Org Admin |
| View connection status | Any member |
| Read Notion pages via AI | Any member |
| Create / update pages via AI | Org Admin or Analyst |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
- [Troubleshooting](troubleshooting.md)
