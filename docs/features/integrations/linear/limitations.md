---
title: Linear — Limitations
tags: [linear, limitations, known-issues, graphql, admin, oauth, api-key]
description: Known limitations of the Linear integration by connection mode and shared constraints.
---

# Linear — Limitations

## Shared Limitations (Both Modes)

### Admin Setup Required

Only a **CognitivTrust org admin** (Owner or Admin role) can connect or disconnect the Linear integration. Non-admin users will see the "Connect" button disabled.

**Workaround:** Contact your CognitivTrust org owner or admin to initiate or manage the connection.

---

### Single Linear Workspace Per Organisation

A single CognitivTrust organisation can connect only one Linear workspace. Multiple Linear workspaces are not supported for a single CognitivTrust org.

---

### No User-Mode OAuth

Individual CognitivTrust users cannot connect Linear on their own behalf. The integration always acts as a single shared identity (the CognitivTrust app in OAuth App mode, or the service account in API Key mode).

---

## OAuth App — Specific Limitations

### Linear Workspace Admin Approval Required

Connecting via OAuth App requires both a CognitivTrust org admin (to initiate the flow) and a Linear workspace admin (to approve the app install on the OAuth consent page). Non-workspace-admin Linear users who reach the consent page will see a Linear authorisation error.

**Workaround:** Coordinate with a Linear workspace admin before initiating the connection.

---

### Team Access Must Be Granted Manually

After the OAuth flow completes, a Linear workspace admin must explicitly grant the CognitivTrust app access to each team in **Linear → Settings → Applications → CognitivTrust → Team access**.

Without this step, the integration cannot create issues in or read data from any team, even if the OAuth connection appears healthy.

**Workaround:** After reconnecting or when adding new teams, a Linear workspace admin must revisit Application settings to grant access.

---

### Webhook Registration via API Is Not Supported

Because the `admin` scope is not requested (it is incompatible with app-only mode), webhooks cannot be registered programmatically via the Linear GraphQL API. They must be configured manually in the Linear OAuth app settings.

See [Step 1 of the Setup Guide](setup.md#step-1--platform-engineer-set-up-the-linear-oauth-application) for the correct webhook URL and required event categories.

---

### Existing User-Mode Connections Must Reconnect

If your organisation previously connected Linear using a personal token or user-OAuth flow (the legacy mode), that connection must be replaced. A CognitivTrust org admin must:

1. Disconnect the existing connection from **Settings → Integrations → Linear**.
2. Reconnect using the new app-only flow.

The status "Reconnect required" in the integration tile indicates a legacy connection is in place.

---

### Token Expiry

Access tokens expire approximately every 24 hours. CognitivTrust automatically refreshes tokens using Linear's rotating refresh tokens, so normal operation is uninterrupted.

If a refresh attempt fails (for example, if the OAuth app is revoked or the refresh token is invalidated), the integration will stop working. A CognitivTrust org admin must disconnect and reconnect.

---

## API Key — Specific Limitations

### Actions Appear as the Service Account User

All issues, comments, and updates created by the integration appear in Linear as authored by the service account (a real user), not as a dedicated application. This means issues look as if they were created by a person rather than a bot.

The `createAsUser` branding (issues appearing as "CognitivTrust") is not applied in API Key mode.

---

### Agent Session Events Not Available

Agent Session events — including @mention activities and delegate assignments via Linear's Agent Sessions feature — are not available in API Key mode. These events require the CognitivTrust application identity established by OAuth App mode.

**Workaround:** Switch to OAuth App mode if Agent Session integration is required.

---

### Webhooks Are Optional and Must Be Configured Manually

Without webhooks configured, the integration still works for creating and reading issues, but CognitivTrust will not receive real-time event notifications. A Linear workspace admin must set up the webhook and provide the signing secret in the CognitivTrust connection settings.

See [Step 4 of the Setup Guide](setup.md#step-4--configure-webhooks-optional-but-recommended) for instructions.

---

### API Key Tied to the Service Account

The Personal API key is a credential tied to the service account. If the account is deleted in Linear or the key is revoked, the integration will break immediately. There is no automatic recovery.

**Workaround:** Create a new service account and API key, then reconnect from CognitivTrust **Settings → Integrations → Linear**.

---

## API & Rate Limits (Both Modes)

### Linear Rate Limits

Linear does not publish explicit rate limits, but enforces throttling that becomes apparent at scale (hundreds of mutations per minute).

**Workaround:** CognitivTrust spaces out bulk operations with internal rate limiting. Avoid triggering large backfill jobs that create hundreds of issues at once.

### GraphQL Complexity Limits

Linear's GraphQL API enforces query complexity limits. Deeply nested queries may be rejected.

**Workaround:** The plugin fetches only required fields and uses separate queries for nested resources.

---

## Feature Gaps (Both Modes)

### No Subtask / Sub-issue Support

The plugin does not currently create or navigate parent-child issue relationships.

**Workaround:** Use labels or project grouping to associate related issues.

### No Attachment Upload

The integration does not support creating or uploading attachments to Linear issues.

**Workaround:** Include relevant URLs or text snippets in the issue description.

### No Custom Fields

Linear supports labels and estimates, but not arbitrary custom fields. Custom fields added via third-party plugins are not accessible through the Linear API.

### No Project Archive Access

Archived Linear projects and issues are not returned by the API by default.

**Workaround:** Unarchive a project to make it accessible again.

### No Direct Attachment to Cycles at Create Time

The plugin can list cycles and their issues, but creating an issue directly into a cycle at creation time is not implemented.

**Workaround:** Create the issue in the team first, then use the Linear UI to add it to the active cycle.

---

## Webhooks (Both Modes)

### No Workspace-Level Webhook Deduplication by Linear

Linear may deliver the same event more than once during infrastructure incidents.

**Workaround:** CognitivTrust deduplicates events by `data.id + action + createdAt` in Redis with a 5-minute TTL.

### Webhooks Fire for All Teams

The webhook covers all teams in the workspace. CognitivTrust filters events by the relevant org's team list.

---

## Pagination

### Large Workspaces May Have Slow Full Syncs

Full scans of workspaces with thousands of issues require many paginated GraphQL requests.

**Workaround:** Use filtered queries (e.g. by team, label, or date range) rather than full workspace scans.

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
