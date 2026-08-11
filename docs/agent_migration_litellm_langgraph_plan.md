# Claude Agent SDK → Provider-Agnostic AI Runtime: Migration Plan

**Status:** Implementation in progress
**Created:** 2026-05-21
**Authors:** Platform Engineering

---

## 1. Executive Summary

CognitivTrust currently depends on `claude-agent-sdk==0.1.10` for all backend agent
orchestration (project analysis, PR analysis, policy intelligence, SCA intelligence,
AutoFix reasoning) and on direct `anthropic` / `google.generativeai` SDKs in the
Context Pack Builder.

This migration:

- Replaces **Claude Agent SDK** with **LangGraph** for agent orchestration.
- Replaces **all direct vendor SDK calls** with a central **LiteLLM router** that routes
  through the existing **LiteLLM proxy** (already used by Brain).
- Introduces `backend/ai_runtime/` — the single internal package governing all LLM and
  agent execution.
- Adds **enterprise audit logging**, **LangSmith observability**, and **YAML-based model
  profiles** supporting any LiteLLM-compatible provider.

Existing product behavior (artifacts, schemas, APIs, Celery tasks, prompts) is
**preserved unchanged**.

---

## 2. Current State Inventory

### 2.1 Claude Agent SDK Imports (17 files)

| File | SDK Features Used | Criticality |
|------|-------------------|-------------|
| `backend/project_analysis/meta_orchestrator_agent.py` | `ClaudeAgentOptions`, `ClaudeSDKClient`, `create_sdk_mcp_server` | Critical |
| `backend/project_analysis/pr_orchestrator_agent.py` | Same pattern | Critical |
| `backend/project_analysis/helpers/create_agents.py` | `AgentDefinition` (18 agents) | Critical |
| `backend/ai_engine/policy_intelligence/sdk_runner.py` | Full SDK session | High |
| `backend/ai_engine/policy_intelligence/agent_definitions.py` | `AgentDefinition` (9 agents) | High |
| `backend/ai_engine/sca_intelligence/sdk_runner.py` | Full SDK session | High |
| `backend/ai_engine/sca_intelligence/agent_definitions.py` | `AgentDefinition` (5 agents) | High |
| `backend/project_analysis/Auto/ai_reasoner.py` | SDK + `llm_router` dual path | Medium |
| `backend/project_analysis/tools.py` | `@tool` decorator for MCP tools | High |
| `backend/project_analysis/pr_tools.py` | `@tool` decorator for MCP tools | High |
| `backend/ai_engine/policy_intelligence/tools.py` | `@tool` decorator | High |
| `backend/ai_engine/sca_intelligence/tools.py` | `@tool` decorator | High |
| `backend/project_analysis/helpers/display_agent_message.py` | Message type imports | Low |
| `backend/ai_engine/policy_intelligence/display_agent_message.py` | Message type imports | Low |
| `backend/core/config.py` | `AI_RUNTIME_ORCHESTRATOR` toggle | Config |
| `backend/tests/services/sca/test_v3_no_llm_imports.py` | Static guard (already forbids SDK) | Test |
| `backend/tests/services/mcp_security/test_intent_service.py` | SDK import assertion | Test |

### 2.2 Direct Vendor SDK Usage

| File | Provider | Usage |
|------|----------|-------|
| `backend/ai_engine/context_pack_builder.py` | `google.generativeai`, `anthropic` | Multimodal doc extraction + fallback |

### 2.3 Brain (Already Clean)

Brain uses LiteLLM proxy via httpx only. No `import litellm` in Brain code.
**No Brain changes needed** to the assembler or extractor code.

Brain LiteLLM config: `backend/brain/infra/litellm/litellm_config.yaml`

Brain model aliases:
- `brain-generator` → Anthropic Claude Sonnet (primary)
- `brain-critic` → Anthropic Claude Haiku
- `brain-refiner` → Anthropic Claude Sonnet
- `brain-generator-fallback` → OpenAI GPT-4o
- `brain-generator-airgapped` → vLLM/Qwen (air-gapped)
- `brain-embedder-voyage` → Voyage Code 3

### 2.4 Existing Migration Scaffolding (Already in Config)

