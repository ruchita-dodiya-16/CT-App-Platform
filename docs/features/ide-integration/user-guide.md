---
title: IDE Integration — User Guide
tags: [ide, cursor, vscode, copilot, claude-code, setup, hooks, mcp, login]
---

# IDE Integration — User Guide

## Environment Variables

The extension injects two environment variables into every hook invocation:

| Variable | Purpose |
|----------|---------|
| `CT_GOVERNANCE_TOKEN` | API key used to authenticate hook requests to the backend |
| `CT_BACKEND_URL` | Base URL of your CognitivTrust API |

These are managed automatically. You only need to set them manually for advanced or self-hosted customization.

---

## Cursor

### Install

1. Open Cursor
2. Go to **Settings → Extensions** (or press `Cmd+Shift+X` / `Ctrl+Shift+X`)
3. Search for **CognitivTrust**
4. Click **Install**
5. Reload Cursor when prompted

### Log In

The extension uses a secure nonce handshake — no manual token pasting required:

1. Open the command palette (`Cmd+Shift+P` / `Ctrl+Shift+P`)
2. Type **CognitivTrust: Log In** and press Enter
3. A browser window opens to the CognitivTrust login page
4. Sign in with GitHub, Google, or Azure DevOps
5. After signing in, the browser completes the handshake automatically
6. Return to Cursor — you'll see a confirmation notification

The nonce expires after **5 minutes**. If login isn't completed in time, run the command again.

### What Gets Configured

After login, two files are written automatically:

**`~/.cursor/mcp.json`** — connects Cursor's AI to your organization's security rules:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "streamableHttp",
      "url": "https://localhost/mcp/mcp",
      "headers": { "Authorization": "Bearer <your-token>" }
    }
  }
}
```

**`~/.cursor/hooks.json`** — security hooks that run on every AI agent action:

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution":  [{ "command": "..." }],
    "afterShellExecution":   [{ "command": "..." }],
    "beforeMCPExecution":    [{ "command": "..." }],
    "afterMCPExecution":     [{ "command": "..." }],
    "beforeReadFile":        [{ "command": "..." }],
    "afterFileEdit":         [{ "command": "..." }],
    "beforeSubmitPrompt":    [{ "command": "..." }],
    "stop":                  [{ "command": "..." }]
  }
}
```

These files are managed automatically. The extension refreshes your API key every 5 minutes.

### Verify

- Check the status bar at the bottom right — you should see **CognitivTrust** without a warning
- Run **CognitivTrust: Status** from the command palette to see connection details

---

## VS Code

### Install

1. Open VS Code
2. Click the Extensions icon in the sidebar (or press `Cmd+Shift+X` / `Ctrl+Shift+X`)
3. Search for **CognitivTrust**
4. Click **Install**
5. Reload VS Code when prompted

### Log In

Same nonce-based flow as Cursor:

1. Open the command palette (`Cmd+Shift+P` / `Ctrl+Shift+P`)
2. Type **CognitivTrust: Log In** and press Enter
3. Browser opens → sign in → return to VS Code

### What Gets Configured

Same as Cursor but in VS Code config directories:

- **`~/.vscode/mcp.json`** — MCP server connection
- **`~/.vscode/hooks.json`** — security hooks (same events as Cursor)

---

## GitHub Copilot (in VS Code)

No separate setup — GitHub Copilot runs inside VS Code. Install the CognitivTrust extension in VS Code and log in. Security hooks automatically cover Copilot's agent-mode actions.

### What CognitivTrust covers for Copilot

| Copilot action | Hook that fires |
|----------------|-----------------|
| Suggests and you accept a shell command | `beforeShellExecution` |
| Edits a file in agent mode | `afterFileEdit` |
| Uses an MCP tool | `beforeMCPExecution` |

> **Note**: Copilot's inline ghost text completions are **not** intercepted — hooks only fire on agent-mode actions.

### Verify

1. Open Copilot Chat in agent mode
2. Ask it to run a shell command or edit a file
3. Check **Governance → Traces** in CognitivTrust — you should see the action logged

---

## Claude Code

Claude Code is a CLI tool, not a VS Code extension.

### Prerequisites

