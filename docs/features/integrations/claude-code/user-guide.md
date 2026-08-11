---
title: Claude Code Integration — User Guide
tags: [claude-code, user-guide, governance, hooks, mcp, verdicts, session, ai-coding]
description: Day-to-day guide for developers using CognitivTrust governance with Claude Code CLI.
---

# Claude Code Integration — User Guide

Once the CognitivTrust sidecar is installed and you've signed in, governance is automatic. Every Claude Code session is governed from your first prompt to the last tool call.

---

## What Happens During Your Session

### When You Submit a Prompt

Every prompt you send to Claude Code is evaluated by CognitivTrust before Claude processes it:

1. The `UserPromptSubmit` hook fires
2. CognitivTrust analyzes the prompt against your org's governance constitution
3. One of three things happens:

   | Outcome | What You See |
   |---------|-------------|
   | **Allow** | Prompt passes to Claude as-is |
   | **Warn** | Governance guidance is injected into Claude's context (you see the prompt + guidance) |
   | **Block** | The prompt is prevented; Claude sees the block reason and explains it to you |

### When Claude Writes Files or Runs Commands

Before every tool execution (`Write`, `Bash`, `Edit`, etc.):

- CognitivTrust runs a **PreToolUse check**
- Dangerous patterns → **blocked before execution** (e.g. writing credentials, running destructive commands)
- Safe → tool proceeds normally

After every tool execution:

- CognitivTrust validates the written code for policy violations
- Any violations are injected back into Claude's context for correction

---

## Understanding Governance Notices

When CognitivTrust injects governance guidance into Claude's context, you may see Claude respond with something like:

```
I notice your governance policy requires input validation for all user-supplied parameters. Let me revise the code to include proper validation...
```

Or for a block:

```
I'm unable to proceed with this action because it violates your organization's security policy:

Reason: Hardcoded credentials detected in proposed code
Policy: Secrets must not be embedded in source code
Suggestion: Use environment variables or a secrets manager reference

[Report false positive]
```

---

## MCP Tools in Claude Code

Once installed, you can ask Claude to use CognitivTrust governance tools directly in conversation:

### `check_policy`

```
Use check_policy to verify if adding this npm package is allowed under our policies.
```

### `get_org_rules`

```
Use get_org_rules to tell me what security requirements apply to authentication code.
```

### `report_violation`

```
Use report_violation to log this issue: found a potential SQL injection in db_queries.py.
```

---

## Governance Modes

Your org admin sets one of two enforcement modes:

| Mode | What Happens |
|------|-------------|
| **Monitor** | Everything is logged and analyzed; nothing is blocked. Findings visible in dashboard. |
| **Enforce** | Violations are blocked in real time. Dangerous tool calls never execute. |

Check your mode in the CognitivTrust web app at **Governance → Configuration**.

---

## Session Audit Trail

Every governed Claude Code session is logged to the CognitivTrust dashboard:

1. Log in to the CognitivTrust web app
2. Go to **Governance → Sessions**
3. Sessions are listed with timestamps, user, verdict summary, and event count
4. Click any session to view the full event timeline — every prompt, tool call, and decision

---

## Re-authenticating

If your connection expires or you need to switch to a different CognitivTrust org:

```bash
# Re-run setup — idempotent, safe to repeat
npx cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

This updates the stored credentials without affecting other MCP servers or hooks.

---

## Removing Governance

To temporarily or permanently remove CognitivTrust governance from Claude Code:

```bash
npx cognitivtrust-claude --uninstall
```

This removes only CognitivTrust entries from `~/.claude.json` and `~/.claude/settings.json`. All other hooks and MCP servers are untouched.

!!! warning "After removal"
    Once uninstalled, Claude Code sessions are no longer governed. Activity is not logged. Re-run setup to restore governance.

---

## Switching Environments

To point at a different CognitivTrust environment (e.g. staging → production), re-run setup with the new URLs:

```bash
# Point at production
npx cognitivtrust-claude \
  --backend  https://api.prod.yourdomain.com \
  --mcp      https://mcp.prod.yourdomain.com \
  --frontend https://app.prod.yourdomain.com
```

The command is idempotent — it updates config entries in-place.

---

## Permissions Required

| Action | Required |
|--------|---------|
| Install sidecar | Any developer |
| Sign in and activate governance | Any member |
| View your own session history | Any member |
| View all org sessions | Org Admin or Analyst |
| Change governance mode | Org Admin |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
- [Detailed Installation Guide](../claude-install.md)
- [Governance Constitution Guide](../../governance/constitution-demo.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
