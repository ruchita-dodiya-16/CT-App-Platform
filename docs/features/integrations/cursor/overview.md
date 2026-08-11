---
title: Cursor IDE Integration — Overview & Features
tags: [cursor, ide, extension, hooks, governance, mcp, ai-coding]
description: What the Cursor integration does, its capabilities, and how governance hooks work.
---

# Cursor Integration

## What Does This Integration Do?

The Cursor integration connects CognitivTrust to [Cursor IDE](https://cursor.sh) — an AI-powered code editor — via a **VS Code / Cursor extension**. Once installed, CognitivTrust intercepts every AI agent action in Cursor and applies your organization's governance policies in real time.

**What the integration provides:**

- **Real-time governance** — every prompt, tool call, and file edit is evaluated against your org's security constitution before execution
- **Pre-tool blocking** — dangerous operations (e.g. writing secrets, executing risky commands) are blocked *before* they run
- **Post-tool validation** — code written by AI is analyzed for policy violations and injected back into Claude's context
- **Session tracking** — all AI activity is logged to the CognitivTrust dashboard for audit and review
- **MCP tools** — Cursor gets access to `check_policy`, `get_org_rules`, and `report_violation` via the Model Context Protocol

---

## How Governance Hooks Work

The Cursor extension installs **hook handlers** that intercept Cursor's agent event lifecycle:

```
Developer types a prompt in Cursor
          │
          ▼
[UserPromptSubmit hook]
  → CognitivTrust evaluates prompt
  → verdict: allow / warn / block
  → governance guidance injected as context
          │
          ▼
Cursor's AI generates a response and calls tools
          │
          ▼
[PreToolUse hook — BEFORE execution]
  → Dangerous tool call? → block before it runs
  → Safe? → allow through
          │
          ▼
Tool executes (e.g. writes a file, runs a command)
          │
          ▼
[PostToolUse hook — AFTER execution]
  → Validates written code for violations
  → Findings injected into Cursor's context
          │
          ▼
[SessionEnd hook]
  → Session summary logged to dashboard
```

All hooks communicate with the CognitivTrust backend at `POST /v1/governance/policies/analyze`.

---

## Hook Events

| Hook Event | Trigger | Action |
|------------|---------|--------|
| `UserPromptSubmit` | User submits a prompt to Cursor AI | Analyze prompt; block or inject guidance |
| `PreToolUse` | AI is about to call a tool (Write, Bash, etc.) | Block dangerous tool calls before execution |
| `PostToolUse` | AI tool completed | Validate output; inject violations into context |
| `SessionStart` | Cursor AI session begins | Initialize session tracking |
| `SessionEnd` | Cursor AI session ends | Finalize and log session summary |

---

## MCP Tools

The extension registers the CognitivTrust MCP server in Cursor's MCP configuration (`~/.cursor/mcp.json` or `.vscode/mcp.json`). This gives the AI access to:

| Tool | Purpose |
|------|---------|
| `check_policy` | Check whether a proposed action complies with org policy |
| `get_org_rules` | Retrieve the current governance constitution for the org |
| `report_violation` | Report a policy violation from within an agent session |

---

## Connection Method

The Cursor extension connects to CognitivTrust using an **API key** issued after the user logs in via the extension's auth flow:

1. User installs the extension
2. User signs in via browser OAuth (GitHub, Google, or Azure DevOps)
3. API key is stored in the extension's secure credential store
4. Extension begins intercepting Cursor agent events

---

## Supported Platforms

| Platform | Support |
|----------|---------|
| Cursor on macOS | Full support |
| Cursor on Windows | Full support |
| Cursor on Linux | Full support |

---

## Extension Configuration

The extension connects to three platform URLs:

| Setting | Key | Default |
|---------|-----|---------|
| Backend API URL | `ctrust.backendUrl` | `https://dev-api.cognitivtrust.com` |
| Frontend URL | `ctrust.frontendUrl` | `https://dev-app.cognitivtrust.com` |
| MCP Server URL | `ctrust.mcpUrl` | `https://dev-mcp.cognitivtrust.com` |

These are configurable via **VS Code / Cursor Settings** (search for "CognitivTrust").

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `cursor` |
| **Category** | `ide` |
| **Credential type** | `api_key` |
| **Supports refresh** | Yes |
| **Extension type** | VS Code-compatible (`.vsix`) |

---

## See Also

- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Hook Protocol Testing](../../ide-integration/hook-protocol-testing.md)
