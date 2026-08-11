import React, { useState, useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  BookOpen,
  ChevronRight,
  Search,
  Rocket,
  Monitor,
  Shield,
  Link2,
  Building2,
  Code2,
  Gauge,
  Lock,
  Users,
  Terminal,
  SquareKanban,
  MessageSquare,
  Cloud,
  HelpCircle,
} from "lucide-react";

/* ─── Categories ──────────────────────────────────────── */

const CATEGORIES = [
  { id: "getting-started", label: "Getting Started", icon: Rocket },
  { id: "features", label: "Platform Features", icon: Code2 },
  { id: "integrations", label: "Integrations", icon: Link2 },
  { id: "admin", label: "Administration", icon: Building2 },
  { id: "reference", label: "Reference", icon: BookOpen },
];

/* ─── Docs content ────────────────────────────────────── */

const DOCS = [
  /* ── Getting Started ── */
  {
    id: "welcome",
    title: "Getting Started",
    category: "getting-started",
    icon: Rocket,
    summary: "First steps — sign up, create an org, connect tools, and start governing AI actions.",
    content: `# Getting Started

Welcome to **CognitivTrust** — invisible AI security for your development workflow.

## 1. Sign Up

1. Go to your CognitivTrust web app
2. Click **Sign in with GitHub**, **Sign in with Google**, or **Sign in with Azure DevOps**
3. Complete your profile

## 2. Join or Create an Organization

After signing in you'll land on the onboarding page:

- **Join an organization** — paste the invitation token your admin sent you
- **Create an organization** — contact your platform administrator

## 3. Connect Integrations

Navigate to **Integrations** in the sidebar:

1. Browse available plugins by category (Version Control, Chat, IDE, Tickets)
2. Click a card to open the setup page
3. Follow the provider-specific flow (OAuth redirect or paste an API key)
4. Click **Test** to verify the connection

## 4. Set Up Your IDE

Go to **IDE Setup Guide** in the sidebar:

1. Install the CognitivTrust extension from the VS Code / Cursor marketplace
2. Run \`CognitivTrust: Login\` from the command palette
3. Copy the MCP configuration block into your IDE settings

The extension auto-configures security hooks that run before and after AI agent actions.

## 5. Configure Governance

Navigate to **Governance** in the sidebar:

1. Click **New Policy** to create your first governance rule
2. Choose a mode: **Monitor** (log only) or **Enforce** (block violations)
3. Review traces under **Governance → Traces** to see what your AI agents are doing

## What Happens Next?

Once connected, CognitivTrust works invisibly:

- AI intelligence analyzes prompts before code generation
- Admin blocklist immediately blocks hard-forbidden patterns
- Audit trails record every AI action
- Alerts go to connected plugins (Slack, Jira)
- Hooks and MCP are configured automatically

No changes to your workflow needed. Continue using your AI tools as usual.
`,
  },

  /* ── Features ── */
  {
    id: "dashboard-guide",
    title: "Dashboard",
    category: "features",
    icon: Code2,
    summary: "Overview of the main dashboard metrics and how to use them.",
    content: `# Dashboard

The Dashboard is your real-time overview of your organization's security posture.

## Metric Cards

| Card | What it shows | Click to |
|------|---------------|----------|
| **Connected Integrations** | Number of plugins with status "connected" | Go to Integrations page |
| **Active Policies** | Total governance policies configured | Go to Governance page |
| **Active Sessions** | Currently connected IDE sessions | Go to Extensions page |
| **Traces Today** | Governance traces recorded today | Go to Traces page |

## Recent Traces Table

The bottom section shows the 8 most recent governance traces with:
- **Time** — when the action was evaluated
- **Agent** — which AI tool triggered it (e.g. Cursor, Claude Code)
- **Event** — the action type (shell execution, file edit, prompt submit)
- **Verdict** — \`allow\`, \`block\`, or \`warn\`

## Auto-Refresh

The dashboard refreshes all data automatically every 30 seconds. No manual reload needed.
`,
  },
  {
    id: "governance-guide",
    title: "Governance & Policies",
    category: "features",
    icon: Shield,
    summary: "Create policies, understand verdicts, and review governance traces.",
    content: `# Governance & Policies

CognitivTrust evaluates AI agent actions through two layers:

## 1. AI Intelligence (Primary)

An LLM-powered agent analyzes context, intent, and organizational rules:

- **Prompt submission** — analyzes user intent and returns context-aware guidance before code generation
- **Code generation** — evaluates generated code and diffs against your rules

## 2. Admin Blocklist (Emergency Override)

Regex-based patterns that immediately block matching actions across all event types.

## Policy Modes

| Mode | Behavior |
|------|----------|
| **Enforce** | Blocks actions that violate rules |
| **Monitor** | Logs violations but allows the action to proceed |
| **Disabled** | Policy is inactive |

## Creating a Policy

1. Navigate to **Governance** in the sidebar
2. Click **New Policy**
3. Set the name, mode (enforce/monitor), and priority
4. Save — the policy takes effect immediately

## Editing & Deleting

- Click the edit icon on any policy card to modify it
- Click the trash icon to delete (with confirmation)

## Viewing Traces

Click **View Traces** on the Governance page, or navigate to **Governance → Traces**:

- Filter by **verdict** (allow, block, monitor), **agent name**, or **event type**
- Paginate through results with Previous / Next buttons
- Each trace shows timestamp, agent, event type, verdict, reason, and latency

## Verdicts Explained

| Verdict | Meaning |
|---------|---------|
| **Allow** | No issues detected — action proceeded |
| **Warn** | Potential issues logged — action proceeded |
| **Block** | Policy or blocklist match — action prevented |

**Tip**: Start in Monitor mode. Review traces for a few days, then switch to Enforce.
`,
  },
  {
    id: "ide-setup-guide",
    title: "IDE Setup",
    category: "features",
    icon: Monitor,
    summary: "Step-by-step guide for Cursor, VS Code, GitHub Copilot, and Claude Code.",
    content: `# IDE Setup

CognitivTrust supports **Cursor**, **VS Code**, **GitHub Copilot** (inside VS Code), and **Claude Code**.

## Cursor / VS Code

1. Open Extensions (\`Cmd+Shift+X\`)
2. Search for **CognitivTrust** → click Install
3. Open command palette (\`Cmd+Shift+P\`) → run **CognitivTrust: Login**
4. Sign in via browser — the extension auto-configures hooks and MCP

### What gets configured

- **\`mcp.json\`** — connects the AI to your security rules via MCP protocol
- **\`hooks.json\`** — adds hooks for shell execution, file edits, MCP calls, and prompts

## GitHub Copilot

Copilot runs inside VS Code — install the CognitivTrust extension in VS Code (above) and it automatically covers Copilot's agent-mode actions.

## Claude Code

\`\`\`bash
node extension/bin/setup-claude.js
\`\`\`

The script opens your browser for login and writes MCP + hook configuration automatically.

## MCP Configuration

Copy from the **IDE Setup Guide** page in the app, or use this template:

\`\`\`json
{
  "mcpServers": {
    "cognitivtrust": {
      "url": "https://mcp.cognitivtrust.com/v1/sse",
      "headers": {
        "Authorization": "Bearer <your-api-token>"
      }
    }
  }
}
\`\`\`

## Active Sessions

After connecting, your IDE sessions appear on the **IDE Setup Guide** and **Extensions** pages, showing:
- IDE type, user, version, last heartbeat, and status

## Troubleshooting

- **Login window doesn't open** — check default browser settings, try again
- **Warning in status bar** — re-run CognitivTrust: Login to re-authenticate
- **Hooks not firing** — check that hooks.json exists; run CognitivTrust: Configure IDE to regenerate
`,
  },
  {
    id: "extensions-guide",
    title: "Extensions",
    category: "features",
    icon: Terminal,
    summary: "View connected IDE plugins, active sessions, and hook configurations.",
    content: `# Extensions

The Extensions page shows all IDE-related activity for your organization.

## Connected IDE Plugins

Cards showing each IDE plugin (Cursor, Claude Code, etc.) with their connection status and capabilities.

## Active IDE Sessions

A table listing all currently connected IDE sessions:

| Column | Description |
|--------|-------------|
| IDE | Which editor (Cursor, Claude Code) |
| User | Developer's name or email |
| Version | Extension version installed |
| Last Seen | When the last heartbeat was received |
| Status | Green dot = active, gray = offline |

## Hook Configurations

The bottom section shows the current IDE hook configuration as JSON — useful for debugging or auditing what hooks are active.
`,
  },
  {
    id: "settings-guide",
    title: "Settings",
    category: "features",
    icon: Building2,
    summary: "Manage your organization, members, roles, SSO, and rate limits.",
    content: `# Settings

The Settings page is organized into five tabs:

## Organization Tab

View and edit your organization's display name, slug, and subscription tier.

## Members Tab

- View all organization members in a sortable table
- **Invite** — click "Invite" to send an invitation email with a role
- **Remove** — click the trash icon to remove a member (with confirmation)

## Roles Tab

- View built-in and custom roles
- **Create** — click "New Role" to define a custom role name
- **Delete** — remove custom roles (system roles cannot be deleted)

## SSO Tab

- View current SSO status (enabled/disabled)
- **Configure** — set up SAML or OIDC with entity ID, SSO URL, and certificate
- **Disable** — turn off SSO (members revert to email/password login)

## Rate Limits Tab (Admin)

- View all rate limit rules with pattern, type, and limits
- **Create** — define new rules with URL pattern, match type, and window
- **Delete** — remove custom rules
`,
  },

  /* ── Integrations ── */
  {
    id: "integrations-overview",
    title: "Integrations Overview",
    category: "integrations",
    icon: Link2,
    summary: "How the plugin system works and how to connect your tools.",
    content: `# Integrations Overview

CognitivTrust uses a **plugin system** to organize integrations by category.

## Plugin Categories

| Category | Purpose | Available Plugins |
|----------|---------|-------------------|
| **Version Control** | Repository access, PR events | GitHub, Azure DevOps |
| **Chat** | Governance alerts and notifications | Slack |
| **IDE** | Editor extensions and AI hooks | Cursor, Claude Code |
| **Ticketing** | Security ticket creation | Jira |
| **Deployment** | Pipeline events | *(coming soon)* |

## Connecting a Plugin

1. Navigate to **Integrations** in the sidebar
2. Browse plugins grouped by category, or use the search bar
3. Click a plugin card to open its setup page
4. Follow the connection flow:
   - **OAuth plugins** (GitHub, Azure DevOps, Slack) — click "Connect" or "Install App" to redirect to the provider
   - **API key plugins** (Jira) — paste your API key or authorize via OAuth
5. Click **Test** to verify the connection
6. Click **Disconnect** to remove the connection (you can reconnect later)

## Integration Setup Page

Each plugin's setup page shows:
- Plugin name, category, capabilities, and connection status
- Connect/Disconnect/Test buttons
- For VCS plugins: a table of accessible repositories
`,
  },
  {
    id: "github-integration",
    title: "GitHub",
    category: "integrations",
    icon: Code2,
    summary: "Connect GitHub for repository access, PR events, and code review hooks.",
    content: `# GitHub Integration

## Connect

1. Go to **Integrations → GitHub → Setup**
2. Click **Connect with GitHub** — you'll be redirected to authorize the CognitivTrust app
3. Select the repositories you want to connect
4. After authorization, GitHub events flow into CognitivTrust

## Webhooks

To receive push and PR events, add a webhook in your GitHub repository:

- **Payload URL**: \`https://api.cognitivtrust.com/v1/plugins/github/webhooks?org_id={org_id}\`
- **Content type**: \`application/json\`
- **Events**: Pull requests, Pushes, Code reviews

## Capabilities

- **OAuth** — secure authorization via GitHub OAuth app
- **Repos** — list repositories and branches
- **Webhooks** — receive push and PR events
- **Notifications** — annotate PRs with governance verdicts

## Testing

Click **Test** on the setup page. A test webhook event is sent and you should see it in your audit trail.
`,
  },
  {
    id: "azure-devops-integration",
    title: "Azure DevOps",
    category: "integrations",
    icon: Cloud,
    summary: "Connect Azure DevOps for repository, project, and pipeline access.",
    content: `# Azure DevOps Integration

## Connect

1. Go to **Integrations → Azure DevOps → Setup**
2. Click **Connect with Azure DevOps** — you'll be redirected to authorize
3. Select the organization and projects to connect

## Capabilities

- **OAuth** — secure authorization via Azure DevOps OAuth
- **Repos** — list repositories and branches
- **Organizations** — list Azure DevOps organizations
- **Projects** — list projects within an organization
- **Pull Requests** — list and manage pull requests

## Testing

Click **Test** on the setup page to verify the connection is healthy.
`,
  },
  {
    id: "slack-integration",
    title: "Slack",
    category: "integrations",
    icon: MessageSquare,
    summary: "Send governance alerts and notifications to Slack channels.",
    content: `# Slack Integration

## Connect (OAuth V2 App Install)

1. Go to **Settings → Integrations → Slack → Setup**
2. Click **Install App** — you'll be redirected to Slack to authorize the CognitivTrust bot in your workspace
3. Select the workspace and approve the requested scopes
4. After authorization, you're redirected back and Slack shows as "Connected"

No Slack Marketplace listing is required — the app installs directly via OAuth V2.

## Configure Notification Channel

1. On the Slack setup page, open **Chat Configuration**
2. Select your primary notification channel from the dropdown (e.g. \`#security-alerts\`)
3. Click **Save**
4. Click **Send Test Notification** to verify

## What You'll Receive

- **Security alerts** — governance violations with severity, rule, and direct links to PRs/traces
- **PR event notifications** — rich cards with repo, branch, diff stats, and action buttons
- **Deployment status** — environment, version, and status updates
- **Simple notifications** — member joins, status changes, weekly summaries

All messages use **rich formatting** (Block Kit) automatically — no manual block building needed.

## Message Types

| Type | Content |
|------|---------|
| **PR Event** | Repo, branch, author, diff stats, "View PR" button |
| **Security Alert** | Severity color bar, rule/verdict, "View Trace" button |
| **Deployment** | Environment, version, duration, status emoji |
| **Simple** | Title, body, custom fields, action buttons |
| **Attachment** | File metadata, download button |

## Bot Scopes

The app requests: \`chat:write\`, \`chat:write.public\`, \`channels:read\`, \`groups:read\`, \`im:read\`, \`mpim:read\`, \`users:read\`, \`team:read\`

## Webhooks (Events API)

To receive Slack events, configure your Slack app's Event Subscriptions URL:

\`\`\`
https://api.cognitivtrust.com/v1/plugins/slack/webhooks?org_id={org_id}
\`\`\`

Supported events: \`message\`, \`app_mention\`, \`channel_created\`, \`member_joined_channel\`, \`team_join\`

## Integration Checklist

After connecting, visit the **Checklist** tab on the setup page to verify:
- Connection status
- Bot token validity
- Channel access
- Notification channel configuration
`,
  },
  {
    id: "jira-integration",
    title: "Jira",
    category: "integrations",
    icon: SquareKanban,
    summary: "Automatically create security tickets for governance violations.",
    content: `# Jira Integration

## Connect

1. Go to **Integrations → Jira → Setup**
2. Authorize CognitivTrust to access your Jira instance
3. Configure which project to create tickets in

## Capabilities

- **Tickets** — automatically create tickets for governance violations
- **Tracking** — track remediation status
- **Linking** — link governance traces to Jira issues
`,
  },

  /* ── Admin ── */
  {
    id: "org-setup",
    title: "Organization Setup",
    category: "admin",
    icon: Building2,
    summary: "Create orgs, manage tiers, invite members, and configure SSO.",
    content: `# Organization Setup

## Subscription Tiers

| Feature | Free | Starter | Professional | Enterprise |
|---------|------|---------|-------------|------------|
| Max Members | 5 | 25 | 100 | Unlimited |
| Max Repositories | 10 | 50 | 200 | Unlimited |
| Custom Roles | ❌ | 5 | 20 | Unlimited |
| SSO | ❌ | ❌ | ✅ | ✅ |
| API Rate Limit | 100/min | 500/min | 2000/min | 10000/min |

## Member Management

### Built-in Roles

| Role | Description |
|------|-------------|
| **Owner** | Full permissions, can delete org |
| **Admin** | Manage members, roles, settings |
| **Manager** | Manage groups, invite members |
| **Member** | Standard access |
| **Viewer** | Read-only |
| **Guest** | Limited access |

### Inviting Members

1. Go to **Settings → Members tab**
2. Click **Invite**
3. Enter the email address and select a role
4. The invitee receives a token they can use on the onboarding page

## SSO Configuration

Supports **SAML 2.0** and **OIDC**.

1. Go to **Settings → SSO tab**
2. Click **Configure**
3. Enter your IdP Entity ID, SSO URL, and certificate
4. Save — members with matching email domains can now SSO in

Options:
- **Domain whitelist** — restrict which email domains can use SSO
- **Auto-provision** — automatically create accounts for new SSO users
- **Default role** — role assigned to new SSO users
`,
  },
  {
    id: "rbac-guide",
    title: "Roles & Permissions",
    category: "admin",
    icon: Lock,
    summary: "RBAC model, permission format, custom roles, and permission groups.",
    content: `# Roles & Permissions

## Permission Format

Permissions use the \`resource:action\` format. Example: \`governance:analyze\`.

## Permission Categories

| Resource | Actions | Description |
|----------|---------|-------------|
| \`organization\` | read, write, manage, delete | Organization management |
| \`members\` | read, write, invite, delete | Team member management |
| \`roles\` | read, write, delete | Role and group management |
| \`governance\` | read, write, delete, analyze | Policies, hooks, telemetry |
| \`plugins\` | read, write, admin, connect, disconnect | Plugin management |
| \`ide\` | read, write, configure | IDE extension setup |
| \`settings\` | read, write | Organization settings |
| \`billing\` | read, write | Billing and subscriptions |
| \`sso\` | read, write | SSO configuration |
| \`audit\` | read, export | Audit logs |

## Default Roles

| Role | Key Permissions |
|------|-----------------|
| Owner | All permissions |
| Admin | Everything except org delete |
| Manager | Members, projects, repos, governance, plugins |
| Developer | Projects, repos, governance analyze, IDE |
| Viewer | Read-only across all resources |
| Guest | Organization and projects read only |

## System Permission Groups

Pre-defined bundles: Governance Admin, Plugin Manager, Project Lead, IDE User, Billing Admin, Auditor, Notifier.

## Creating Custom Roles

1. Go to **Settings → Roles tab**
2. Click **New Role**
3. Name the role and assign permissions
`,
  },
  {
    id: "rate-limits-guide",
    title: "Rate Limiting",
    category: "admin",
    icon: Gauge,
    summary: "How rate limiting works, default rules, and how to manage custom rules.",
    content: `# Rate Limiting

## Overview

The rate limiting system protects against abuse using Redis-backed sliding windows.

## Key Features

- **Global and per-user limits** — system-wide and individual quotas
- **Flexible matching** — exact path, prefix, or regex pattern
- **Priority-based** — higher priority rules take precedence
- **Dynamic configuration** — update via the admin API or Settings → Rate Limits tab
- **Standard headers** — \`X-RateLimit-*\` headers on all responses

## Rule Types

| Type | Description | Example |
|------|-------------|---------|
| **Exact** | Matches exact URL path | \`/v1/auth/login\` |
| **Prefix** | Matches URL prefix | \`/v1/governance\` |
| **Regex** | Matches regex pattern | \`^/v1/plugins/[^/]+/connect$\` |

## Managing Rules

1. Go to **Settings → Rate Limits tab**
2. View all active rules in the table
3. Click **New Rule** to create a custom rule:
   - Name, URL pattern, match type, max requests, window (seconds)
4. Click the trash icon to delete a rule

## Response Headers

All responses include rate limit information:
- \`X-RateLimit-Limit\` — maximum requests allowed
- \`X-RateLimit-Remaining\` — requests remaining in current window
- \`X-RateLimit-Reset\` — timestamp when the window resets
`,
  },

  /* ── Reference ── */
  {
    id: "api-reference",
    title: "API Reference",
    category: "reference",
    icon: Code2,
    summary: "All v1 API endpoints — Auth, Organizations, Governance, Plugins, Admin.",
    content: `# API Reference

Base URL: your CognitivTrust backend (e.g. \`https://api.cognitivtrust.com\`)

Interactive docs: \`/docs\` (Swagger UI) or \`/redoc\`

All authenticated endpoints require: \`Authorization: Bearer <jwt>\`

---

## Auth (\`/v1/auth\`)

| Method | Path | Description |
|--------|------|-------------|
| POST | \`/v1/auth/signup\` | Create account |
| POST | \`/v1/auth/login\` | Login with email/password |
| GET | \`/v1/auth/me\` | Current user info |
| POST | \`/v1/auth/logout\` | Clear session |
| GET | \`/v1/auth/oauth/{provider}/login\` | OAuth flow (google, github, azure_devops) |
| POST | \`/v1/auth/switch-org\` | Switch org context |
| GET | \`/v1/auth/sso/login/{slug}\` | SSO login |
| GET | \`/v1/auth/providers\` | Available OAuth providers |

## Organizations (\`/v1/organizations\`)

| Method | Path | Description |
|--------|------|-------------|
| GET | \`/v1/organizations\` | List orgs |
| GET | \`/v1/organizations/{id}\` | Get org details |
| PATCH | \`/v1/organizations/{id}\` | Update org |
| GET | \`/v1/organizations/{id}/members\` | List members |
| POST | \`/v1/organizations/{id}/members/invite\` | Invite member |
| GET | \`/v1/organizations/{id}/roles\` | List roles |
| GET | \`/v1/organizations/{id}/sso\` | Get SSO config |
| POST | \`/v1/organizations/{id}/sso\` | Configure SSO |

## Governance (\`/v1/governance\`)

| Method | Path | Description |
|--------|------|-------------|
| GET | \`/v1/governance/policies\` | List policies |
| POST | \`/v1/governance/policies\` | Create policy |
| PATCH | \`/v1/governance/policies/{id}\` | Update policy |
| DELETE | \`/v1/governance/policies/{id}\` | Delete policy |
| GET | \`/v1/governance/config\` | Get governance config |
| PATCH | \`/v1/governance/config\` | Update config |
| GET | \`/v1/governance/telemetry/traces\` | Query traces |
| GET | \`/v1/governance/telemetry/realtime\` | Real-time stats |
| GET | \`/v1/governance/telemetry/analytics\` | Analytics |
| GET | \`/v1/governance/ide-config\` | IDE config |

## Plugins (\`/v1/plugins\`)

| Method | Path | Description |
|--------|------|-------------|
| GET | \`/v1/plugins\` | List all plugins |
| GET | \`/v1/plugins/{id}\` | Get plugin details |
| POST | \`/v1/plugins/{id}/connect\` | Connect plugin |
| POST | \`/v1/plugins/{id}/disconnect\` | Disconnect |
| POST | \`/v1/plugins/{id}/test\` | Test connection |
| POST | \`/v1/plugins/{id}/webhooks\` | Receive webhooks |
| GET | \`/v1/plugins/{id}/repos\` | List repos (VCS) |
| GET | \`/v1/plugins/{id}/sessions\` | List IDE sessions |
| GET | \`/v1/plugins/{id}/hooks\` | Get IDE hooks |

## Admin (\`/v1/admin\`)

| Method | Path | Description |
|--------|------|-------------|
| GET | \`/v1/admin/version\` | API and platform version |
| GET | \`/v1/admin/rate-limits\` | List rate limit rules |
| POST | \`/v1/admin/rate-limits\` | Create rule |
| PUT | \`/v1/admin/rate-limits/{name}\` | Update rule |
| DELETE | \`/v1/admin/rate-limits/{name}\` | Delete rule |
`,
  },
  {
    id: "faq",
    title: "FAQ & Troubleshooting",
    category: "reference",
    icon: HelpCircle,
    summary: "Common questions, troubleshooting tips, and support contact.",
    content: `# FAQ & Troubleshooting

## General

**Q: Does CognitivTrust change my workflow?**
A: No. It works invisibly — you only notice it when it blocks a policy violation.

**Q: What AI agents are supported?**
A: Cursor, VS Code (including GitHub Copilot), and Claude Code.

**Q: Is my code sent to CognitivTrust?**
A: CognitivTrust evaluates actions (prompts, commands, diffs) — not your full codebase. Data is masked per your privacy settings.

## IDE Issues

**Login window doesn't open**
- Check your default browser settings
- Try the login command again
- Ensure your firewall allows HTTPS to the backend

**Extension shows warning in status bar**
- Re-run \`CognitivTrust: Login\` — your token may have expired
- Tokens auto-refresh every 5 minutes (VS Code/Cursor)

**Hooks not firing**
- Cursor: check \`~/.cursor/hooks.json\` exists; run \`CognitivTrust: Configure IDE\`
- Claude Code: run \`/hooks\` to verify; re-run \`setup-claude.js\` if missing
- Backend must be reachable — hooks fail open by default

## Integration Issues

**OAuth redirect fails**
- Verify the OAuth app callback URL matches your deployment
- Check browser console for CORS errors

**Webhook not received**
- Verify the webhook URL includes \`?org_id=...\`
- Check the webhook delivery log in GitHub/Jira settings

**Test connection fails**
- Ensure the token/API key is valid and not expired
- Check that the plugin's external service is reachable

## Governance

**All actions showing "allow"**
- You're likely in Monitor mode — switch to Enforce to block violations
- Check that you have at least one policy with rules defined

**Block happening unexpectedly**
- Check the admin blocklist in Governance → Settings
- Review the trace detail to see which pattern matched

## Support

For enterprise support: **enterprise@cognitivtrust.com**
`,
  },
];