`backend/core/config.py` already contains:
- `AI_RUNTIME_ORCHESTRATOR` (default: `claude_sdk`)
- `AI_LLM_ROUTER_ENABLED`
- `LLM_PROFILE_ID`, `LLM_PROFILES_PATH`
- `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`
- `LLM_AUDIT_LOGGING_ENABLED`, `LLM_AUDIT_CAPTURE_PROMPT_PREVIEW`, etc.
- `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, etc.
- `AI_CAPTURE_CONTENT`

### 2.5 Common SDK Execution Pattern

All three SDK runners use the same pattern:

```python
options = ClaudeAgentOptions(
    agents=agents_map,
    model="claude-sonnet-4-5",
    cwd=workdir,
    setting_sources=["project"],
    system_prompt=agent_def.prompt,
    mcp_servers={"server_name": create_sdk_mcp_server(...)},
    allowed_tools=[...],
    disallowed_tools=[...],
)
async with ClaudeSDKClient(options=options) as client:
    await client.query(prompt=user_message)
    async for message in client.receive_response():
        text = extract_text(message)
        ...
```

### 2.6 Tool Name References in Prompts

Agent prompts (in `project_analysis/agent_helpers/`) reference tool names by their
Claude MCP naming convention. These names must be preserved or aliased in the new runtime:

- `mcp__patools__save_analysis_artifact`
- `mcp__patools__read_analysis_artifact`
- `mcp__patools__validate_mermaid_diagram`
- `mcp__patools__list_analysis_outputs`
- `mcp__patools__verify_analysis_artifacts`
- `mcp__patools__list_project_workspace`
- `mcp__prtools__save_pr_analysis_artifact`
- `mcp__prtools__read_pr_analysis_artifact`
- `mcp__pitools__list_org_workspace`
- `mcp__pitools__read_org_workspace_file`
- `mcp__pitools__write_org_rules_file`
- `mcp__pitools__validate_org_rules_file`
- `Read`, `Glob`, `Grep`, `Task`

---

## 3. Target Architecture

```
Business Logic (meta_orchestrator, pr_orchestrator, policy runner, sca runner)
        │
        ▼
backend/ai_runtime/
├── agent_runtime.py        ← AgentRuntime interface (calls LangGraph)
├── langgraph_runtime.py    ← LangGraph StateGraph implementation
├── tool_contracts.py       ← Tool registry with MCP name aliases
├── llm_router.py           ← Central LLM call router (chat/structured/embed/stream)
├── config.py               ← YAML profile loading
├── schemas.py              ← Pydantic v2 schemas
├── secrets.py              ← Redaction helpers
├── errors.py               ← Normalized errors
├── audit.py                ← Enterprise audit logging
├── telemetry.py            ← OTEL + LangSmith
└── tools/
    ├── filesystem.py       ← read_file, glob_files, grep_code
    ├── analysis_artifacts.py ← save/read/validate/list artifacts
    ├── subagent.py         ← launch_subagent
    ├── policy_tools.py     ← Policy intelligence tools
    └── sca_tools.py        ← SCA intelligence tools
        │
        ▼
LiteLLM Python SDK → LiteLLM Proxy → Provider (Anthropic/OpenAI/Azure/etc.)
```

### 3.1 LLM Router Public API

```python
# Chat completion
response = await llm_router.chat(
    alias="agent_reasoner",
    messages=[{"role": "user", "content": "..."}],
    profile_id="default",
    metadata=LLMCallMetadata(
        feature_name="project_analysis",
        agent_key="meta_orchestrator",
        pipeline_stage="architecture",
        purpose="Generate architecture analysis",
    ),
)

# Structured/JSON output
response = await llm_router.structured(
    alias="verifier",
    messages=[...],
    schema=VerifiedThreatModelSchema,
    metadata=LLMCallMetadata(...),
)

# Embeddings
vectors = await llm_router.embed(
    alias="embedding",
    input=["text1", "text2"],
    metadata=LLMCallMetadata(...),
)
```

### 3.2 Agent Runtime Public API

```python
result = await agent_runtime.run(AgentRequest(
    agent_key="meta_orchestrator",
    system_prompt=build_starting_prompt(...),
    user_prompt="Begin project analysis...",
    model_alias="agent_reasoner",
    tools=[...],
    metadata=AgentRunMetadata(
        org_id=...,
        project_id=...,
        feature_name="project_analysis",
    ),
))
```

### 3.3 Model Profile YAML Structure

```yaml
profiles:
  default:
    routing_mode: litellm_proxy
    litellm_base_url: ${LITELLM_BASE_URL}
    aliases:
      agent_reasoner:
        model: platform-agent-reasoner
        temperature: 0.2
        max_tokens: 8192
        timeout_seconds: 120
        supports_tools: true
        supports_json: true
        allow_fallback: true
      verifier:
        model: platform-verifier
        temperature: 0.0
        ...
