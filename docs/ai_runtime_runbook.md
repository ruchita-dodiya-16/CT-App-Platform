# AI Runtime Runbook

> Operational guide for the CognitivTrust provider-agnostic AI runtime.
> See also: `docs/agent_migration_litellm_langgraph_plan.md` for architecture context.

---

## Quick Reference

| Component | Location | Purpose |
|-----------|----------|---------|
| LLM Router | `backend/ai_runtime/llm_router.py` | Central entry point for all LLM calls (chat, structured, embed, stream) |
| Agent Runtime | `backend/ai_runtime/agent_runtime.py` | Provider-neutral agent orchestration |
| LangGraph Runtime | `backend/ai_runtime/langgraph_runtime.py` | LangGraph implementation |
| Model Profiles | `config/llm_profiles.yaml` | **Canonical** YAML-based model alias config (sole copy) |
| LiteLLM Proxy Config | `backend/brain/infra/litellm/litellm_config.yaml` | Provider credentials + routing |
| Audit Table | `llm_call_audit_logs` (DB) | Every LLM call persisted — all paths, all request types |
| Startup Validation | `ai_runtime.config.validate_at_startup()` | Called in FastAPI lifespan + Celery worker init |

---

## Architecture Overview

```
Business Logic (orchestrators, analyzers, SDK runners)
    │
    ▼
ai_runtime.llm_router  ─────────────────────────────────────────────────────►  Audit DB
    │                                                                           (llm_call_audit_logs)
    ▼
LiteLLM SDK  ──►  LiteLLM Proxy (Brain service)
                      │
                      ├──► Anthropic Claude
                      ├──► OpenAI GPT-4o
                      ├──► Google Gemini
                      ├──► Azure OpenAI
                      └──► Custom / vLLM endpoints
```

All LLM calls go through a **single choke point**: `llm_router.py`. No production module may import `anthropic`, `openai`, `google.generativeai`, or `claude_agent_sdk` directly (enforced by `test_static_guard.py`).

> **Migration complete (May 2026):** Claude Agent SDK is fully removed from all production runtime paths. All agents use LiteLLM + LangGraph internally. Audit logging covers every request type and path — including errors, timeouts, fallbacks, streaming, and embeddings. See `docs/agent_migration_gap_closure_report.md` for details.

---

## Switching Model Providers

### Option 1: Change profile at runtime

Set the environment variable before starting the backend:

```bash
LLM_PROFILE_ID=openai uvicorn main:app --host 0.0.0.0
```

Available profiles: `default`, `local_dev`, `openai`, `azure_openai`, `local_customer`, `test`.

### Option 2: Add a new profile

Edit `config/llm_profiles.yaml`:

```yaml
profiles:
  my_custom_profile:
    routing_mode: litellm_proxy
    litellm_base_url: ${LITELLM_BASE_URL}
    aliases:
      agent_reasoner:
        model: my-custom-model-name
        temperature: 0.2
        max_tokens: 8192
        timeout_seconds: 120
        supports_tools: true
        supports_json: true
        allow_fallback: true
      # ... add all required aliases
```

Then restart with `LLM_PROFILE_ID=my_custom_profile`.

### Option 3: Add a new provider model to the proxy

Edit `backend/brain/infra/litellm/litellm_config.yaml`:

```yaml
- model_name: platform-agent-reasoner-new-provider
  litellm_params:
    model: new-provider/model-name
    api_key: os.environ/NEW_PROVIDER_API_KEY
    timeout: 120
```

Then update the default profile in `llm_profiles.yaml` to point `agent_reasoner.model` at `platform-agent-reasoner-new-provider`.

---

## Adding a New Platform Alias

1. Add the alias to all profiles in `config/llm_profiles.yaml` under each profile's `aliases:` section.
2. If the alias requires a new model entry in the proxy, add it to `backend/brain/infra/litellm/litellm_config.yaml`.
3. Update the `test_llm_profiles_yaml_exists` test in `tests/ai_runtime/test_static_guard.py` if it's a core alias.

---

## Adding a New Tool

1. Create the tool function in the appropriate module (e.g., `backend/ai_runtime/tools/my_tools.py`):

