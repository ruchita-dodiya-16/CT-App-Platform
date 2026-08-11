---
title: Integrations — User Guide
tags: [integrations, github, azure-devops, slack, jira, cursor, claude-code, setup, webhook]
---

# Integrations — User Guide

## Connecting Plugins

1. Navigate to **Settings → Integrations** or the **Integrations** page
2. Browse plugins by category
3. Click a plugin to open its setup page
4. Follow the plugin-specific setup flow

---

## Version Control — GitHub

GitHub integration uses a **GitHub App** — not an OAuth token — for secure, org-level access with
fine-grained permissions and automatic webhook delivery.

> **Note**: Logging in to CognitivTrust with "Login with GitHub" is a separate flow and does NOT
> connect your GitHub org. Integration is a distinct step.

### Setup

1. Navigate to **Settings → Integrations → GitHub**
2. Click **Connect GitHub** (or **Add another GitHub org** if you've connected before)
3. You are redirected to GitHub — choose the **organization** and which **repositories** to grant access
4. After approving, GitHub sends an installation event to CognitivTrust automatically
5. The platform links the installation to your org and syncs your repositories

No webhook registration is needed — the GitHub App handles this automatically.

### Adding Another GitHub Org

Your platform organization can connect multiple GitHub organizations:

1. Click **Add org** on the GitHub integration settings page
2. Select the new GitHub org on GitHub and grant access
3. The new org's repos appear in your repository list alongside existing ones

### Webhooks

Webhook delivery is managed by the GitHub App and requires no manual setup. Events delivered:

| Event | Triggers |
|-------|---------|
| `pull_request` | PR analysis |
| `push` | Commit tracking |
| `installation` | Org connect/disconnect lifecycle |
| `installation_repositories` | Repo sync when admin adds/removes repos |

### What You Get

- Repository listing and branch browsing across all connected GitHub orgs
- Real-time PR and push events via the GitHub App webhook
- PR analysis and governance evaluation on code changes
- Code review comments posted back to GitHub PRs

### Integration Checklist

After connecting, the checklist verifies:
- Connection active
- GitHub App installation valid
- Token generation working (installation access token)
- Repository access confirmed

---

## Version Control — Azure DevOps

Azure DevOps integration provides repository access, PR monitoring, and service hook events.

### Setup

1. Navigate to **Integrations → Azure DevOps**
2. Click **Connect to Azure DevOps**
3. Authorize CognitivTrust to access your Azure DevOps organization via OAuth
4. Select the organization and projects to connect

### Service Hooks

Azure DevOps uses service hooks instead of webhooks:

1. The platform auto-registers service hooks during connection
2. Events: `git.push`, `git.pullrequest.*`, `build.complete`
3. Or configure manually in Azure DevOps: **Project Settings → Service hooks**
   - **URL**: `https://<your-api-domain>/v1/plugins/azure_devops/webhooks?org_id={your_org_id}`

### What You Get

- Organization, project, and repository browsing
- Real-time PR and push events via service hooks
- Build completion notifications
- Governance analysis on PR changes

---

## Chat — Slack

Slack integration sends governance alerts, security notifications, and team messages to your Slack workspace.

### Setup

1. Navigate to **Integrations → Slack**
2. Click **Add to Slack**
3. A Slack authorization window opens — select your workspace and click **Allow**
4. You are returned to CognitivTrust with the integration connected

### Configure Notification Channel

After connecting:

1. On the Slack setup page, find **Chat Configuration**
2. Select a primary **notification channel** from the dropdown
3. Click **Save**
4. Click **Send Test Notification** to verify messages arrive

### Scopes Requested

| Scope | What It Does |
|-------|-------------|
| `chat:write` | Send messages as the CognitivTrust bot |
| `chat:write.public` | Post to public channels without joining |
| `channels:read` | List public channels |
| `groups:read` | List private channels the bot is in |
| `im:read` | View direct message metadata |
| `users:read` | View workspace members |
| `team:read` | View workspace information |

### Limits

Only **one chat integration** can be connected per organization. Disconnect Slack before connecting another chat provider.

---

## Atlassian (Jira + Confluence)

The **Atlassian** integration connects Jira and Confluence in a single connection. Your admin chooses Cloud Forge (bot user), Cloud OAuth (service account), or Data Center (PAT).

### Setup (org admin)

1. Navigate to **Settings → Integrations → Atlassian (Jira + Confluence)**
2. Select a connection mode and follow the in-app steps
3. For **Cloud Forge**: install the Forge app on your site, then **Link** the pending installation in CognitivTrust

See the [Atlassian User Guide](atlassian-forge/user-guide.md) and [Setup Guide](atlassian-forge/setup.md) (admin).

### What You Get

- Jira: automatic ticket creation, updates, and webhook-driven issue events
- Confluence: page search, creation, and documentation workflows
- Actions appear under the Forge bot or service account — not your personal Atlassian user (Forge/OAuth modes)

### Limits

One Atlassian platform connection per organization. Linear is a separate ticket integration if you use both products.

---

## IDE — Cursor & Claude Code

IDE integrations are configured automatically during [IDE Setup](../ide-integration/user-guide.md). You do not need to connect them manually through the integrations page — the extension handles plugin registration on login.

Multiple IDE integrations can be active simultaneously (e.g., both Cursor and Claude Code).

---

## Testing Connections

For any connected plugin:

1. Go to the plugin's setup page
2. Click **Test Connection** to verify the credential and provider reachability
3. Review the **Integration Checklist** for detailed diagnostics
4. For chat integrations, use **Send Test Notification** to verify message delivery

---

## Disconnecting

1. Go to the plugin's setup page
2. Click **Disconnect**
3. Confirm the disconnection
4. The plugin stops receiving events immediately
5. You can reconnect at any time

For GitHub, you can disconnect a **specific GitHub org** without affecting other connected orgs, or
disconnect **all GitHub orgs** at once.

---

## See Also

- [Integrations Overview](overview.md)
- [GitHub developer setup](github.md)
- [Slack developer setup](slack.md)
- [Plugin System](../plugin-system/overview.md)
- [Governance — notifications and alerts](../governance/user-guide.md#notifications-and-alerts)