- [Claude Code](https://code.claude.com) installed and working
- **Node.js ≥ 24** (the CLI publishes with `engines.node >= 24`)

### Set Up

The easiest path is the published npm package — no checkout required:

```bash
# Zero-install (recommended)
npx cognitivtrust-claude

# Or install globally
npm install -g cognitivtrust-claude
cognitivtrust-claude
```

With custom URLs (self-hosted backend / local platform):

```bash
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com

# Local development stack
npx cognitivtrust-claude \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

From the CognitivTrust repository (local dev / demo):

```bash
node extension/bin/setup-claude.js \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

The CLI prints the login URL to the terminal, opens it in your browser,
waits for authentication, writes the config files, then auto-closes the
browser tab on success. Environment variables `COGNITIVTRUST_BACKEND`,
`COGNITIVTRUST_MCP`, `COGNITIVTRUST_FRONTEND` can be used instead of flags.

### What Gets Configured

**`~/.claude.json`** — MCP server connection:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "http",
      "url": "https://localhost/mcp/mcp",
      "headers": { "Authorization": "Bearer <your-token>" }
    }
  }
}
```

**`~/.claude/settings.json`** — security hooks:

```json
{
  "hooks": {
    "PreToolUse": [{ "..." }],
    "PostToolUse": [{ "..." }],
    "UserPromptSubmit": [{ "..." }],
    "Stop": [{ "..." }],
    "SessionStart": [{ "..." }],
    "SessionEnd": [{ "..." }]
  }
}
```

### Verify

1. Start Claude Code: `claude`
2. Type `/mcp` — **cognitivtrust** should appear in the connected servers list
3. Type `/hooks` — **PreToolUse**, **PostToolUse**, **UserPromptSubmit** should show CognitivTrust entries
4. Ask Claude to run a shell command — you should see "CognitivTrust security check" in the spinner

### Token Refresh

Unlike Cursor/VS Code (which auto-refresh every 5 minutes), Claude Code writes
a static token valid for **30 days**. To refresh, re-run the setup command
(it's fully idempotent):

```bash
# Same command you used for initial setup
npx cognitivtrust-claude
# or
cognitivtrust-claude
# or, from the repo
node extension/bin/setup-claude.js
```

### Removing CognitivTrust from Claude Code

To cleanly remove only the CognitivTrust entries (preserving any other MCP
servers and hooks in your config):

```bash
npx cognitivtrust-claude --uninstall
# or, if globally installed:
cognitivtrust-claude --uninstall
# or, from the repo:
node extension/bin/setup-claude.js --uninstall
```

---

## All Editors — Common Behavior

| What | How |
|------|-----|
| **Reviews AI actions** | Security hooks run before shell commands, file edits, and MCP calls |
| **Blocks policy violations** | If an action violates your org's policies, the hook returns a block signal |
| **Audits everything** | Every action, approval, and block is logged to the governance audit trail |
| **Stays invisible** | You only notice CognitivTrust when it blocks something |

### Signing Out

- **Cursor / VS Code**: Run **CognitivTrust: Log Out** from the command palette
- **Claude Code**: Remove the `cognitivtrust` entries from `~/.claude.json` and `~/.claude/settings.json`

---

---

## Extension Settings (Cursor / VS Code)

All CognitivTrust extension settings can be configured via the VS Code / Cursor Settings UI (`⌘,`) or by editing your `settings.json` directly. Search for **"CognitivTrust"** in Settings to find all fields.

| Setting | Default | Description |
|---------|---------|-------------|
| `ctrust.backendUrl` | `https://dev-api.cognitivtrust.com` | CognitivTrust backend API URL |
| `ctrust.mcpUrl` | `https://dev-mcp.cognitivtrust.com` | MCP server URL |
| `ctrust.frontendUrl` | `https://dev-app.cognitivtrust.com` | Web app URL (used for OAuth login) |
| `ctrust.autoConfigureHooks` | `true` | Automatically write MCP and hook config files on login |
| `ctrust.allowInsecureTLS` | `false` | Skip TLS certificate verification for backend connections — enable when using IP addresses or self-signed certificates on non-localhost hosts |

```jsonc
// settings.json — workspace or global
{
  "ctrust.backendUrl":       "https://api.your-org.com",
  "ctrust.mcpUrl":           "https://mcp.your-org.com",
  "ctrust.frontendUrl":      "https://app.your-org.com",
  "ctrust.autoConfigureHooks": true,
  "ctrust.allowInsecureTLS": false
}
```

!!! note "TLS for localhost"
    TLS is automatically bypassed for `localhost` and `127.0.0.1` — no setting needed. Only enable `ctrust.allowInsecureTLS` for remote IP addresses or domains with self-signed certificates.

When you change any `ctrust.*` setting while logged in, the extension automatically refreshes your MCP and hook configuration. You may need to toggle the MCP server off/on in **Cursor Settings → Tools & MCPs** for the URL change to take effect.

---

## See Also

- [IDE Integration Overview](overview.md)
- [IDE Integration Developer Guide](developer-guide.md)
- [Governance — what hooks evaluate](../governance/user-guide.md)
- [Troubleshooting](troubleshooting.md)
