---
title: IDE Integration Overview
tags: [ide, cursor, vscode, copilot, claude-code, mcp, hooks, extension]
---

# IDE Integration

## What Is This Feature?

IDE Integration connects your code editors to CognitivTrust's governance layer. A lightweight extension (or setup script for Claude Code) installs security hooks and an MCP server connection — after which every AI agent action in your editor is automatically evaluated against your organization's policies.

## Why It Exists

AI coding tools (Cursor, VS Code + Copilot, Claude Code) operate autonomously — they run shell commands, edit files, call external APIs, and submit prompts. Without integration, none of those actions are visible to your security team. IDE Integration makes every AI action auditable and policy-controllable without changing developer workflows.

## Supported Editors

| Editor | Integration Method |
|--------|-------------------|
| **Cursor** | VS Code-style extension from the Marketplace |
| **VS Code** | Extension from the Marketplace (also covers GitHub Copilot) |
| **GitHub Copilot** | Covered automatically via VS Code extension |
| **Claude Code** | Node.js setup CLI — `npx cognitivtrust-claude` (published on npm) or `node extension/bin/setup-claude.js` from the platform repo |

## Key Capabilities

| Capability | Description |
|------------|-------------|
| **Security hooks** | Run before and after AI agent actions (shell commands, file edits, MCP calls, prompts) |
| **MCP server** | Exposes `check_policy`, `get_org_rules`, `report_violation` tools to the IDE AI agent |
| **Nonce-based auth** | Secure browser→extension token handshake — no manual credential management |
| **Session tracking** | Heartbeat monitoring of active IDE sessions |
| **Auto-refresh** | API keys automatically renewed without re-login |
| **Fail-open** | Hooks allow actions when the backend is unreachable — governance is advisory by default |

## How It Works

```
Developer triggers AI action (shell command, file edit, etc.)
            │
            ▼
IDE Extension runs security hook
            │
            ▼
Hook calls: POST {MCP_GATEWAY}/hook/analyze
            │
            ▼
MCP Gateway forwards to Backend API
            │
            ▼
Governance engine evaluates: allow | block | warn
            │
            ▼
Extension receives verdict
      ┌─────┴─────┐
   allow        block
      │            │
 Action runs   Action prevented
              (developer sees reason)
```

## See Also

- [User Guide — setup per editor](user-guide.md)
- [Developer Guide — MCP gateway, hooks architecture, extension development](developer-guide.md)
- [MCP Security Layer — architecture, tools, configuration](../mcp-security/overview.md)
- [MCP Setup Guide — end-to-end local setup for MCP](mcp-setup.md)
- [Hook protocol testing — Claude Code & Cursor harness](hook-protocol-testing.md)
- [Governance — what hooks evaluate](../governance/overview.md)
- [Troubleshooting](troubleshooting.md)
