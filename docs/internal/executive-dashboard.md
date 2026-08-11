---
title: Executive Dashboard — Metric Formulas
tags: [dashboard, metrics, analytics, cogs, formulas, executive]
---

# Executive Dashboard — Metric Formulas

This document defines the metric formulas used in the executive governance dashboard.

> **Note**: These formulas are derived from aggregated `agent_traces` data. Counters are rolled up every 15 minutes by the `aggregate_telemetry` Celery Beat task.

---

## Event Counts

| Metric | Formula | Source |
|--------|---------|--------|
| Total events | `COUNT(agent_traces) WHERE org_id = ? AND created_at BETWEEN ?` | `agent_traces` |
| Allow count | `COUNT(*) WHERE verdict = 'allow'` | `agent_traces` |
| Block count | `COUNT(*) WHERE verdict = 'block'` | `agent_traces` |
| Warn count | `COUNT(*) WHERE verdict = 'warn'` | `agent_traces` |
| Block rate | `block_count / total_events` | Derived |
| Warn rate | `warn_count / total_events` | Derived |

---

## COGS Estimate (AI API Cost)

The COGS estimate approximates Anthropic API costs based on token usage:

```
COGS_USD ≈ (total_input_tokens × $3.00 / 1,000,000)
         + (total_output_tokens × $15.00 / 1,000,000)
```

Token counts are stored in `agent_traces.metadata.input_tokens` and `metadata.output_tokens`.

These rates correspond to Claude 3.5 Sonnet pricing. Update if the model changes.

---

## Top Event Types

```sql
SELECT event_type, COUNT(*) as count
FROM agent_traces
WHERE org_id = :org_id AND created_at > NOW() - INTERVAL :period
GROUP BY event_type
ORDER BY count DESC
LIMIT 10
```

---

## Active Users (by governance activity)

```sql
SELECT COUNT(DISTINCT user_id) as active_users
FROM agent_traces
WHERE org_id = :org_id AND created_at > NOW() - INTERVAL :period
```

---

## Trend Data

Time-bucketed event counts for the trend chart:

```sql
SELECT
  date_trunc('hour', created_at) as bucket,
  verdict,
  COUNT(*) as count
FROM agent_traces
WHERE org_id = :org_id AND created_at > NOW() - INTERVAL :period
GROUP BY bucket, verdict
ORDER BY bucket
```

---

## Cache Layer

Real-time counters are stored in Redis keys:

```
governance:counters:{org_id}:allow    → integer
governance:counters:{org_id}:block    → integer
governance:counters:{org_id}:warn     → integer
```

These are incremented on each trace write and read by the dashboard for the live counter display. They are reset on each 15-minute aggregation cycle.

---

## See Also

- [Governance Developer Guide](../features/governance/developer-guide.md)
- [Background Tasks — aggregation schedule](../features/background-tasks/developer-guide.md)
