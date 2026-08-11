---
title: Governance Overview
tags: [governance, ai-security, policy, audit, blocklist, verdict, trace]
---

# Governance

## What Is This Feature?

Governance is the core security layer of CognitivTrust. It intercepts AI agent actions in real time — before and after code generation — and evaluates them against your organization's security policies. Every action is audited, and violations trigger configurable alerts.

## Why It Exists

AI coding tools can introduce security vulnerabilities, run dangerous shell commands, and violate compliance rules without any human review. Governance provides:

- **Continuous policy enforcement** without disrupting the developer workflow
- **AI-powered evaluation** that understands context and intent, not just pattern matching
- **Hard-stop blocklist** for universally dangerous patterns (destroy commands, injection attempts)
- **Full audit trails** for compliance, SOC 2, and incident investigation

## Key Capabilities

| Capability | Description |
|------------|-------------|
| **Two-tier evaluation** | AI agent for nuanced policy analysis; admin blocklist as emergency kill-switch |
| **Monitor / Enforce modes** | Roll out governance safely — observe first, block later |
| **Real-time traces** | Full audit log of every AI action with verdict and reasoning |
| **Governance dashboard** | Live counters, trend charts, COGS estimates |
| **Notifications** | Violations pushed to Slack and Jira automatically |
| **Fail-open safety** | Configurable behavior when the governance engine is unreachable |

## Two-Tier Model

```
IDE Extension
      │
      ▼
MCP Gateway
      │  POST /hook/analyze
      ▼
Backend API (:8000)
      │  POST /v1/governance/policies/analyze
      ▼
┌──────────────────────────────────────┐
│ FULL_INTELLIGENCE events             │
│  • beforeSubmitPrompt                │
│  • UserPromptSubmit                  │
│  • afterFileEdit                     │
│  • afterAgentResponse                │
│  → LLM agent: intent + rule analysis │
├──────────────────────────────────────┤
│ BLOCKLIST_ONLY events                │
│  • beforeShellExecution              │
│  • beforeMCPExecution                │
│  • beforeReadFile                    │
│  → Fast regex check (universal +     │
│    org-defined patterns)             │
└──────────────────────────────────────┘
      │
      ▼
Response: { verdict: allow | block | warn }
```

## Production Readiness Score (PRS)

PRS complements IDE-time governance with **change- and project-level** readiness scoring backed by the Brain graph. It is optional and controlled by rollout flags.

- [Production Readiness Score (PRS)](production-readiness-score.md) — architecture, APIs, scoring
- [PRS v2 Rollout & Migration](prs-v2-rollout.md) — flags and enablement order
- [Bug fixes & diagnostics](../../bugs/README.md) — migrations, ingest JWT, stale scores

## See Also

- [User Guide — policies, blocklist, traces, alerts](user-guide.md)
- [Developer Guide — engine architecture, AI agent, data flow](developer-guide.md)
- [API Reference — governance endpoints](api.md)
- [Troubleshooting](troubleshooting.md)
- [Integrations — Slack alerts, Jira tickets](../integrations/overview.md)
