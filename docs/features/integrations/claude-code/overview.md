---
title: Claude Code Integration — Overview & Features
tags: [claude-code, claude, anthropic, ide, hooks, governance, mcp, cli, npm]
description: What the Claude Code integration does, its capabilities, and how governance hooks work.
---

# Claude Code Integration

## What Does This Integration Do?

The Claude Code integration connects CognitivTrust to [Claude Code](https://docs.anthropic.com/en/docs/claude-code) — Anthropic's AI coding CLI — via a **Node.js sidecar** installed by the `cognitivtrust-claude` npm package. Once installed, CognitivTrust intercepts every AI action in Claude Code and applies your organization's governance policies in real time.

**No IDE extension needed.** A single setup command wires governance hooks and MCP tools directly into `~/.claude/settings.json` and `~/.claude.json`. Every Claude session is protected from that point on.

---

## How It Works

The sidecar installs **hook handlers** that intercept Claude Code's agent event lifecycle:

```
Developer types a prompt in Claude Code
          │
          ▼
[UserPromptSubmit hook fires]
  → node ~/.../hook.js → POST /v1/governance/policies/analyze
  → verdict: allow / warn / block
  → governance guidance injected as systemMessage
          │
          ▼
Claude AI sees your prompt + governance context
          │
          ▼
Claude uses a tool (Write, Bash, Edit, etc.)
          │
          ▼
[PreToolUse hook — BEFORE execution]
  → Evaluate tool call against policy
  → Dangerous? → blocked before it runs
          │
          ▼
Tool runs (file write, bash command, etc.)
          │
          ▼
[PostToolUse hook — AFTER execution]
  → Validates written code for violations
  → Findings injected into Claude's context
          │
          ▼
[Stop / SessionEnd hook]
  → Session summary logged to dashboard
```

---

## Hook Events

| Hook | Trigger | Action |
|------|---------|--------|
| `UserPromptSubmit` | Developer submits a prompt | Evaluate and optionally block/guide |
| `PreToolUse` | Claude is about to execute a tool | Block dangerous calls before execution |
| `PostToolUse` | Claude tool completed | Validate output; inject violations into context |
| `SessionStart` | Claude session begins | Initialize session tracking |
| `Stop` / `SessionEnd` | Claude session ends | Log session summary |

---

## What Gets Installed

The `cognitivtrust-claude` setup command writes two config files:

| File | What's Written |
|------|---------------|
| `~/.claude.json` | CognitivTrust MCP server entry (`check_policy`, `get_org_rules`, `report_violation`) |
| `~/.claude/settings.json` | Hook entries for all governed lifecycle events |

---

## MCP Tools

The sidecar registers the CognitivTrust MCP server so Claude can call governance tools directly in conversation:

| Tool | Purpose |
|------|---------|
| `check_policy` | Check whether a proposed action complies with org policy |
| `get_org_rules` | Retrieve the current governance constitution for the org |
| `report_violation` | Report a policy violation from within a session |

---

## Connection Method

Claude Code connects to CognitivTrust using an **API key** issued after the developer signs in via browser OAuth:

1. Developer runs the setup command
2. A browser window opens for OAuth login (GitHub, Google, or Azure DevOps SSO)
3. API key is written to `~/.claude/settings.json` as part of the hook configuration
4. All Claude sessions are governed from that point forward

---

## Supported Platforms

| Platform | Support |
|----------|---------|
| macOS | Full support |
| Linux | Full support |
| Windows | Full support |
| Headless / remote machines | Supported (copy-paste login URL printed to terminal) |

---

## Plugin Metadata

| Field | Value |
|---|---|
| **Plugin ID** | `claude_code` |
| **Category** | `ide` |
| **Credential type** | `api_key` |
| **Supports refresh** | No — API keys do not expire |
| **Setup command** | `npx @cognitivtrust/cognitivtrust-claude` |

!!! note "Two separate packages"
    - **VS Code / Cursor extension** (`.vsix`) — for Cursor IDE governance
    - **Claude Code CLI** (`cognitivtrust-claude` npm) — for Claude Code CLI governance

    These are separate packages. Installing one does not install the other.

---

## See Also

- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Troubleshooting](troubleshooting.md)
- [Claude Code Installation Guide (detailed)](../claude-install.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Hook Protocol Testing](../../ide-integration/hook-protocol-testing.md)
