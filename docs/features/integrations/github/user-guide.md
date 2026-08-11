---
title: GitHub Integration — User Guide
tags: [github, user-guide, pull-request, pr-analysis, repositories, webhooks]
description: Day-to-day usage guide for the GitHub integration — PR analysis, repository management, and team workflows.
---

# GitHub Integration — User Guide

Once your admin has connected GitHub, this guide explains how CognitivTrust works with your GitHub repositories.

---

## How PR Analysis Works

Every time a pull request is **opened or updated** on a connected repository, CognitivTrust automatically:

1. **Fetches the PR diff** from GitHub
2. **Runs a multi-phase analysis pipeline**:
   - Phase 1: Code diff analysis — identifies security patterns, dependency changes, and risky patterns
   - Phase 2: Policy evaluation — checks against your org's governance rules (constitution)
   - Phase 3: AI verdict generation — produces one of three verdicts:
     | Verdict | Meaning | Action |
     |---------|---------|--------|
     | `approve` | No issues found | Safe to merge |
     | `review` | Potential concerns | Review before merging |
     | `escalate` | Security risk identified | Block merge until resolved |
3. **Posts the verdict** to the configured Slack notification channel
4. **Records the result** in the CognitivTrust dashboard

This happens automatically — no developer action required on the PR itself.

---

## Managing Connected Repositories

### Viewing Repositories

Go to **Settings → Integrations → GitHub → Manage** to see:

- All repositories available from connected GitHub orgs
- Which repos are currently active for PR analysis
- The last sync time

### Enabling/Disabling Repositories

Toggle individual repositories on or off in the **Repositories** section. Only enabled repositories will have PR analysis run.

!!! tip "Start narrow"
    Enable a small subset of high-risk repositories first. You can expand coverage as you tune your governance constitution.

### Adding a New GitHub Organization

A CognitivTrust org admin can connect additional GitHub orgs:

1. Go to **Settings → Integrations → GitHub**
2. Click **Add org** (or **Install GitHub App** if no orgs are connected)
3. Complete the GitHub authorization flow for the new org
4. The new org's repositories appear in your repository list automatically

---

## PR Analysis Dashboard

### Viewing Analysis Results

1. Navigate to **PRs** or **Security → Pull Requests** in the dashboard
2. Each PR shows:
   - Repository and PR title
   - Branch and author
   - Analysis verdict (approve/review/escalate) with color coding
   - Key findings summary
   - Link to the GitHub PR
3. Click any PR to see the full analysis report with detailed findings

### Understanding Verdicts

| Verdict | Color | What to Do |
|---------|-------|-----------|
| **Approve** ✅ | Green | No action needed — safe to merge per governance rules |
| **Review** ⚠️ | Amber | A team member should review the flagged concerns before merging |
| **Escalate** 🚨 | Red | Do not merge until a security team member addresses the findings |

### Filtering and Searching

Use filters to narrow the PR list:
- **Repository**: focus on a specific repo
- **Verdict**: see only escalated or review PRs
- **Date range**: scope to a sprint or time window
- **Author**: see PRs from a specific developer

---

## Slack Notifications

When a PR analysis completes, CognitivTrust posts a Block Kit card to your configured Slack channel:

```
🚨 [escalate] / ⚠️ [review] / ✅ [approve]
**PR Title** — repo/name · PR #123
Brief summary of findings
[View PR] button
```

The notification appears within seconds of the PR being opened or pushed to.

### Configuring the Notification Channel

An org admin can set or change the notification channel:

1. Go to **Settings → Integrations → Slack → Manage**
2. Select the desired channel from the dropdown
3. Click **Save**

---

## Connecting a Personal GitHub Account

Individual users can optionally link their personal GitHub account for login purposes:

1. Go to **Profile → Security → Connected Accounts**
2. Click **Connect GitHub**
3. Authorize with your personal GitHub account

This is used for login identity only — it does not grant repository access. Repository access is managed at the org level by admins.

---

## Viewing GitHub App Installations

To see which GitHub orgs are connected:

1. Go to **Settings → Integrations → GitHub**
2. The **Connected Organizations** list shows each GitHub org with its installation status
3. Click **Manage** on any org to view its repositories or remove the connection

### Removing a GitHub Org

1. In **Connected Organizations**, click **Remove** next to the org
2. This disconnects the CognitivTrust GitHub App from that org
3. Existing PR analysis results are preserved — only future analysis is stopped

To fully uninstall from GitHub as well:
1. Go to **GitHub → Settings → Applications → Installed GitHub Apps**
2. Find CognitivTrust and click **Configure** → **Uninstall**

---

## Permissions Required

| Action | Required Role |
|--------|--------------|
| Connect / disconnect GitHub | CognitivTrust Org Admin |
| Add/remove repositories | Org Admin |
| View PR analysis results | Any member |
| View repository list | Any member |
| Connect a GitHub org | Org Admin + GitHub Org Admin |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
- [On-Premises PAT Setup](on-prem-pat.md)
- [Slack Integration](../slack/overview.md)