```python
from ai_runtime.tool_contracts import ToolDefinition, global_registry

async def my_new_tool(args: dict) -> dict:
    # ... implementation
    return {"result": "..."}

global_registry.register(ToolDefinition(
    name="my_new_tool",
    description="Does something useful",
    parameters={"input": str},
    function=my_new_tool,
    mcp_aliases=["mcp__myns__my_new_tool"],
))
```

2. Import the module in `backend/ai_runtime/tools/__init__.py` to trigger registration.
3. Reference the tool by name in `AgentRequest.tools` or `AgentSpec.tools`.

---

## Monitoring & Observability

### LiteLLM Proxy Dashboard
- URL: `$LITELLM_BASE_URL/ui` (requires `LITELLM_MASTER_KEY`)
- Shows per-model spend, latency, error rates

### Audit Logs (PostgreSQL)
```sql
-- Last 100 LLM calls for a project
SELECT call_id, alias, model, status, input_tokens, output_tokens, latency_ms, called_at
FROM llm_call_audit_logs
WHERE project_id = $1
ORDER BY called_at DESC
LIMIT 100;

-- Error rate by alias (last 24h)
SELECT alias, COUNT(*) FILTER (WHERE status = 'error') AS errors, COUNT(*) AS total
FROM llm_call_audit_logs
WHERE called_at > NOW() - INTERVAL '24 hours'
GROUP BY alias;

-- High latency calls
SELECT call_id, alias, model, latency_ms, purpose
FROM llm_call_audit_logs
WHERE latency_ms > 30000
ORDER BY latency_ms DESC
LIMIT 20;
```

### LangSmith Traces
- Set `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT` in environment.
- Traces are automatically sent for all agent runs when the env vars are present.
- LangSmith is optional — absence of the env vars disables tracing silently.

### OpenTelemetry
- Traces emitted via `ai_runtime.telemetry.create_span()`.
- Spans are named: `llm_router.chat`, `agent_runtime.run`, `tool.{tool_name}`.
- Configure OTEL exporter via `OTEL_EXPORTER_OTLP_ENDPOINT` (standard env var).

---

## Troubleshooting

### "AIRuntimeConfigError: Unknown alias"
The alias in `AgentRequest.model_alias` or `llm_router.chat(alias=...)` doesn't exist in the active profile.

**Fix**: Add the alias to `config/llm_profiles.yaml` for the active `LLM_PROFILE_ID`.

### "LLMRoutingError: All retries exhausted"
The LiteLLM proxy or provider returned errors for all retry attempts.

**Check**:
1. LiteLLM proxy health: `curl $LITELLM_BASE_URL/health`
2. Provider API key validity in proxy config
3. Rate limits / quota in LiteLLM dashboard
4. `llm_call_audit_logs` for detailed error messages

### "LangGraph recursion limit exceeded"
The agent exceeded `max_iterations` (default: 15 in `langgraph_runtime.py`).

**Fix**: Increase `max_iterations` in `AgentRequest` or improve tool outputs to prevent infinite loops.

### Audit logs not persisting
Check `llm_call_audit_logs` table exists (run Alembic: `alembic upgrade head`).
Audit failures are logged but never re-raised — check application logs for `audit_record write failed`.

---

## Rollback Procedure

If a production incident requires rolling back to a different model:

1. **Immediate**: Set `LLM_PROFILE_ID=openai` (or any working profile) in the deployment environment and restart.
2. **Provider-level**: Update `litellm_config.yaml` to point `platform-agent-reasoner` at a working provider model and restart the Brain LiteLLM proxy.
3. **Full rollback**: If the `ai_runtime` package itself is broken, revert the Git commit introducing the change. The `claude_agent_sdk` dependency has been removed — do not attempt to re-add it.

---

## Project Analysis — Recommended Env Presets

### High-accuracy low-cost (production default)

Uses Anthropic Sonnet for all reasoning stages and Haiku for safe/cheap stages.
Phase 3 coverage expansion is disabled to control cost.

