---
title: Governance — User Guide
tags: [governance, policy, blocklist, trace, verdict, monitor, enforce, alerts, dashboard]
---

# Governance — User Guide

## How Governance Works

CognitivTrust evaluates AI actions through two complementary layers:

### 1. AI Intelligence (Primary)

An LLM-powered agent is the primary reasoning layer. It understands context, intent, and organizational rules — not just pattern matching. The agent operates on two types of events:

- **Prompt submission** (`beforeSubmitPrompt`, `UserPromptSubmit`) — analyzes user intent and loads org and project rules before code is generated
- **Code generation** (`afterFileEdit`, `PostToolUse`) — evaluates generated code and diffs against your rules, surfacing violations and suggestions

### 2. Admin Blocklist (Emergency Override)

The blocklist is a lightweight kill-switch for hard-forbidden patterns. It applies to **all events** — including shell commands, MCP tool calls, and file reads — where speed matters more than nuanced reasoning.

| Event tier | Examples | Evaluation |
|---|---|---|
| **Prompt / code** | `beforeSubmitPrompt`, `afterFileEdit` | AI intelligence + blocklist |
| **Shell / MCP / file** | `beforeShellExecution`, `beforeMCPExecution`, `beforeReadFile` | Blocklist only |

The blocklist checks two pattern sources:

- **Universal safety patterns** — always active, blocking destructive commands like `rm -rf /` and fork bombs
- **Organization patterns** — defined by admins in **Governance → Settings**

---

## Monitor vs. Enforce Mode

| Mode | Behavior |
|------|----------|
| **Monitor** | Logs actions and AI-detected issues. Nothing is blocked (except explicit blocklist matches). Use this when rolling out governance to observe its impact. |
| **Enforce** | Actively blocks actions that violate rules. AI agents receive a `block` verdict and the action is prevented. Blocklist matches always block regardless of mode. |

**Recommendation**: Start in Monitor mode. Review traces for a few days, then switch to Enforce once you're confident in the results.

To change modes:

1. Navigate to **Governance → Settings**
2. Set **Default mode** to Monitor or Enforce
3. Click **Save**

---

## Configuring the Admin Blocklist

Admins can manage blocklist patterns at **Governance → Settings → Admin Blocklist**.

To add a pattern:

1. Click **Add Pattern**
2. Enter a regex pattern (e.g. `curl.*\|.*sh`)
3. Optionally add a message explaining why it's blocked
4. Click **Save**

Patterns apply organization-wide. They are validated for safety (length limits, catastrophic backtracking prevention).

Example patterns:

```json
[
  "rm\\s+-rf",
  "curl.*\\|.*sh",
  { "pattern": "eval\\(", "message": "eval() is prohibited by security policy" },
  "DROP TABLE",
  "base64.*\\|.*sh"
]
```

---

## Viewing Audit Traces

Every AI action evaluated by governance is recorded as a **trace**.

1. Navigate to **Governance → Traces**
2. Use filters to narrow down:
   - **Event type** — action category
   - **Verdict** — `allow`, `block`, or `warn`
   - **Agent name** — which AI tool triggered the action
   - **Repository** — which repo the action occurred in
   - **Branch** — which branch
   - **User** — which developer's session
3. Click any trace row to expand the full detail

### What each trace shows

| Field | Description |
|-------|-------------|
| Timestamp | When the event occurred |
| Event type | Hook event name (e.g. `beforeShellExecution`) |
| Agent name | The AI tool (e.g. Cursor, Claude Code) |
| Verdict | `allow`, `block`, or `warn` |
| AI analysis | Intent summary, guidance, violations, suggestions |
| Blocklist matches | Any matched patterns (if applicable) |
| Payload | Masked event payload |

---

## Understanding Verdicts

| Verdict | Meaning |
|---------|---------|
| **Allow** | No issues detected. The action proceeded normally. |
| **Warn** | The AI agent detected potential issues. The action proceeded, but findings are logged. |
| **Block** | A blocklist pattern matched, or enforce-mode policy was violated. The action was prevented. |

---

## Governance Dashboard

Navigate to **Governance → Dashboard** to see:

- Live counters of allow / block / warn verdicts
- Recent traces
- Trend charts over a selected period
- COGS (estimated AI API cost) for the period

---

## Notifications and Alerts

When violations are detected, CognitivTrust alerts your connected tools:

| Channel | What triggers it | Setup |
|---------|-----------------|-------|
| **Slack** | Any governance violation | [Connect Slack](../integrations/user-guide.md#slack) |
| **Jira** | High-severity violations (auto-creates a ticket) | [Connect Jira](../integrations/user-guide.md#jira) |

Notifications are sent in real time and include: severity, rule name, user, repository, and a link to the trace.

---

## Governance Settings Reference

| Setting | Description | Default |
|---------|-------------|---------|
| **Default mode** | Monitor or Enforce | Monitor |
| **Fail-open** | Allow actions when governance is unreachable | `true` (recommended) |
| **Privacy masking** | Mask sensitive data in trace payloads | `true` |
| **Admin blocklist** | Org-specific regex patterns to always block | `[]` |

---

## See Also

- [Governance Overview](overview.md)
- [Governance API](api.md)
- [Integrations — Slack and Jira for alerts](../integrations/user-guide.md)
- [Troubleshooting](troubleshooting.md)
