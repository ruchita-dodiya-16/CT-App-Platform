---
title: Cursor Integration — Setup Guide
tags: [cursor, setup, extension, vsix, hooks, mcp, configuration, api-key]
description: Complete setup guide for the Cursor IDE integration — installing the extension, authenticating, and configuring for your environment.
---

# Cursor Integration — Setup Guide

## Prerequisites

| Requirement | Check |
|-------------|-------|
| **Cursor IDE** installed | [cursor.sh](https://cursor.sh) |
| **Node.js** ≥ 18 | `node --version` |
| A running CognitivTrust backend | Provided by your org admin |
| Your backend URL | e.g. `https://api.yourdomain.com` |

---

## Step 1 — Install the CognitivTrust Extension

### Option A — From the Extensions Marketplace (Recommended)

1. Open Cursor
2. Open the Extensions panel: `Ctrl+Shift+X` (Windows/Linux) or `Cmd+Shift+X` (macOS)
3. Search for **"CognitivTrust"**
4. Click **Install**

### Option B — From a `.vsix` File

If your org distributes the extension as a `.vsix` package:

1. Open Cursor
2. Open Extensions panel: `Cmd+Shift+X` / `Ctrl+Shift+X`
3. Click the **"..."** menu (top-right of the panel)
4. Select **"Install from VSIX..."**
5. Choose the `.vsix` file provided by your admin

---

## Step 2 — Configure Backend URLs

If your org uses a self-hosted CognitivTrust instance, configure the extension to point at your environment:

1. Open **Cursor → Settings** (or **File → Preferences → Settings**)
2. Search for **"CognitivTrust"**
3. Set the following:

   | Setting | Description | Example |
   |---------|-------------|---------|
   | `ctrust.backendUrl` | CognitivTrust backend API URL | `https://api.yourdomain.com` |
   | `ctrust.frontendUrl` | CognitivTrust web app URL (for login) | `https://app.yourdomain.com` |
   | `ctrust.mcpUrl` | MCP server URL | `https://mcp.yourdomain.com` |

   Or edit `settings.json` directly:
   ```jsonc
   {
     "ctrust.backendUrl":  "https://api.yourdomain.com",
     "ctrust.frontendUrl": "https://app.yourdomain.com",
     "ctrust.mcpUrl":      "https://mcp.yourdomain.com"
   }
   ```

   !!! note "MCP is a separate host — use `MCP_GATEWAY_URL`, not `API_BASE`"
       The MCP server runs on its own subdomain or path — it is **not** reachable at `{backendUrl}/mcp`. Do not use the API base URL for MCP; that will return 404.

       **Correct MCP URLs by deployment mode:**

       | Deployment mode | `ctrust.mcpUrl` value |
       |----------------|-----------------------|
       | Local / IP mode (no domain) | `https://localhost/mcp` |
       | VM with IP only | `https://<vm-ip>/mcp` |
       | Domain mode (`DOMAIN_MCP` set) | `https://mcp.yourdomain.com/mcp` |

       The `/ide-config` endpoint (`GET /api/v1/governance/ide-config`) returns the correct MCP URL automatically when `MCP_GATEWAY_URL` is configured on the backend — your admin can share the pre-filled URL from there.

### TLS Certificates

| Host type | Behavior |
|-----------|----------|
| `localhost` / `127.0.0.1` | TLS verification automatically bypassed |
| IP address | TLS verification enforced — requires a valid certificate |
| Domain with self-signed cert | Add `"ctrust.insecure": true` to settings.json |

---

## Step 3 — Authenticate

1. After installing the extension, a **CognitivTrust** item appears in the Cursor status bar at the bottom
2. Click the status bar item (or run the command palette: `Ctrl+Shift+P` → `CognitivTrust: Sign In`)
3. A browser window opens with the CognitivTrust login page
4. Sign in with your organization credentials (GitHub, Google, or Azure DevOps SSO)
5. After successful login, the browser shows "Connected!" and auto-closes
6. The status bar item updates to show your username — you are now connected

!!! info "Browser didn't open?"
    The extension prints the login URL in the Cursor Output panel. Copy-paste it into a browser manually.

---

## Step 4 — Verify Governance Hooks

After authentication, the extension automatically installs governance hooks into Cursor's configuration. Verify they are active:

1. Open the Command Palette: `Ctrl+Shift+P` / `Cmd+Shift+P`
2. Run: **CognitivTrust: Check Hook Status**
3. The Output panel shows hook registration status for each event type

To verify MCP tools are available:
1. Open a Cursor AI chat window
2. Type: `@CognitivTrust check_policy` — Cursor should suggest the MCP tool

---

## Step 5 — Connect in the Platform Dashboard

To see the Cursor integration in the CognitivTrust dashboard:

1. Log in to the CognitivTrust web app
2. Go to **Settings → Integrations**
3. The **Cursor** tile should show as **Connected** for your user account

If it shows as not connected, try signing out and back in from the extension.

---

## Configuration Reference

### Extension Settings

All settings can be configured via the Settings UI (search for "CognitivTrust") or by editing `settings.json`:

```jsonc
{
  // CognitivTrust backend API URL
  "ctrust.backendUrl": "https://dev-api.cognitivtrust.com",

  // CognitivTrust web app URL (used for OAuth login)
  "ctrust.frontendUrl": "https://dev-app.cognitivtrust.com",

  // MCP server URL (separate from backend)
  "ctrust.mcpUrl": "https://dev-mcp.cognitivtrust.com",

  // Skip TLS verification (for self-signed certs on non-localhost)
  "ctrust.insecure": false
}
```

### What the Extension Writes Automatically

When you sign in, the extension writes to:

| File | What's Written |
|------|---------------|
| `.cursor/mcp.json` or `~/.cursor/mcp.json` | CognitivTrust MCP server entry (`check_policy`, `get_org_rules`, `report_violation`) |
| VS Code / Cursor settings | Hook configurations for `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `SessionStart`, `SessionEnd` |

These are written automatically — no manual configuration required.

---

## For Platform Engineers: Backend Setup

The Cursor plugin on the backend side does not require any special environment variables beyond the standard CognitivTrust backend configuration. The extension authenticates using the standard OAuth flow and receives an API key stored in the `plugin_configs` table.

The platform UI entry for the Cursor plugin is driven by:
```
backend/plugins/ide/cursor/manifest.json
```

The setup steps shown in **Settings → Integrations → Cursor** are dynamically rendered from this manifest — no frontend code changes are needed to update them.

---

## Updating the Extension

To update to a newer version:

### From Marketplace
Cursor auto-updates extensions. To manually check: Extensions panel → right-click CognitivTrust → **Check for Updates**.

### From `.vsix`
Install the new `.vsix` over the existing installation using **Install from VSIX...**. Previous settings and credentials are preserved.

---

## Uninstalling

To remove CognitivTrust from Cursor:

1. Extensions panel → right-click **CognitivTrust** → **Uninstall**
2. The extension removes its governance hooks from Cursor's configuration automatically

Or use the command palette: **CognitivTrust: Uninstall and Remove Hooks**

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Hook Protocol Testing](../../ide-integration/hook-protocol-testing.md)
