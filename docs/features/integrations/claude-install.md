---
title: Claude Code — Installation Guide
tags: [claude-code, installation, hooks, setup, npm, distribution, mcp]
---

# Claude Code — Installation Guide

CognitivTrust for Claude Code is a pure Node.js sidecar — no IDE extension needed.
A single setup command wires governance hooks and MCP tools directly into your
`~/.claude/` config. Every Claude session is protected from that point on.

---

## Prerequisites

| Requirement | Check |
|-------------|-------|
| **Node.js** | **≥ 24** for the published npm package (`npx cognitivtrust-claude` / `npm install -g cognitivtrust-claude`). For running `node extension/bin/setup-claude.js` from this repo, use any **current LTS** Node supported by your team (24 recommended). |
| **Claude Code** installed | `claude --version` |
| A running CognitivTrust backend | provided by your org admin |

That's it. No build step. No Docker. No Python.

!!! note "VSIX vs npm — two packages"

    - **VS Code / Cursor extension** — lives in `extension/`. Build with `vsce package` from that folder. It does **not** publish to npm as `cognitivtrust-claude`.
    - **Claude / Cursor setup CLI** — lives in `claude-cli/`. Publish with `npm publish` from that folder. It mirrors `bin/setup-claude.js`, `sidecar/hook.js`, and shared `src/` files from `extension/` at pack time (`prepack` script). This avoids `vsce` and npm `files` / `.vscodeignore` conflicts.

---

## Installation Methods

### Method A — `npx` (zero install, recommended for end users)

```bash
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com
```

A browser window opens → log in → done.

> **Self-hosted / local platform:**
> ```bash
> npx cognitivtrust-claude \
>   --backend  https://localhost/api \
>   --mcp      https://localhost/mcp \
>   --frontend https://localhost/app
> ```

!!! info "`--mcp` is separate from `--backend`"
    MCP runs on its own subdomain (`mcp.your-org.com`) in production and its
    own port/path in local dev. If you omit `--mcp`, the CLI uses the default
    (`https://dev-mcp.cognitivtrust.com`) — **not** a value derived from
    `--backend`. Always set all three flags when pointing at a custom
    environment.

---

### Method B — Global npm install

Install once, run from anywhere:

```bash
npm install -g cognitivtrust-claude

# Then set up Claude Code
cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com
```

---

### Method C — From the platform repo (local dev / demo)

Use this when running the full platform locally — always uses the **canonical**
sources under `extension/`:

```bash
# From the repo root
node extension/bin/setup-claude.js \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

No install needed — runs directly from source.

To build and test the **same tarball** npm would ship — without publishing —
from the repo root:

```bash
cd claude-cli

# Preview what would be packed
npm run pack:dry

# Actually produce the .tgz on disk
npm run pack

