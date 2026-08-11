---
title: Cursor Integration — User Guide
tags: [cursor, user-guide, governance, hooks, mcp, verdicts, session, ai-coding]
description: Day-to-day guide for developers using CognitivTrust governance with Cursor IDE.
---

# Cursor Integration — User Guide

Once the CognitivTrust extension is installed and authenticated, governance is automatic. This guide explains what happens during your coding sessions and how to interact with the governance system.

---

## What Happens During Your Session

### When You Submit a Prompt

Every prompt you send to Cursor's AI is evaluated by CognitivTrust before the AI processes it:

1. CognitivTrust analyzes the prompt against your org's governance constitution
2. One of three things happens:
   - **Allow** — the prompt is passed to the AI as-is
   - **Warn** — governance guidance is injected alongside your prompt, informing the AI of policy constraints
   - **Block** — the prompt is prevented from reaching the AI, with an explanation of the policy violation

If your prompt is blocked, you'll see a message in the Cursor chat panel explaining why, along with suggestions for how to rephrase it compliantly.

### When the AI Writes Files or Runs Commands

Before every tool execution (file write, bash command, etc.), CognitivTrust runs a **pre-tool check**:

- **Dangerous patterns detected?** → blocked before execution
- **Policy-compliant?** → tool proceeds normally

After every tool execution, CognitivTrust validates the output:

- Hardcoded secrets → flagged
- Insecure code patterns → flagged and injected back into the AI's context for correction

---

## The Status Bar Indicator

The CognitivTrust status bar item (bottom of Cursor) shows your connection status:

| Status | Meaning |
|--------|---------|
| 🟢 `CognitivTrust: Active` | Governance hooks running; connected to backend |
| 🟡 `CognitivTrust: Warning` | Connected but governance is in monitor-only mode |
| 🔴 `CognitivTrust: Disconnected` | Not connected — hooks inactive |

Click the status bar item to open the governance panel or sign in.

---

## Understanding Governance Verdicts

### In Cursor Chat

Governance guidance appears as **system-level context** injected before AI responses:

```
[CognitivTrust Governance]
⚠️ Policy notice: This action touches authentication code.
Your org's constitution requires security review for auth changes.
Guidance: Add input validation for all user-supplied parameters.
```

The AI sees this context and adjusts its responses accordingly.

### In the Dashboard

All AI session activity is logged to the CognitivTrust dashboard at **Governance → Sessions**. Each session shows:

- Start/end times
- Prompts evaluated
- Tool calls (allowed and blocked)
- Policy violations found
- Verdict summary

---

## MCP Tools in Cursor

When MCP is configured, you can use CognitivTrust tools directly in Cursor AI conversations:

### `check_policy`

Ask the AI to check whether a proposed action complies with policy:
```
Use check_policy to verify if adding this third-party library is allowed.
```

### `get_org_rules`

Ask the AI to retrieve your org's current governance rules:
```
Use get_org_rules to tell me what authentication requirements apply.
```

### `report_violation`

Ask the AI to explicitly report a violation it found:
```
Use report_violation to log this hardcoded password issue.
```

---

## Governance Modes

Your org admin configures one of two enforcement modes:

| Mode | Behavior |
|------|---------|
| **Monitor** | All prompts and tool calls are logged and analyzed, but nothing is blocked. Findings are visible in the dashboard. |
| **Enforce** | Violations are blocked in real time. Dangerous tool calls never execute. |

Check your current mode in **Settings → Governance → Configuration** in the web dashboard.

---

## Working with Blocks

If a prompt or tool call is blocked:

1. Read the block reason shown in Cursor chat
2. Revise your approach to comply with the policy
3. If you believe the block is a false positive, use the **Report** link to flag it for admin review

Example block message:
```
🚨 CognitivTrust: Action blocked
Reason: Direct database credential handling detected in prompt.
Policy: Credentials must not be processed in AI prompts.
Suggestion: Use environment variables or a secrets manager reference instead.
[Report false positive]
```

---

## Session Audit Trail

Every CognitivTrust-governed Cursor session is logged. To view your history:

1. Go to **Governance → Sessions** in the CognitivTrust dashboard
2. Filter by date, user, or verdict
3. Click any session to see the full event timeline

---

## Signing Out

To disconnect CognitivTrust from Cursor:

1. Click the status bar item
2. Select **Sign Out**
3. Governance hooks remain installed but inactive until you sign back in

To fully remove governance hooks: use **CognitivTrust: Uninstall and Remove Hooks** from the Command Palette.

---

## Permissions Required

| Action | Required |
|--------|---------|
| Install extension | Any user |
| Sign in and activate governance | Any member |
| View your own session history | Any member |
| View all org sessions | Org Admin or Analyst |
| Change governance mode | Org Admin |
| Manage extension settings | Local (per-user) |

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [Troubleshooting](troubleshooting.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Governance Constitution Guide](../../governance/constitution-demo.md)
