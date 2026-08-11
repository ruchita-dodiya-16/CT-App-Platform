---
title: Governance — Developer Guide
tags: [governance, ai-agent, blocklist, policy-engine, celery, redis, trace, fastapi]
---

# Governance — Developer Guide

## Architecture

The governance system has three distinct components:

| Component | Location | Purpose |
|-----------|----------|---------|
| **Policy analyzer** | `backend/api/v1/routes/governance.py` | REST API: policy CRUD, analyze endpoint, IDE config |
| **AI agent** | `backend/services/governance/` | LLM-based evaluation for `FULL_INTELLIGENCE` events |
| **Admin blocklist** | `backend/services/governance/admin_blocklist.py` | Fast regex check for `BLOCKLIST_ONLY` events |

### Event Classification

Events are classified into two tiers in `services/governance/event_classifier.py`:

```python
FULL_INTELLIGENCE = {
    "beforeSubmitPrompt",
    "UserPromptSubmit",
    "afterFileEdit",
    "PostToolUse",
    "afterAgentResponse",
}

BLOCKLIST_ONLY = {
    "beforeShellExecution",
    "afterShellExecution",
    "beforeMCPExecution",
    "afterMCPExecution",
    "beforeReadFile",
    "stop",
    "Stop",
    "SessionStart",
    "SessionEnd",
}
```

Unknown event types default to `BLOCKLIST_ONLY` for safety.

---

## Request Flow

```
POST /v1/governance/policies/analyze
        │
        ▼
event_classifier.classify(event_type)
        │
        ├─ FULL_INTELLIGENCE
        │       ▼
        │   GovernanceService.run_ai_evaluation()
        │     • Load org governance config (Redis-cached, 60s TTL)
        │     • Load active governance policies
        │     • Invoke AI agent (Anthropic Claude)
        │     • Parse verdict: allow | block | warn
        │     • Run blocklist as secondary check
        │       ▼
        │   Build + persist AgentTrace
        │
        └─ BLOCKLIST_ONLY
                ▼
            AdminBlocklist.check(payload, org_id)
              • Load universal safety patterns (static)
              • Load org admin patterns (Redis-cached, 30s TTL)
              • Regex match — first match wins
                ▼
            Return verdict immediately (no AI call)
            Persist AgentTrace (lightweight)
```

---

## AI Agent Evaluation

The AI agent is invoked via `services/governance/telemetry.py` and `services/threat_model_service.py`.

Evaluation steps:

1. **Load governance config** — `GovernanceConfig` is cached in Redis (60s TTL) to avoid DB lookups on every hook call
2. **Load policies** — active `GovernancePolicies` for the org, including rules and priority
3. **Build prompt** — constructs a structured prompt with: event payload, org policies, project context, and evaluation instructions
4. **Call Claude** — `ANTHROPIC_API_KEY` required; the agent returns a JSON verdict
5. **Parse verdict** — `{ verdict: "allow"|"block"|"warn", violations: [...], guidance: "..." }`
6. **Secondary blocklist check** — even for AI-evaluated events, the blocklist is checked as a hard override
7. **Enforce mode check** — in Monitor mode, a `block` verdict from the AI is downgraded to `warn`

### Fail-Open Behavior

If the AI agent call fails (timeout, API error, network issue):

- **Fail-open** (`fail_open: true`): return `allow` — actions proceed; the failure is logged
- **Fail-closed** (`fail_open: false`): return `block` — stricter safety, but may disrupt workflow

The default is `fail_open: true`. Configure per-org in `GovernanceConfig`.

---

## Admin Blocklist

The `AdminBlocklist` service (`services/governance/admin_blocklist.py`) applies regex patterns from two sources:

| Source | Description | Cache TTL |
|--------|-------------|-----------|
| Universal safety patterns | Hard-coded in `UNIVERSAL_PATTERNS` — always active | None (static) |
| Org admin patterns | Stored in `governance_configs.admin_blocklist` JSON column | 30s (Redis) |

Pattern safety: inputs are validated to prevent catastrophic backtracking. Patterns exceeding 200 characters or containing unsafe lookahead combinations are rejected at save time.

---

## GovernanceConfig Auto-Creation

When a new organization connects, `GovernanceConfig` is automatically created with default settings via a post-connection hook. There is no "bypass" mode — every org has a config object.

```python
# Default config created on org connect
GovernanceConfig(
    org_id=org_id,
    default_mode="monitor",
    fail_open=True,
    masking_enabled=True,
    admin_blocklist=[],
)
```

---

## Trace Persistence

Traces are buffered in Redis for performance, then batch-flushed to PostgreSQL every 60 seconds by the Celery Beat task `flush_governance_traces`.

### Why buffering?

Hook calls happen on every IDE action — writing synchronously to Postgres on every call would add latency to each AI interaction. Redis buffering absorbs the write burst and DB writes happen asynchronously.

### Safety guarantee

The flush operation uses `LRANGE` then `LTRIM` (not `LPOP`) so traces are never lost if the DB commit fails. The list is only trimmed after a successful DB write.

```python
# In governance_tasks.py
traces = redis.lrange("trace_buffer:{org_id}", 0, -1)
# ... write to DB ...
redis.ltrim("trace_buffer:{org_id}", len(traces), -1)  # trim only after success
```

---

## Rate Limiting on Governance Endpoints

The governance analyze endpoint is rate-limited separately from the global default. See [Rate Limiting](../rate-limiting/overview.md) for configuration. Default: 100 req/min per user for governance endpoints.

---

## Database Tables

| Table | Purpose |
|-------|---------|
| `governance_policies` | Policy definitions — name, rules JSON, mode, priority, is_active |
| `agent_traces` | Audit log — event_type, verdict, payload, violations, org_id, created_at |
| `governance_configs` | Per-org governance settings — mode, fail_open, masking, admin_blocklist |

Key indexes:
- `agent_traces(org_id, created_at)` — time-series trace queries
- `governance_policies(org_id, is_active)` — policy loading

---

## Adding a New Governance Policy (Code Level)

Governance policies are stored as structured JSON rules in `governance_policies`. The AI agent interprets these rules in plain language. A rule object has:

```json
{
  "id": "no-secret-logging",
  "name": "No Secret Logging",
  "description": "Do not log API keys, passwords, or tokens to files or stdout",
  "severity": "high",
  "categories": ["secrets", "logging"],
  "examples": [
    "print(api_key)",
    "logger.info(f'token={token}')"
  ]
}
```

Policies are managed via the API — see [Governance API](api.md).

---

## See Also

- [Governance Overview](overview.md)
- [Governance API](api.md)
- [Background Tasks — trace flush schedule](../background-tasks/developer-guide.md)
- [Rate Limiting](../rate-limiting/overview.md)
- [Platform Database Schema](../../platform/database.md)