# Smoke-install it in a scratch folder
mkdir -p /tmp/ct-smoke && cd /tmp/ct-smoke
npm init -y >/dev/null
npm install /Users/you/platform/claude-cli/cognitivtrust-*.tgz
./node_modules/.bin/cognitivtrust-claude --help
```

> Full recipe (isolated install, end-to-end run against `https://localhost/...`,
> config verification, cleanup between runs) lives in
> [Publishing the CLI to npm → Local testing](claude-npm-publish.md#local-testing-before-npm-publish).

---

## What Happens During Setup

1. **Nonce generated** — a one-time auth token is created locally.
2. **Login URL printed to the terminal.** The CLI always prints the full
   URL before trying to open the browser, so you can copy-paste it manually
   on headless / remote / locked-down machines where `open` / `xdg-open`
   can't reach a browser:

   ```text
     Opening browser for login...
     If the browser didn't open, visit this URL manually:
       https://app.your-org.com/auth?ide_nonce=…&ide=claude_code
   ```
3. **Browser opens** — same URL; complete OAuth with GitHub / Google / Azure DevOps.
4. **Tab auto-closes.** On the success screen ("Connected!") the tab counts
   down from 5s and then calls `window.close()`. A **"Close now"** link is
   always visible as a manual fallback (Safari and some strict browsers
   refuse programmatic close).
5. **Token polled** — setup waits up to 5 minutes for authentication to complete.
6. **Config written automatically:**

| File | What's written |
|------|---------------|
| `~/.claude.json` | CognitivTrust MCP server (tool calls: `check_policy`, `get_org_rules`, `report_violation`) |
| `~/.claude/settings.json` | Security hooks for `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SessionStart`, `SessionEnd` |

7. **Done** — every new Claude Code session is governed automatically.

---

## Verifying the Installation

After setup, confirm the config was written:

```bash
# Check MCP server was registered
cat ~/.claude.json | grep cognitivtrust

# Check hooks were installed
cat ~/.claude/settings.json | grep cognitivtrust

# Check the hook script exists and is executable
node ~/.claude/settings.json  # not runnable, but shows the path used

# Quick connectivity test (replace URL with your backend)
curl -s https://localhost/api/health
```

Or run the full hook protocol test suite (if you have the platform repo):

```bash
cd extension/tests/hook-protocol
node run-scenarios.js
```

---

## Configuration Options

| Flag | Env var | Default | Description |
|------|---------|---------|-------------|
| `--backend <url>`  | `COGNITIVTRUST_BACKEND`  | `https://dev-api.cognitivtrust.com` | CognitivTrust API URL |
| `--mcp <url>`      | `COGNITIVTRUST_MCP`      | `https://dev-mcp.cognitivtrust.com` | MCP server URL (separate subdomain/host) |
| `--frontend <url>` | `COGNITIVTRUST_FRONTEND` | `https://dev-app.cognitivtrust.com` | CognitivTrust web app URL (used for OAuth) |
| `--insecure`       | `COGNITIVTRUST_INSECURE=true` | `false`                        | Skip TLS certificate verification (for IP addresses or self-signed certificates) |
| `--help`           | —                        | —                                   | Print usage |

---

## TLS / Self-Signed Certificates

The CLI handles TLS certificate verification automatically:

| Host type | Behavior |
|-----------|----------|
| `localhost` / `127.0.0.1` | TLS verification automatically bypassed — self-signed certs work without any flags |
| IP address (e.g. `https://192.168.1.10/api`) | TLS verification **not** bypassed automatically — requires `--insecure` |
| Domain name with self-signed cert | TLS verification **not** bypassed automatically — requires `--insecure` |

To skip TLS verification for non-localhost hosts:

```bash
# Via flag
npx cognitivtrust-claude --insecure \
  --backend  https://192.168.1.10/api \
  --mcp      https://192.168.1.10/mcp \
  --frontend https://192.168.1.10/app

# Via environment variable
COGNITIVTRUST_INSECURE=true npx cognitivtrust-claude \
  --backend  https://govern.internal/api \
  --mcp      https://govern.internal/mcp \
  --frontend https://govern.internal/app
```

!!! warning "Security note"
    `--insecure` disables all TLS certificate validation. Only use it on private/internal networks where you control the certificates. Never use it in production environments with public traffic.

These map 1:1 with the VS Code / Cursor extension settings
(`ctrust.backendUrl`, `ctrust.mcpUrl`, `ctrust.frontendUrl`), so the CLI and
the extension can both point at the same environment using the same values.

### Examples

```bash
# Production (split subdomains)
npx cognitivtrust-claude \
  --backend  https://api.acme.com \
  --mcp      https://mcp.acme.com \
  --frontend https://app.acme.com

# Self-hosted behind nginx (single domain, path routing)
npx cognitivtrust-claude \
  --backend  https://govern.acme.internal/api \
  --mcp      https://govern.acme.internal/mcp \
  --frontend https://govern.acme.internal/app

# Local development (platform running in Docker)
node extension/bin/setup-claude.js \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

---

## Changing Defaults

### VS Code / Cursor Extension

The extension ships with built-in defaults for all three endpoint URLs. Override them via the standard VS Code / Cursor settings UI or by editing your `settings.json` directly:

```jsonc
// .vscode/settings.json  (workspace)  or  ~/Library/Application Support/Code/User/settings.json  (global)
{
  "ctrust.backendUrl":  "https://api.your-org.com",
  "ctrust.frontendUrl": "https://app.your-org.com",
  "ctrust.mcpUrl":      "https://mcp.your-org.com"
}
```

| Setting | Default | Description |
|---------|---------|-------------|
| `ctrust.backendUrl` | `https://dev-api.cognitivtrust.com` | CognitivTrust backend API URL |
| `ctrust.frontendUrl` | `https://dev-app.cognitivtrust.com` | Web app URL (used for OAuth login) |
| `ctrust.mcpUrl` | `https://dev-mcp.cognitivtrust.com` | MCP server URL |

You can also search for **"CognitivTrust"** in the VS Code / Cursor Settings UI (`⌘,`) to find all three fields.

### `cognitivtrust-claude` CLI (npm package)

The CLI defaults can be overridden at any time with `--backend`, `--mcp`, and
`--frontend` flags — no reinstall required:

```bash
# Point at your own hosted environment
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com

# Point at a local dev stack
npx cognitivtrust-claude \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

See [Configuration Options](#configuration-options) above for the full flag reference.

---

## Updating

Re-run the same setup command. It is fully **idempotent** — running it again
updates the config in-place without duplicating entries or breaking anything.

```bash
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com
```

---

## Uninstalling / Removing Hooks

Use the built-in `--uninstall` flag — it only removes CognitivTrust's own
entries, leaving every other MCP server, hook, and setting in place:

```bash
# If you used npx
npx cognitivtrust-claude --uninstall

# If you installed globally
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

The command is idempotent — re-running it after the entries are already gone
is a no-op. Use `--remove` as an alias if you prefer.

### What `--uninstall` does (and doesn't) change

| File | CognitivTrust entry removed | Other entries preserved |
|------|------------------------------|--------------------------|
| `~/.claude.json` | `mcpServers.cognitivtrust` | All other `mcpServers.*` + top-level settings |
| `~/.claude/settings.json` | Hook groups whose command points at `hook.js` or whose URL mentions `cognitivtrust` | All other hooks, permissions, keybindings |

If you want a fully clean slate (e.g. before switching between environments),
you can delete `~/.claude.json` and `~/.claude/settings.json` entirely — but
that will also remove any non-CognitivTrust configuration you've added.

---

## How It Works After Installation

```
You type a prompt in Claude Code
          │
          ▼
[UserPromptSubmit hook fires]
  → node ~/.../hook.js
  → POST /v1/governance/policies/analyze
  → verdict: allow / warn / block
  → intelligence injected as systemMessage
          │
          ▼
Claude sees your prompt + any injected guidance
          │
          ▼
Claude uses a tool (e.g. Write, Bash)
          │
          ▼
[PreToolUse hook fires — BEFORE execution]
  → same flow — block never reaches the tool
          │
          ▼
Tool runs
          │
          ▼
[PostToolUse hook fires — AFTER execution]
  → validates written code against constitution
  → violations injected back into Claude's context
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| Browser doesn't open | `open` / `xdg-open` missing | Manually visit the URL printed in the terminal |
| "Plugin 'claude_code' not found" | Backend not running or wrong backend URL | Check `--backend` points to the running platform API |
| Token poll times out (5 min) | Login not completed in time | Re-run setup; complete the browser login faster |
| TLS certificate error on localhost | Self-signed cert on `localhost` | Automatically handled — no action needed |
| TLS certificate error on IP/domain | Self-signed cert on non-localhost host | Add `--insecure` flag or set `COGNITIVTRUST_INSECURE=true` |
| Hooks not firing in Claude | `~/.claude/settings.json` not found or empty | Re-run setup; verify the file exists |
| "Cannot find module" error | Running setup from wrong directory | Run from repo root: `node extension/bin/setup-claude.js` |
| All verdicts are `allow` | Org enforcement mode is **Monitor** | Switch to **Enforce** in Governance → Settings |

---

## See Also

- [Claude Code Integration Overview](claude.md)
- [Governance Constitution — Demo Guide](../governance/constitution-demo.md)
- [Hook Protocol Testing Guide](../ide-integration/hook-protocol-testing.md) *(Claude + Cursor harness)*
- [IDE Integration Developer Guide](../ide-integration/developer-guide.md)
- [Publishing the CLI to npm](claude-npm-publish.md)