```

---

## 4. Migration Phases

### Phase 0 — Inventory and Plan ✅

This document.

### Phase 1 — Central AI Runtime Package

**New files created:**
- `backend/ai_runtime/__init__.py`
- `backend/ai_runtime/config.py`
- `backend/ai_runtime/schemas.py`
- `backend/ai_runtime/secrets.py`
- `backend/ai_runtime/errors.py`
- `backend/ai_runtime/llm_router.py`
- `backend/ai_runtime/audit.py`
- `backend/ai_runtime/telemetry.py`
- `config/llm_profiles.yaml`
- `backend/alembic/versions/026_llm_call_audit_logs.py`

### Phase 2 — LangGraph Runtime and Tools

**New files created:**
- `backend/ai_runtime/agent_runtime.py`
- `backend/ai_runtime/langgraph_runtime.py`
- `backend/ai_runtime/tool_contracts.py`
- `backend/ai_runtime/tools/filesystem.py`
- `backend/ai_runtime/tools/analysis_artifacts.py`
- `backend/ai_runtime/tools/subagent.py`
- `backend/ai_runtime/tools/policy_tools.py`
- `backend/ai_runtime/tools/sca_tools.py`

### Phase 3 — Pilot Migration (AutoFix Reasoner)

**Modified:**
- `backend/project_analysis/Auto/ai_reasoner.py` — Remove SDK path, `llm_router` only

### Phase 4 — Project Analysis Migration

**Modified:**
- `backend/project_analysis/meta_orchestrator_agent.py`
- `backend/project_analysis/pr_orchestrator_agent.py`
- `backend/project_analysis/helpers/create_agents.py`
- `backend/project_analysis/tools.py`
- `backend/project_analysis/pr_tools.py`

### Phase 5 — Remaining Subsystems

**Modified:**
- `backend/ai_engine/policy_intelligence/sdk_runner.py`
- `backend/ai_engine/policy_intelligence/agent_definitions.py`
- `backend/ai_engine/policy_intelligence/tools.py`
- `backend/ai_engine/sca_intelligence/sdk_runner.py`
- `backend/ai_engine/sca_intelligence/agent_definitions.py`
- `backend/ai_engine/sca_intelligence/tools.py`
- `backend/ai_engine/context_pack_builder.py`

### Phase 6 — Brain Alignment

**Modified:**
- `backend/brain/infra/litellm/litellm_config.yaml` — Add platform aliases

### Phase 7 — Final Cleanup

**Modified:**
- `backend/requirements.txt` — Remove `claude-agent-sdk`
- `backend/core/config.py` — Update default orchestrator
- Static guard test added

---

## 5. Files Not Changed

- All `backend/project_analysis/agent_helpers/*.py` — Prompts unchanged
- `backend/project_analysis/canonical_schemas.py`
- `backend/project_analysis/deterministic_postprocess.py`
- `backend/project_analysis/schema_validator.py`
- `backend/project_analysis/workspace.py`
- `backend/project_analysis/constants.py`
- All `backend/observability/` — Existing observability preserved
- All `backend/brain/assembler/` — Brain already provider-agnostic
- All API routes, Celery tasks, service layer

---

## 6. Audit Logging

Every LLM call through `llm_router` creates an `LLMCallAuditRecord`:

| Field | Description |
|-------|-------------|
| `call_id` | UUID per call |
| `trace_id` | OTEL trace ID |
| `span_id` | OTEL span ID |
| `langsmith_run_id` | LangSmith run ID if tracing enabled |
| `litellm_request_id` | LiteLLM request ID |
| `org_id`, `user_id`, `project_id`, `repo_id` | Context |
| `feature_name` | e.g. `project_analysis`, `policy_intelligence` |
| `agent_key` | e.g. `meta_orchestrator`, `verification_engine` |
| `pipeline_stage` | e.g. `architecture`, `verification` |
| `purpose` | Human-readable intent |
| `model_alias` | e.g. `agent_reasoner` |
| `resolved_model` | Actual model used |
| `provider` | `anthropic`, `openai`, etc. |
| `profile_id` | Profile used |
| `routing_mode` | `litellm_proxy`, etc. |
| `fallback_used`, `fallback_from`, `fallback_to` | Fallback metadata |
| `request_type` | `chat`, `structured`, `embedding`, `streaming` |
| `prompt_hash` | SHA-256 of prompt |
| `prompt_preview_redacted` | First N chars if `LLM_AUDIT_CAPTURE_PROMPT_PREVIEW=true` |
| `status` | `success`, `failure`, `timeout`, `fallback_success` |
| `input_tokens`, `output_tokens`, `total_tokens` | Usage |
| `estimated_cost_usd` | Cost if available |
| `latency_ms` | Wall-clock latency |
| `created_at` | UTC timestamp |

**Privacy rules:**
- `AI_CAPTURE_CONTENT=false` (default): Only prompt hash, no raw content
- `AI_CAPTURE_CONTENT=true` (dev): Richer capture if explicitly configured
- Never log: API keys, authorization headers, raw customer PII
- Audit insert failure never fails the LLM call

---

## 7. LangSmith Observability

LangSmith is optional and production-safe. Set `LANGSMITH_TRACING=false` to disable.

**Traced events:**
- LangGraph graph execution (node transitions)
- LLM calls with model/provider/alias metadata
- Tool calls
- Sub-agent delegations
- Retries and fallbacks

**Privacy:**
- `LANGSMITH_CAPTURE_CONTENT=false` (default): No prompt/response content sent
- Safe metadata only: `env`, `feature_name`, `agent_key`, `model_alias`, `provider`

**Environment variables:**
```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<add in env or secret manager>
LANGSMITH_PROJECT=cognitivtrust-ai-runtime
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_CAPTURE_CONTENT=false
```

---

## 8. Customer Model Configuration

To support a new provider or private model, update `config/llm_profiles.yaml`:

```yaml
profiles:
  customer_azure_openai:
    routing_mode: litellm_proxy
    litellm_base_url: ${LITELLM_BASE_URL}
    aliases:
      agent_reasoner:
        model: azure/gpt-4o-2024-11-20
        temperature: 0.2
        max_tokens: 8192

  customer_local_vllm:
    routing_mode: openai_compatible
    aliases:
      agent_reasoner:
        model: openai/local-enterprise-model
        api_base: ${CUSTOMER_LLM_BASE_URL}
        api_key_env: CUSTOMER_LLM_API_KEY
        temperature: 0.2
        max_tokens: 8192
```

Set `LLM_PROFILE_ID=customer_azure_openai` in environment.

---

## 9. Risk Areas and Mitigations

| Risk | Mitigation |
|------|-----------|
| SDK `Task` tool for sub-agent delegation | LangGraph `asyncio.gather` for parallel nodes |
| Prompt tool name references (`mcp__patools__*`) | Tool name aliases in `tool_contracts.py` |
| SDK built-in `Read`/`Glob`/`Grep` tools | Internal sandboxed implementations in `tools/filesystem.py` |
| Budget enforcement (`max_budget_usd`) | Token counting + budget tracker in LangGraph runtime |
| Gemini PDF File API (provider-specific) | LiteLLM vision multimodal routing |
| Audit write latency | Non-blocking async audit writes, never fail LLM call |
| LangSmith unavailability | Try/except around all LangSmith operations |

---

## 10. Rollback Strategy

1. `AI_RUNTIME_ORCHESTRATOR=claude_sdk` restores old paths during Phase 3-4 transition.
2. Each subsystem migrated independently — policy, SCA, context pack have separate toggles.
3. LangGraph path is additive; old SDK code remains until Phase 7.
4. Phase 7 (SDK removal) only after all paths validated in staging.

---

## 11. Acceptance Criteria

1. All existing features work through default profile (Anthropic via LiteLLM proxy).
2. Claude Agent SDK not imported in production agent runtime paths.
3. All LLM calls go through `backend/ai_runtime/llm_router.py`.
4. Provider switched by config/profile change, not code rewrite.
5. Existing artifact contracts unchanged.
6. Existing APIs/routes/Celery tasks compatible.
7. All new `ai_runtime` tests pass.
8. Every LLM call creates audit metadata.
9. Raw prompts not stored in production (`AI_CAPTURE_CONTENT=false`).
10. LangSmith failure never breaks agent execution.
11. Audit failure never fails LLM call.
12. No provider-specific SDK logic in business code.

---

## 12. Trace Correlation

Correlate across systems using these IDs:

| ID | Source | Stored In |
|----|--------|-----------|
| `call_id` | `uuid.uuid4()` in `llm_router` | `llm_call_audit_logs.call_id` |
| `trace_id` | OTEL `TraceContext` | `llm_call_audit_logs.trace_id` |
| `span_id` | OTEL `SpanContext` | `llm_call_audit_logs.span_id` |
| `langsmith_run_id` | LangSmith callback | `llm_call_audit_logs.langsmith_run_id` |
| `litellm_request_id` | LiteLLM response header | `llm_call_audit_logs.litellm_request_id` |

See `docs/ai_runtime/audit_logging.md` for full correlation guide.
