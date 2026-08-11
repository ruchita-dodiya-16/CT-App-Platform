# AI Runtime Observability

> How traces, metrics, and logs flow from the AI runtime to your observability stack.

---

## Observability Stack

| Layer | Tool | What It Captures |
|-------|------|-----------------|
| **Traces** | OpenTelemetry → Logfire / Grafana | Span per LLM call, agent run, tool execution |
| **Agent Traces** | LangSmith | Full LangGraph execution trees with input/output |
| **Audit Logs** | PostgreSQL `llm_call_audit_logs` | Every LLM call: model, tokens, latency, cost |
| **Errors** | Sentry | Exceptions in llm_router, agent_runtime, tools |
| **Metrics** | Prometheus / Logfire | Token usage, latency distributions, error rates |
| **LiteLLM** | Langfuse (via LiteLLM proxy) | Provider-level request logs |

---

## OpenTelemetry Spans

The `ai_runtime.telemetry` module emits the following spans:

| Span Name | Attributes | Notes |
|-----------|-----------|-------|
| `llm_router.chat` | `alias`, `model`, `feature_name`, `agent_key`, `input_tokens`, `output_tokens` | One per LLM call |
| `llm_router.embed` | `alias`, `model`, `input_count` | Embedding calls |
| `agent_runtime.run` | `agent_key`, `request_id`, `iterations` | Full agent execution |
| `tool.{tool_name}` | `tool_name`, `success` | Per tool invocation |

### Configuring OTEL

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
OTEL_SERVICE_NAME=cognitivtrust-backend
```

The platform uses Logfire with `opentelemetry-sdk` under the hood. All spans are automatically propagated via W3C TraceContext.

---

## Audit Record Correlation IDs

Every `LLMCallAuditRecord` now carries four correlation IDs that link the audit record to external observability systems:

| Field | Source | Notes |
|-------|--------|-------|
| `call_id` | UUID generated per request | Always present; primary audit key |
| `trace_id` | OTEL `get_current_trace_ids()` | W3C trace context; empty string if OTEL not configured |
| `span_id` | OTEL `get_current_trace_ids()` | Span within the trace |
| `langsmith_run_id` | `get_langsmith_run_id()` | LangSmith run UUID; `None` if LangSmith not configured |
| `litellm_request_id` | LiteLLM response `_hidden_params.get("id")` | Provider-level request ID |

These IDs are populated on **all** audit paths — success, failure, timeout, fallback, streaming, and embedding.

---

## LangSmith Agent Traces

LangSmith traces capture the full LangGraph execution graph: each node, tool call, LLM prompt+response, and sub-agent delegation.

### Setup

```bash
LANGSMITH_API_KEY=ls__...
LANGSMITH_PROJECT=cognitivtrust-platform   # optional, defaults to this
```

When these vars are set, every `agent_runtime.run()` call automatically sends a trace to LangSmith.

### Trace Anatomy

```
agent_runtime.run (project_analysis / architecture)
  ├── LangGraph: llm_node (agent_reasoner)
  │     ├── System prompt
  │     └── User prompt
  ├── LangGraph: tool_node (save_analysis_artifact)
  │     └── Tool result
  ├── LangGraph: llm_node (agent_reasoner) [after tool]
  └── Final response
```

### Linking Traces

Traces are linked cross-system via:
- `langsmith_run_id` stored in `llm_call_audit_logs`
- OTEL `trace_id` in all spans
- `X-Trace-Id` response header in API calls

---

## Audit Log Schema

Table: `llm_call_audit_logs`

| Column | Type | Description |
|--------|------|-------------|
| `call_id` | uuid | Unique ID for this LLM call |
| `trace_id` | text | OTEL trace ID |
| `langsmith_run_id` | text | LangSmith run ID |
| `feature_name` | text | Which platform feature made the call |
| `agent_key` | text | Which agent instance |
| `pipeline_stage` | text | Which stage of the pipeline |
| `purpose` | text | Human-readable description |
| `org_id` | int | Organization |
| `project_id` | int | Project (if applicable) |
| `alias` | text | The platform alias used |
| `model` | text | Resolved provider model name |
| `routing_mode` | text | `litellm_proxy` / `litellm_direct` |
| `status` | text | `success` / `error` / `timeout` |
| `input_tokens` | int | Prompt token count |
| `output_tokens` | int | Completion token count |
| `cost_usd` | numeric | Estimated cost (from LiteLLM) |
| `latency_ms` | float | End-to-end latency |
| `error_type` | text | Error class if `status=error` |
| `error_message` | text | Redacted error message |
| `called_at` | timestamptz | When the call was made |

### Key Queries

```sql
-- Per-alias usage summary (last 7 days)
SELECT
    alias,
    COUNT(*) AS calls,
    SUM(input_tokens) AS total_input_tokens,
    SUM(output_tokens) AS total_output_tokens,
    SUM(cost_usd) AS total_cost_usd,
    AVG(latency_ms) AS avg_latency_ms,
    COUNT(*) FILTER (WHERE status = 'error') AS errors
FROM llm_call_audit_logs
WHERE called_at > NOW() - INTERVAL '7 days'
GROUP BY alias
ORDER BY total_cost_usd DESC;

-- Calls for a specific project
SELECT call_id, alias, model, status, latency_ms, called_at
FROM llm_call_audit_logs
WHERE project_id = $1
ORDER BY called_at DESC;

-- Slow calls
SELECT call_id, alias, agent_key, pipeline_stage, latency_ms
FROM llm_call_audit_logs
WHERE latency_ms > 30000
ORDER BY latency_ms DESC LIMIT 20;
```

---

## Privacy & Redaction

The audit system supports per-call privacy settings via `LLMCallMetadata.privacy_mode`.

When `privacy_mode=True`:
- `prompt_preview` is SHA-256 hashed (not stored in plaintext)
- Sensitive fields in error messages are redacted by `ai_runtime.secrets`
- The full prompt is never written to `llm_call_audit_logs`

This is automatically set for calls involving customer data classified as PII.

---

## Alerting Recommendations

| Alert | Query / Condition | Severity |
|-------|------------------|---------|
| High error rate | `errors / total > 0.05` for any alias in last 5 min | Warning |
| P99 latency > 60s | `PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY latency_ms) > 60000` | Warning |
| Zero calls in 30 min (during business hours) | `COUNT(*) = 0 WHERE called_at > NOW() - INTERVAL '30 min'` | Critical |
| Cost spike | `SUM(cost_usd) > budget_threshold` in last hour | Warning |
| Audit write failures | Application log: `audit_record write failed` | Warning |