```bash
LLM_PROFILE_ID=default
PROJECT_ANALYSIS_FULL_MODE=true
PROJECT_ANALYSIS_PARITY_MODE=0
SUBAGENT_INHERIT_PARENT_CONTEXT=true
THREAT_MODELER_PHASE_3=off
MAX_FINDINGS_PARITY_OVERRIDE=1000
MANIFEST_SEMANTIC_LLM=off
FP_MEMORY_ENABLED=off
AI_RUNTIME_ORCHESTRATOR=langgraph
```

To upgrade all Haiku specialists to Sonnet for maximum accuracy (increases cost):
```bash
THREAT_SPECIALIST_MODEL_OVERRIDES=runtime_exposure=agent_reasoner,state_machine=agent_reasoner,ai_surface=agent_reasoner,integrity_boundary=agent_reasoner
```

### Parity benchmark (compare vs old Claude Agent SDK baseline)

```bash
LLM_PROFILE_ID=default
PROJECT_ANALYSIS_PARITY_MODE=1
SUBAGENT_INHERIT_PARENT_CONTEXT=false
MANIFEST_SEMANTIC_LLM=off
FP_MEMORY_ENABLED=off
THREAT_MODELER_PHASE_3=off
MAX_FINDINGS_PARITY_OVERRIDE=1000
AI_RUNTIME_ORCHESTRATOR=langgraph
```

### Local dev without LiteLLM proxy

```bash
LLM_PROFILE_ID=local_dev
ANTHROPIC_API_KEY=sk-ant-...
# temperatures match production (1.0 for agent_reasoner + verifier)
```

---

## Project Analysis — Stage Cost Queries

```sql
-- Cost breakdown per stage for a specific project (last 7 days)
SELECT
  pipeline_stage,
  model_alias,
  resolved_model,
  COUNT(*) AS calls,
  SUM(input_tokens)  AS total_input_tokens,
  SUM(output_tokens) AS total_output_tokens,
  SUM(estimated_cost_usd) AS total_cost_usd
FROM llm_call_audit_logs
WHERE feature_name = 'project_analysis'
  AND project_id = $1
  AND called_at > NOW() - INTERVAL '7 days'
GROUP BY pipeline_stage, model_alias, resolved_model
ORDER BY total_cost_usd DESC;

-- Total run cost (all stages) for a project
SELECT SUM(estimated_cost_usd) AS run_cost_usd
FROM llm_call_audit_logs
WHERE feature_name = 'project_analysis'
  AND project_id = $1
  AND called_at BETWEEN $run_start AND $run_end;
```

---

## Environment Variables Reference

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `LLM_PROFILE_ID` | No | `default` | Active LLM profile from `llm_profiles.yaml` |
| `LITELLM_BASE_URL` | Yes (default profile) | — | LiteLLM proxy URL |
| `ANTHROPIC_API_KEY` | Yes (local_dev) | — | Anthropic API key (proxy holds this in prod) |
| `OPENAI_API_KEY` | No | — | OpenAI API key (proxy holds in prod) |
| `GEMINI_API_KEY` | No | — | Google Gemini API key (for vision) |
| `VOYAGE_API_KEY` | No | — | Voyage AI key for embeddings |
| `LANGSMITH_API_KEY` | No | — | Enables LangSmith tracing (optional) |
| `LANGSMITH_PROJECT` | No | `cognitivtrust-platform` | LangSmith project name |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | No | — | OpenTelemetry collector endpoint |
| `PROJECT_ANALYSIS_FULL_MODE` | No | `false` | Use full-mode timeouts (25 min threat, 10 min verifier) |
| `PROJECT_ANALYSIS_PARITY_MODE` | No | `0` | `1` = 5-specialist mode for SDK parity benchmarks |
| `THREAT_MODELER_PHASE_3` | No | `off` | `on`/`auto`/`off` — coverage gap analysis pass |
| `THREAT_SPECIALIST_MODEL_OVERRIDES` | No | — | Per-specialist alias overrides, e.g. `runtime_exposure=agent_reasoner` |
| `MAX_FINDINGS_PARITY_OVERRIDE` | No | `60` | Max findings passed to verifier; `1000` for SDK parity |
| `FP_MEMORY_ENABLED` | No | `off` | Filter previously dismissed findings before verification |
| `MANIFEST_SEMANTIC_LLM` | No | `off` | LLM-assisted manifest enrichment (increases cost) |
