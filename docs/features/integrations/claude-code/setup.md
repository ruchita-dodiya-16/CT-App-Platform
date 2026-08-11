---
title: Claude Code Integration — Setup Guide
tags: [claude-code, setup, npm, npx, hooks, mcp, configuration, cli]
description: Complete setup guide for the Claude Code integration — installing the sidecar, authenticating, and configuring for your environment.
---

# Claude Code Integration — Setup Guide

## Prerequisites

| Requirement | Check |
|-------------|-------|
| **Node.js** ≥ 24 | `node --version` |
| **Claude Code** installed | `claude --version` |
| A running CognitivTrust backend | Provided by your org admin |
| Your three platform URLs | `--backend`, `--mcp`, `--frontend` |

---

## Installation Methods

### Method A — `npx` (Recommended — No Install Required)

Run the setup command with your org's platform URLs:

```bash
npx cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

This installs nothing globally — `npx` runs the latest version directly.

For **local / self-hosted** platform:
```bash
npx cognitivtrust-claude \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

---

### Method B — Global npm Install

Install once, run from anywhere:

```bash
npm install -g cognitivtrust-claude

# Then run setup:
cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

---

### Method C — From the Platform Repository (Local Dev)

For developers running the full platform locally — uses canonical sources from the repo:

```bash
# From the repo root
node extension/bin/setup-claude.js \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

---

## What Happens During Setup

1. **Nonce generated** — a one-time token is created locally
2. **Login URL printed** — the CLI always prints the full URL before trying to open the browser:
   ```text
   Opening browser for login...
   If the browser didn't open, visit this URL manually:
     https://app.yourdomain.com/auth?ide_nonce=…&ide=claude_code
   ```
3. **Browser opens** — complete OAuth with GitHub, Google, or Azure DevOps SSO
4. **Tab auto-closes** after successful authentication
5. **Token polled** — setup waits up to 5 minutes for login to complete
6. **Config written automatically** to `~/.claude.json` and `~/.claude/settings.json`

---

## Configuration Options

All flags can be replaced with environment variables:

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--backend <url>` | `COGNITIVTRUST_BACKEND` | `https://dev-api.cognitivtrust.com` | CognitivTrust API URL |
| `--mcp <url>` | `COGNITIVTRUST_MCP` | `https://dev-mcp.cognitivtrust.com` | MCP server URL |
| `--frontend <url>` | `COGNITIVTRUST_FRONTEND` | `https://dev-app.cognitivtrust.com` | Web app URL (OAuth login) |
| `--insecure` | `COGNITIVTRUST_INSECURE=true` | `false` | Skip TLS certificate verification |
| `--uninstall` | — | — | Remove CognitivTrust config entries |
| `--help` | — | — | Print usage |

!!! important "`--mcp` is separate from `--backend` — use `MCP_GATEWAY_URL`, not `API_BASE`"
    The MCP server runs on its own subdomain or path — it is **not** reachable at `api.yourdomain.com/mcp`. Do not use the API base URL for `--mcp`; that will return 404. Always set all three flags explicitly for self-hosted environments.

    **Correct `--mcp` values by deployment mode:**

    | Deployment mode | `--mcp` value |
    |----------------|---------------|
    | Local / IP mode (no domain) | `https://localhost/mcp` |
    | VM with IP only | `https://<vm-ip>/mcp` |
    | Domain mode (`DOMAIN_MCP` set) | `https://mcp.yourdomain.com/mcp` |

    The `/ide-config` endpoint (`GET /api/v1/governance/ide-config`) returns the correct MCP URL automatically when `MCP_GATEWAY_URL` is configured on the backend — your admin can share the pre-filled URL from there.

---

## TLS / Self-Signed Certificates

| Host type | Behavior |
|-----------|----------|
| `localhost` / `127.0.0.1` | TLS verification **automatically bypassed** |
| IP address (e.g. `https://192.168.1.10/api`) | TLS verification **enforced** — requires `--insecure` |
| Domain with self-signed cert | TLS verification **enforced** — requires `--insecure` |

```bash
# Use --insecure for IP addresses or self-signed certs on non-localhost hosts
COGNITIVTRUST_INSECURE=true npx cognitivtrust-claude \
  --backend  https://192.168.1.10/api \
  --mcp      https://192.168.1.10/mcp \
  --frontend https://192.168.1.10/app
```

!!! warning
    `--insecure` disables all TLS validation. Only use on trusted private/internal networks.

---

## Verifying the Installation

After setup, confirm the config was written correctly:

```bash
# MCP server registered
cat ~/.claude.json | grep -A 5 cognitivtrust

# Hooks installed
cat ~/.claude/settings.json | grep -A 2 cognitivtrust

# Connectivity test
curl -s https://api.yourdomain.com/v1/health
```

Or run the full hook protocol test suite (if you have the platform repo):

```bash
cd extension/tests/hook-protocol
node run-scenarios.js
```

---

## Updating

Re-run the same setup command — it is fully **idempotent**:

```bash
npx cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

Running it again updates the config in-place without duplicating entries.

---

## Uninstalling / Removing Hooks

Use the `--uninstall` flag — removes only CognitivTrust entries, leaving all other MCP servers and hooks untouched:

```bash
# Via npx
npx cognitivtrust-claude --uninstall

# If installed globally
cognitivtrust-claude --uninstall

# From the platform repo
node extension/bin/setup-claude.js --uninstall
```

Output on success:
```text
CognitivTrust — Claude Code Uninstall

Removed CognitivTrust entries from:
  ~/.claude.json           — MCP server entry
  ~/.claude/settings.json  — hook entries

Other MCP servers and hooks in these files are untouched.
Restart Claude Code to pick up the change.
```

---

## Connect in the Platform Dashboard

After running setup, your connection is visible in the web app:

1. Log in to the CognitivTrust web app
2. Go to **Settings → Integrations**
3. The **Claude Code** tile shows **Connected** for your user account

---

## Example URL Patterns

```bash
# Cloud-hosted (split subdomains)
npx cognitivtrust-claude \
  --backend  https://api.acme.com \
  --mcp      https://mcp.acme.com \
  --frontend https://app.acme.com

# Self-hosted (single domain, path routing behind nginx)
npx cognitivtrust-claude \
  --backend  https://govern.acme.internal/api \
  --mcp      https://govern.acme.internal/mcp \
  --frontend https://govern.acme.internal/app

# Local development (Docker Compose)
node extension/bin/setup-claude.js \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

---

## For Platform Engineers

The Claude Code plugin requires no special backend environment variables beyond the standard CognitivTrust configuration. The CLI authenticates via standard OAuth and stores the API key in the `plugin_configs` table.

The setup steps shown in **Settings → Integrations → Claude Code** are driven by:
```
backend/plugins/ide/claude_code/manifest.json
```

Key field in the manifest:
```json
"setup_sections": [
  {
    "type": "setup_guide",
    "steps": [...],
    "command": "npx @cognitivtrust/cognitivtrust-claude"
  }
]
```

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [Detailed Installation Guide](../claude-install.md)
- [Publishing the CLI to npm](../claude-npm-publish.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