/* ─── Markdown renderer components ─────────────────────── */

const MD_COMPONENTS = {
  h1: ({ children }) => (
    <h1 className="text-3xl font-display font-bold text-text mb-6 pb-4 border-b border-border">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-xl font-display font-semibold text-text mt-10 mb-4">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-base font-display font-semibold text-text mt-8 mb-3">{children}</h3>
  ),
  p: ({ children }) => <p className="text-sm text-text-2 leading-relaxed mb-4">{children}</p>,
  ul: ({ children }) => <ul className="list-disc pl-5 space-y-1.5 mb-4 text-sm text-text-2">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal pl-5 space-y-1.5 mb-4 text-sm text-text-2">{children}</ol>,
  li: ({ children }) => <li className="leading-relaxed">{children}</li>,
  strong: ({ children }) => <strong className="text-text font-semibold">{children}</strong>,
  code: ({ className, children, ...props }) => {
    if (className?.includes("language-")) {
      return <code className="block font-mono text-xs text-accent-2" {...props}>{children}</code>;
    }
    return (
      <code className="rounded bg-surface-2 border border-border px-1.5 py-0.5 font-mono text-xs text-cyan" {...props}>{children}</code>
    );
  },
  pre: ({ children }) => (
    <pre className="rounded-md border border-border bg-surface-2 p-4 mb-4 overflow-x-auto">{children}</pre>
  ),
  a: ({ children, href }) => (
    <a href={href} className="text-accent-2 hover:text-accent underline underline-offset-2">{children}</a>
  ),
  table: ({ children }) => (
    <div className="overflow-x-auto mb-4 rounded-md border border-border">
      <table className="w-full text-sm">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-surface-2">{children}</thead>,
  th: ({ children }) => (
    <th className="px-4 py-2.5 text-left text-xs font-medium text-text-3 uppercase tracking-wider border-b border-border">{children}</th>
  ),
  td: ({ children }) => (
    <td className="px-4 py-2.5 text-text-2 border-b border-border">{children}</td>
  ),
  hr: () => <hr className="border-border my-8" />,
  blockquote: ({ children }) => (
    <blockquote className="border-l-2 border-accent pl-4 my-4 text-text-2 italic">{children}</blockquote>
  ),
};

/* ─── Component ────────────────────────────────────────── */

export default function DocsPage() {
  const [activeDoc, setActiveDoc] = useState("welcome");
  const [search, setSearch] = useState("");
  const [activeCategory, setActiveCategory] = useState(null);

  const filteredDocs = useMemo(() => {
    let list = DOCS;
    if (activeCategory) list = list.filter((d) => d.category === activeCategory);
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(
        (d) =>
          d.title.toLowerCase().includes(q) ||
          d.summary.toLowerCase().includes(q) ||
          d.content.toLowerCase().includes(q)
      );
    }
    return list;
  }, [search, activeCategory]);

  const currentDoc = DOCS.find((d) => d.id === activeDoc) || DOCS[0];

  return (
    <div className="min-h-screen bg-bg flex">
      {/* ── Sidebar ── */}
      <aside className="w-72 shrink-0 border-r border-border bg-surface flex flex-col">
        <div className="p-4 pb-3">
          <div className="flex items-center gap-2 mb-4 px-1">
            <BookOpen className="h-5 w-5 text-accent-2" />
            <h2 className="font-display font-semibold text-text">Documentation</h2>
          </div>
          <div className="flex items-center gap-2 rounded-md border border-border bg-bg px-3 py-1.5">
            <Search className="h-4 w-4 text-text-3 shrink-0" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search docs…"
              className="flex-1 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
            />
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 pb-4 space-y-4">
          {CATEGORIES.map((cat) => {
            const CatIcon = cat.icon;
            const items = filteredDocs.filter((d) => d.category === cat.id);
            if (search && items.length === 0) return null;

            return (
              <div key={cat.id}>
                <button
                  onClick={() => setActiveCategory(activeCategory === cat.id ? null : cat.id)}
                  className="flex w-full items-center gap-2 px-2 py-1.5 text-[11px] font-semibold uppercase tracking-widest text-text-3 hover:text-text-2"
                >
                  <CatIcon className="h-3.5 w-3.5" />
                  {cat.label}
                  <span className="ml-auto text-[10px] font-normal">{items.length}</span>
                </button>
                <div className="mt-1 space-y-0.5">
                  {items.map((doc) => (
                    <button
                      key={doc.id}
                      onClick={() => setActiveDoc(doc.id)}
                      className={`w-full flex items-center gap-2 rounded-sm px-3 py-2 text-sm font-medium text-left transition-colors ${
                        activeDoc === doc.id
                          ? "bg-accent/10 text-accent-2"
                          : "text-text-2 hover:bg-surface-2 hover:text-text"
                      }`}
                    >
                      <ChevronRight
                        className={`h-3 w-3 shrink-0 transition-transform ${
                          activeDoc === doc.id ? "rotate-90 text-accent-2" : "text-text-3"
                        }`}
                      />
                      {doc.title}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </nav>
      </aside>

      {/* ── Content ── */}
      <main className="flex-1 min-w-0 overflow-y-auto p-8 lg:p-12">
        <div className="max-w-3xl mx-auto">
          {/* Breadcrumb */}
          <div className="mb-6 flex items-center gap-2 text-xs text-text-3">
            <span>Docs</span>
            <ChevronRight className="h-3 w-3" />
            <span className="capitalize">
              {CATEGORIES.find((c) => c.id === currentDoc.category)?.label || currentDoc.category}
            </span>
            <ChevronRight className="h-3 w-3" />
            <span className="text-text-2">{currentDoc.title}</span>
          </div>

          <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>
            {currentDoc.content}
          </ReactMarkdown>
        </div>
      </main>
    </div>
  );
}
