---
title: Azure DevOps Integration — User Guide
tags: [azure-devops, user-guide, pull-request, pr-analysis, repositories, service-hooks]
description: Day-to-day usage guide for the Azure DevOps integration — PR analysis, repository management, and team workflows.
---

# Azure DevOps Integration — User Guide

Once your admin has connected Azure DevOps, this guide explains how CognitivTrust works with your Azure Repos and Pipelines.

---

## How PR Analysis Works

Every time a pull request is **created or updated** on a connected Azure Repos repository, CognitivTrust automatically:

1. **Receives the event** via an Azure DevOps service hook
2. **Fetches the PR diff** from Azure Repos
3. **Runs a multi-phase analysis pipeline**:
   - Phase 1: Code diff analysis — security patterns, risky dependencies
   - Phase 2: Policy evaluation against governance rules
   - Phase 3: AI verdict generation
4. **Posts the verdict** to the configured Slack notification channel
5. **Records the result** in the CognitivTrust dashboard

| Verdict | Meaning | Action |
|---------|---------|--------|
| **Approve** ✅ | No issues found | Safe to merge |
| **Review** ⚠️ | Potential concerns identified | Review before merging |
| **Escalate** 🚨 | Security risk found | Block merge until addressed |

---

## Managing Connected Projects and Repositories

### Viewing Connected Resources

Go to **Settings → Integrations → Azure DevOps → Manage** to see:

- All Azure DevOps projects accessible to the connected account
- Repositories within each project
- Which repos are active for PR analysis
- Service hook registration status per project

### Enabling or Disabling Repositories

Toggle individual repositories in the **Repositories** section. Only enabled repositories will have PR analysis run on their PRs.

### Adding More Projects

If your Azure DevOps organization has multiple projects:

1. After connecting, all accessible projects appear in the repository list automatically
2. If a project doesn't appear, verify that the connected user has access to that project in Azure DevOps
3. An org admin can click **Sync** to refresh the project/repository list

---

## Viewing PR Analysis Results

### In the Dashboard

1. Navigate to **PRs** or **Security → Pull Requests**
2. Azure DevOps PRs show alongside any GitHub PRs in the same list
3. Each PR shows:
   - Repository and PR title
   - Branch and author
   - Verdict with color coding (green/amber/red)
   - Key findings summary
   - Direct link to the Azure DevOps PR

### Understanding Slack Notifications

When a PR analysis completes, CognitivTrust posts a notification card to your Slack channel:

```
✅ [approve] / ⚠️ [review] / 🚨 [escalate]
**PR Title** — project/repo · PR #123
Summary of findings
[View PR] button
```

---

## Service Hook Status

Azure DevOps service hooks are registered automatically during setup. To check their status:

1. Go to **Settings → Integrations → Azure DevOps → Manage**
2. The **Service Hooks** section shows the status for each project
3. Green = events are being delivered; Red = hook needs attention

### Re-registering Service Hooks

If service hooks stop working (for example, after re-connecting the integration):

1. Go to **Settings → Integrations → Azure DevOps → Manage**
2. Click **Re-register service hooks** for the affected project
3. Alternatively, have an admin with Project Collection Administrator permissions reconnect the integration

---

## Disconnecting

1. Go to **Settings → Integrations → Azure DevOps**
2. Click **Manage** → **Disconnect**
3. Confirm the disconnection

!!! warning
    Disconnecting removes the stored OAuth token and service hook registrations. Existing analysis results are preserved, but future PR events will not be processed until reconnected.

### Reconnecting

Click **Connect with Microsoft** on the Azure DevOps tile. Re-authorize with the same Microsoft account (or a different one with the required permissions).

---

## Permissions Required

| Action | Required Role |
|--------|--------------|
| Connect / disconnect Azure DevOps | CognitivTrust Org Admin |
| Enable/disable repositories | Org Admin |
| View PR analysis results | Any member |
| View repository list | Any member |
| Authorize OAuth (in Azure DevOps) | User with Azure DevOps project access + service-hook permissions |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
