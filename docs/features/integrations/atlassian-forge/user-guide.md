# Atlassian (Jira + Confluence) — User Guide

Once the Atlassian integration is connected by your admin, this guide explains how to use it in your daily workflows.

---

## What the Integration Does

The Atlassian integration connects CognitivTrust to both **Jira** and **Confluence** simultaneously through a single connection. Depending on the connection mode your admin chose:

- **Cloud Forge (Bot)**: Actions in Jira/Confluence appear under the "CognitivTrust" bot user — not under your personal account
- **Cloud OAuth**: Actions appear under the service account your admin configured
- **Data Center**: Actions appear under the configured service account PAT user

---

## Jira Capabilities

### Creating Tickets

CognitivTrust can automatically create Jira issues when:
- A security finding is detected
- A code review requires action
- An incident needs tracking

Issues are created with:
- **Project**: specified project key (e.g. `SEC`, `OPS`)
- **Issue type**: Task, Bug, Story, or custom types
- **Summary and description**: populated from the triggering event
- **Labels**: automatically tagged (e.g. `cognitivtrust`, `auto-created`)
- **Author**: the Atlassian bot user (Forge mode) or service account

### Viewing and Updating Tickets

- Fetch tickets for a project using JQL queries
- Update ticket status, summary, or fields
- Add comments to existing tickets

### Project Access

In Forge and OAuth modes, the bot user must be granted access to the Jira projects you want CognitivTrust to work with. Your Jira admin needs to add the bot user to each project.

---

## Confluence Capabilities

### Knowledge Base Search

CognitivTrust can search your Confluence spaces for:
- Architecture documentation
- Runbooks and SOPs
- Security policies and procedures

Results are surfaced directly in the AI assistant's context.

### Creating Pages

CognitivTrust can create Confluence pages for:
- Incident reports
- Meeting notes with action items
- Security assessments
- Architecture decision records (ADRs)

Pages are created under:
- **Space**: specified by key (e.g. `SEC`, `DOCS`, `ENG`)
- **Parent page**: optionally nested under an existing page
- **Author**: the bot user or service account

### Page Management

- Read existing pages and fetch their content
- Update page content while incrementing the version
- Search within specific spaces

---

## Connection Status

Check the current connection status any time:
1. Go to **Settings** → **Integrations** → **Atlassian**
2. The status badge shows **Connected**, **Disconnected**, or **Error**

### Forge Mode: Token Freshness

In Forge mode, the bot token is refreshed automatically every hour via a scheduled heartbeat. If the token cache is empty (e.g. after a restart), it will be populated on the next inbound Forge event. You can trigger a heartbeat by visiting the Atlassian site while the app is installed.

---

## Disconnecting

To disconnect the Atlassian integration:
1. Go to **Settings** → **Integrations** → **Atlassian**
2. Click **Disconnect**
3. This disconnects the shared plugin and both internal Jira and Confluence plugins simultaneously

**Note**: Disconnecting does not uninstall the Forge app from your Atlassian site. Uninstall the app separately from your Atlassian admin console if desired.

---

## Frequently Asked Questions

**Q: Will CognitivTrust show up in Jira under my name?**
A: No. In Forge and OAuth service account modes, all actions appear under the bot user or service account, not your personal account.

**Q: Can I connect multiple Atlassian sites?**
A: Each CognitivTrust organization supports one Atlassian connection. Contact support for multi-site requirements.

**Q: What happens if my Forge app is uninstalled from Atlassian?**
A: Atlassian does not guarantee a post-uninstall lifecycle webhook to remote backends. CognitivTrust may not auto-disconnect immediately. After uninstall, disconnect manually in **Settings → Integrations → Atlassian**, or rely on failed API calls and health checks to surface the broken connection.

**Q: Does switching from Forge to OAuth require reconnecting?**
A: Yes — disconnect the current connection and reconnect with the new mode.
