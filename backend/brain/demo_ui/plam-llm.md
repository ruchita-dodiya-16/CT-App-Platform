---
name: LLM Agent Runtime Migration
overview: "Migrate backend agent execution from Claude Agent SDK to a provider-agnostic stack: central LiteLLM-based `backend/ai_runtime/` router (proxy-first, aligned with Brain ADR-008) plus LangGraph orchestration, preserving all artifact contracts and behavior via phased rollout behind feature flags."
todos:
  - id: phase-0-doc
    content: Write docs/agent_migration_litellm_langgraph_plan.md with full inventory appendix (14 SDK files, env vars, alias table, risks)
    status: pending
  - id: phase-1-llm-router
    content: Implement backend/ai_runtime/ (config, schemas, llm_router, secrets, telemetry) + config/llm_profiles.yaml + unit tests
    status: pending
  - id: phase-2-agent-runtime
    content: Implement LangGraph agent runtime, provider-neutral tools, tool name aliases for mcp__patools__*, feature flags
    status: pending
  - id: phase-3-pilot
    content: Migrate one Policy/MCP agent (e.g. validation_agent) behind AI_RUNTIME_ORCHESTRATOR flag; prove tests pass both modes
    status: pending
  - id: phase-4-project-analysis
    content: Migrate meta_orchestrator, threat modeler parallel subgraph, verification, PR orchestrator with graph-enforced stage order
    status: pending
  - id: phase-5-remaining
    content: Migrate SCA sdk_runner, remaining policy agents, ai_reasoner, context_pack_builder to llm_router
    status: pending
  - id: phase-6-brain-align
    content: Extend litellm_config.yaml with platform aliases; document shared proxy; optional shared client later
    status: pending
  - id: phase-7-cleanup
    content: Remove claude-agent-sdk from runtime paths, AST guard tests, update requirements and runbook
    status: pending
isProject: false
---

# Provider-Agnostic LLM + Agent Runtime Migration

## Executive summary

The platform today has **two parallel LLM ingress paths**:

| Stack | Router | Key holder | Primary consumers |
|-------|--------|------------|-------------------|
| **Platform backend** | `claude_agent_sdk` (`ClaudeSDKClient` + `AgentDefinition`) | `ANTHROPIC_API_KEY` in backend process | Project Analysis, PR Analysis, Policy Intelligence, SCA Intelligence, AutoFix reasoner |
| **Brain** | `litellm-proxy` via thin **httpx** clients | Proxy only ([ADR-008](backend/brain/docs/adr/008-litellm-only-llm-calls.md)) | Assembler GCR, NL→Cypher, Slack enricher |

**Direct vendor SDKs outside Brain:** only [context_pack_builder.py](backend/ai_engine/context_pack_builder.py) (`anthropic` + `google.generativeai`).

**LangGraph** is pinned ([requirements.txt](backend/requirements.txt) L39–42) but **unused at runtime**; observability already notes LangGraph OTEL support ([tracing.py](backend/observability/tracing.py)).

**Recommended routing strategy (production):**

1. **Proxy-first** — extend shared `litellm-proxy` config; backend `llm_router` calls proxy via LiteLLM Python SDK (`api_base` + `api_key` = master key). Provider keys stay centralized (ADR-008).
2. **Hybrid dev** — `routing_mode: litellm_direct` only for local/dev when proxy is down (explicit env flag).
3. **Customer/private** — `routing_mode: openai_compatible` with `api_base` + `api_key_env` per profile (vLLM/Ollama/custom gateway).

Do **not** scatter `anthropic`/`openai` SDK calls in business logic after migration.

```mermaid
flowchart TB
  subgraph consumers [Platform agents]
    PA[project_analysis]
    PI[policy_intelligence]
    SCA[sca_intelligence]
    MCP[mcp_security via run_json_agent]
    CPB[context_pack_builder]
  end

  subgraph runtime [backend/ai_runtime NEW]
    AR[agent_runtime.py]
    LGR[langgraph_runtime.py]
    LR[llm_router.py]
    CFG[config.py + llm_profiles.yaml]
  end

  subgraph infra [Shared infra]
    PROXY[litellm-proxy]
    PROV[Anthropic OpenAI Gemini Bedrock Azure vLLM ...]
  end

  consumers --> AR
  AR --> LGR
  LGR --> LR
  LR --> CFG
  LR --> PROXY
  PROXY --> PROV

  subgraph brain [Brain unchanged initially]
    BASM[brain_assembler clients.py]
  end
  BASM --> PROXY
```

---

## Phase 0 — Inventory (current architecture findings)

### Claude Agent SDK (`claude-agent-sdk==0.1.10`) — 14 production modules

| Category | Files | Role |
|----------|-------|------|
| **Agent registry** | [create_agents.py](backend/project_analysis/helpers/create_agents.py), [policy_intelligence/agent_definitions.py](backend/ai_engine/policy_intelligence/agent_definitions.py), [sca_intelligence/agent_definitions.py](backend/ai_engine/sca_intelligence/agent_definitions.py) | `AgentDefinition` maps (prompts, tools, model strings) |
| **Orchestration** | [meta_orchestrator_agent.py](backend/project_analysis/meta_orchestrator_agent.py), [pr_orchestrator_agent.py](backend/project_analysis/pr_orchestrator_agent.py), [policy_intelligence/sdk_runner.py](backend/ai_engine/policy_intelligence/sdk_runner.py), [sca_intelligence/sdk_runner.py](backend/ai_engine/sca_intelligence/sdk_runner.py), [Auto/ai_reasoner.py](backend/project_analysis/Auto/ai_reasoner.py) | `ClaudeAgentOptions` + `ClaudeSDKClient` sessions |
| **MCP tools** | [project_analysis/tools.py](backend/project_analysis/tools.py), [pr_tools.py](backend/project_analysis/pr_tools.py), [policy_intelligence/tools.py](backend/ai_engine/policy_intelligence/tools.py), [sca_intelligence/tools.py](backend/ai_engine/sca_intelligence/tools.py) | `@tool` + `create_sdk_mcp_server` |
| **Logging helpers** | [display_agent_message.py](backend/project_analysis/helpers/display_agent_message.py), [policy display_agent_message.py](backend/ai_engine/policy_intelligence/display_agent_message.py) | SDK message types |

**Why each must change:** SDK binds orchestration, tool naming (`mcp__patools__*`, built-in `Read`/`Glob`/`Grep`/`Task`), and Anthropic model IDs to a single vendor runtime. Enterprise multi-provider and customer-hosted models require a neutral layer.

### Direct LLM calls (non-SDK)

| File | Providers | Feature |
|------|-----------|---------|
| [context_pack_builder.py](backend/ai_engine/context_pack_builder.py) | Gemini primary, Anthropic fallback | Org context pack ingestion |

### Call graph (who invokes agents)

- **Celery:** [pr_analysis_tasks.py](backend/tasks/pr_analysis_tasks.py) → `MetaOrchestratorAgent`, `PRAnalysisOrchestratorAgent`, Phase 3 via [integrations/agent_runner.py](backend/integrations/agent_runner.py)
- **HTTP:** [api/v1/routes/projects.py](backend/api/v1/routes/projects.py), [governance.py](backend/api/v1/routes/governance.py)
- **MCP security:** [intent_service.py](backend/services/mcp_security/intent_service.py), [plan_check_service.py](backend/services/mcp_security/plan_check_service.py), [diff_review_service.py](backend/services/mcp_security/diff_review_service.py), [graph_review_service.py](backend/services/mcp_security/graph_review_service.py) → `run_json_agent` → `sdk_runner`
- **SCA:** agents under [sca_intelligence/agents/](backend/ai_engine/sca_intelligence/agents/)
- **Isolation boundary:** [agent_runner.py](backend/integrations/agent_runner.py) — all governance/IDE agent calls should continue through this module

### Brain LiteLLM (reuse target)

- Config: [brain/infra/litellm/litellm_config.yaml](backend/brain/infra/litellm/litellm_config.yaml) — aliases `brain-generator`, `brain-critic`, `brain-refiner`, fallbacks, vLLM air-gap
- Client pattern: [brain_assembler/clients.py](backend/brain/assembler/brain_assembler/clients.py) — httpx POST `/chat/completions`
- **Gap:** `litellm` Python package is **not** in backend `requirements.txt`; platform has no `LITELLM_*` settings in [core/config.py](backend/core/config.py)

### Behavioral contracts to preserve (do not rewrite prompts/schemas)

- [agent_helpers/CONTRACTS.md](backend/project_analysis/agent_helpers/CONTRACTS.md) — stage order, artifact ownership, `mcp__patools__*` tool names in prompts
- [canonical_schemas.py](backend/project_analysis/canonical_schemas.py) — `schema_version` tags, validator in [schema_validator.py](backend/project_analysis/schema_validator.py)
- Post-run Python: `_require_valid_analysis_outputs`, [deterministic_postprocess.py](backend/project_analysis/deterministic_postprocess.py), `AutoFixEngine`
- Threat Modeler: **7 parallel sub-agents** via SDK `Task` tool; gap-fill passes
- Meta Orchestrator: **strict stage order** in user prompt; meta must **not** write artifacts
- Policy/SCA: JSON extraction via [agent_json.py](backend/ai_engine/policy_intelligence/agent_json.py), overload retry in sdk_runners
- Observability: [AIWorkflowTracker](backend/observability/ai_observability.py), `AI_CAPTURE_CONTENT` redaction ([ai_decorators.py](backend/observability/ai_decorators.py))
- Guardrail tests: [test_v3_no_llm_imports.py](backend/tests/services/sca/test_v3_no_llm_imports.py), [test_intent_service.py](backend/tests/services/mcp_security/test_intent_service.py)

### Current model defaults (default profile must mirror)

| Agent area | Model strings today |
|------------|---------------------|
| Project Analysis (meta, arch, threat supervisor, verification, PR) | `claude-sonnet-4-5` |
| Runtime config + 7 threat specialists | `claude-haiku-4-5` |
| Policy (distiller, project, intent, guidance) | `claude-sonnet-4-5` |
| Policy (validation + secure agents) | `claude-haiku-4-5` |
| SCA agents | `model=None` (SDK default) |
| Context pack | `MODEL_GEMINI` / `MODEL_ANTHROPIC` env |
| Meta session budget | `max_budget_usd=10.0` |

Map to LiteLLM proxy IDs e.g. `anthropic/claude-sonnet-4-20250514` / `anthropic/claude-haiku-4-5-20251001` (same as Brain config).

---

## Target architecture

### New package: `backend/ai_runtime/`

| Module | Responsibility |
|--------|----------------|
| `config.py` | Load/validate YAML profiles; resolve `${ENV}` / `api_key_env`; startup validation |
| `schemas.py` | Pydantic v2: `LLMProfile`, `ModelAlias`, `ChatRequest`, `AgentRequest`, `AgentResponse`, `ToolCall`, etc. |
| `llm_router.py` | **Single entry** for `chat`, `structured`, `embed`, `stream`; alias resolution; fallback chain; retries; circuit breaker; OTEL + token usage |
| `secrets.py` | Resolve keys from env/secret manager; never log values |
| `errors.py` | Normalized `LLMError`, `AgentRuntimeError`, overload/retryable types |
| `telemetry.py` | Spans, cost metadata, safe logging helpers |
| `tool_contracts.py` | Provider-neutral tool schemas |
| `tools/` | `read_file`, `glob_files`, `grep_code`, `save_analysis_artifact`, `launch_subagent`, etc. |
| `agent_runtime.py` | `AgentRuntime` protocol: `run(request) -> AgentResponse` |
| `langgraph_runtime.py` | LangGraph implementation: ReAct + supervisor + parallel `Send` for specialists |
| `compat_claude_sdk.py` | **Temporary** adapter behind feature flag (Phase 3–6 only) |
| `custom_provider.py` | OpenAI-compatible HTTP adapter edge cases |

### Configuration: `config/llm_profiles.yaml` (repo root or `backend/config/`)

- Profiles: `default`, `staging`, `local_customer`, `org:<id>` (optional override path)
- Per-alias: `model`, `fallback_models`, `temperature`, `max_tokens`, `timeout_seconds`, `retries`, `supports_tools`, `supports_json`, `supports_vision`, `routing_mode`
- Secrets: `api_key_env: ANTHROPIC_API_KEY` or proxy `LITELLM_MASTER_KEY` only
- Policy flags: `allow_fallback: false` for security-sensitive aliases
- Env overrides: `LLM_PROFILE_ID`, `LLM_PROFILES_PATH`, `LITELLM_BASE_URL`

**Extend** [litellm_config.yaml](backend/brain/infra/litellm/litellm_config.yaml) with **platform aliases** (e.g. `platform-agent-reasoner`, `platform-agent-fast`, `platform-verifier`, `platform-embedding`) pointing to same Anthropic models as today — keeps Brain and platform aligned on one proxy catalog.

### Public APIs (stable facades — business code calls these only)

```python
# llm_router.py
await llm_router.chat(alias="agent_reasoner", messages=[...], profile_id=..., tools=[...], metadata={...})
await llm_router.structured(alias="verifier", messages=[...], schema=VerifiedThreatModelSchema, ...)
await llm_router.embed(alias="embedding", input=[...], ...)

# agent_runtime.py
await agent_runtime.run(AgentRequest(agent_key="validation_agent", user_message=..., tools=..., model_alias="agent_fast", ...))
```

### Agent orchestration design (behavior preservation)

**Key insight:** Project Analysis correctness relies on **disk artifacts + Python validation**, not on meta-orchestrator JSON. The single SDK session mainly provides implicit sub-agent delegation; stage outputs are loaded from `analysis/` after the session ([meta_orchestrator_agent.py](backend/project_analysis/meta_orchestrator_agent.py) L656–658).

**Recommended orchestration split:**

1. **Single-agent flows** (Policy, SCA, MCP `run_json_agent`, `ClaudeAIReasoner`): LangGraph `create_react_agent` with internal tools + `llm_router.structured` / JSON retry (preserve [agent_json.py](backend/ai_engine/policy_intelligence/agent_json.py) contract).

2. **Project Analysis baseline:** **Graph-enforced pipeline** (not LLM-discretion ordering):
   - Outer graph: `runtime_config` → `architecture` → `threat_modeler` → `verification` → `meta_summary`
   - Each stage = subgraph with same prompts from [agent_helpers/](backend/project_analysis/agent_helpers/) (unchanged text)
   - **Threat Modeler subgraph:** parallel node fan-out to 7 specialists (asyncio gather / LangGraph `Send`), aggregate, gap-fill loop, then `save_analysis_artifact`
   - **Preserve prompt tool names** `mcp__patools__*` in prompts; implement as aliases in `tool_contracts` mapping to internal tool functions (no prompt rewrites in Phase 4)

3. **PR Analysis:** Same pattern as baseline with [pr_orchestrator_agent.py](backend/project_analysis/pr_orchestrator_agent.py) registry + `prtools` MCP equivalents.

4. **`launch_subagent` tool:** Replaces SDK `Task` — invokes registered child agent subgraph by `agent_key` with isolated state (preserves delegation semantics).

### Feature flags (safe rollout)

| Env var | Values | Purpose |
|---------|--------|---------|
| `AI_RUNTIME_ORCHESTRATOR` | `claude_sdk` (default) → `langgraph` | Agent session backend |
| `AI_LLM_ROUTER_ENABLED` | `false` (default) → `true` | Route LLM calls through `llm_router` while still using SDK orchestration (intermediate) |
| `LLM_PROFILE_ID` | `default` | Active profile |
| `LLM_ALLOW_FALLBACK` | `true`/`false` | Global fallback policy |

Rollback = set `AI_RUNTIME_ORCHESTRATOR=claude_sdk` and `AI_LLM_ROUTER_ENABLED=false` (no code deploy revert needed).

---

## Migration phases and file change map

### Phase 0 — Inventory doc (no runtime change)

**Deliverable:** [docs/agent_migration_litellm_langgraph_plan.md](docs/agent_migration_litellm_langgraph_plan.md) — full copy of this plan + appendix tables (all 14 SDK files, env vars, alias mapping, risk register).

### Phase 1 — Central LLM router

**Add:** `backend/ai_runtime/{__init__,config,schemas,errors,secrets,telemetry,llm_router,custom_provider}.py`, `config/llm_profiles.yaml`, `docs/ai_runtime/runbook.md`

**Add dependency:** `litellm` (pin compatible with Brain proxy v1.83.x)

**Wire:** [core/config.py](backend/core/config.py) — `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`, `LLM_PROFILE_ID`, feature flags

**Tests:** `backend/tests/ai_runtime/test_config.py`, `test_llm_router_mocked.py`, `test_secrets_redaction.py`, `test_fallback_chain.py`, `test_alias_resolution.py`

### Phase 2 — Agent runtime + internal tools

**Add:** `agent_runtime.py`, `langgraph_runtime.py`, `tool_contracts.py`, `tools/{filesystem,analysis_artifacts,subagent}.py`

**Refactor (thin):** Extract tool **implementations** from [tools.py](backend/project_analysis/tools.py) / [policy tools](backend/ai_engine/policy_intelligence/tools.py) into `ai_runtime/tools/`; keep thin wrappers in old modules for SDK compat during migration.

**Tests:** tool normalization, LangGraph single-turn mock, parallel specialist mock, `launch_subagent` delegation

### Phase 3 — Pilot (low risk)

**Migrate first:** `secure_intent_classifier` or `validation_agent` path:

- [sdk_runner.py](backend/ai_engine/policy_intelligence/sdk_runner.py) → delegate to `agent_runtime` when `AI_RUNTIME_ORCHESTRATOR=langgraph`
- [agent_json.py](backend/ai_engine/policy_intelligence/agent_json.py) unchanged signature
- Extend [conftest stub](backend/tests/services/mcp_security/conftest.py) to stub `agent_runtime` / `llm_router` as well

**Prove:** MCP security tests still pass; no behavior change with default flags.

### Phase 4 — Project Analysis (highest risk)

**Files:**

- [meta_orchestrator_agent.py](backend/project_analysis/meta_orchestrator_agent.py) — replace `_run_sdk_orchestration_async` with `agent_runtime.run_pipeline(...)`
- [create_agents.py](backend/project_analysis/helpers/create_agents.py) — replace `AgentDefinition` with internal `AgentSpec` (prompt, tools, model_alias); no `claude_agent_sdk` import
- [pr_orchestrator_agent.py](backend/project_analysis/pr_orchestrator_agent.py)
- Tool modules — wrapper only

**Preserve:** `_require_valid_analysis_outputs`, deterministic postprocess, AutoFix hook, `AIWorkflowTracker`, artifact filenames, Celery task signatures

**Tests to add/extend:**

- Golden fixture tests for `validated_deduplicated_threat_model.json` schema validation (mock LLM returning fixture JSON)
- Stage-order enforcement test (graph cannot skip verification)
- Parallel 7-specialist invocation count test
- Extend [test_project_analysis_workspace.py](backend/tests/test_project_analysis_workspace.py)

### Phase 5 — Remaining subsystems

| Subsystem | Primary files |
|----------|----------------|
| Policy Intelligence | [sdk_runner.py](backend/ai_engine/policy_intelligence/sdk_runner.py), [agent_definitions.py](backend/ai_engine/policy_intelligence/agent_definitions.py), phase2 wrappers |
| SCA Intelligence | [sdk_runner.py](backend/ai_engine/sca_intelligence/sdk_runner.py), [agent_definitions.py](backend/ai_engine/sca_intelligence/agent_definitions.py), cost governor in [_common.py](backend/ai_engine/sca_intelligence/agents/_common.py) |
| AutoFix | [ai_reasoner.py](backend/project_analysis/Auto/ai_reasoner.py) |
| Context Pack | [context_pack_builder.py](backend/ai_engine/context_pack_builder.py) → `llm_router` vision aliases; add `google-generativeai` removal |
| PR Phase 2/3 | [pr_orchestrator_agent.py](backend/project_analysis/pr_orchestrator_agent.py), [phase3_orchestrator.py](backend/ai_engine/phase3/orchestrators/phase3_orchestrator.py) if LLM-touching |

### Phase 6 — Brain alignment

- Append platform aliases to [litellm_config.yaml](backend/brain/infra/litellm/litellm_config.yaml); document in [backend-brain-ingestion.md](docs/platform/backend-brain-ingestion.md)
- Optional: shared `ai_runtime.llm_router` httpx/litellm client used by Brain assembler (later PR — **do not break** Brain httpx path in first release)
- [brain_bridge](backend/services/brain_bridge/) — no LLM changes; confirm governance_emit stays HTTP-only

### Phase 7 — Cleanup

- Remove `claude-agent-sdk` from production import paths
- Remove `compat_claude_sdk.py` and feature flag default → `langgraph`
- AST CI test: `backend/tests/ai_runtime/test_no_direct_provider_imports.py` scanning `project_analysis`, `ai_engine`, `services/mcp_security` for `anthropic`, `openai`, `google.generativeai`, `claude_agent_sdk`
- Remove unused `claude-code-sdk` from requirements if still unused
- Keep `anthropic` only if required by transitive deps until fully removed

---

## Default profile alias mapping (backward compatible)

```yaml
# config/llm_profiles.yaml (conceptual)
profiles:
  default:
    routing_mode: litellm_proxy
    litellm_base_url: ${LITELLM_BASE_URL}
    aliases:
      agent_reasoner:
        model: platform-agent-reasoner  # proxy → anthropic/claude-sonnet-4-20250514
        temperature: 0.2
        max_tokens: 8192
        timeout_seconds: 120
      agent_fast:
        model: platform-agent-fast      # proxy → anthropic/claude-haiku-4-5-20251001
        temperature: 0.1
      verifier:
        model: platform-agent-reasoner
        temperature: 0.0
      patch_generator:
        model: platform-agent-reasoner
        temperature: 0.1
      context_vision:
        model: gemini/gemini-2.5-flash
        supports_vision: true
      embedding:
        model: voyage/voyage-code-3
```

Map existing `AgentDefinition.model` strings to aliases in `create_agents` / `agent_definitions` without changing prompt files.

---

## Risk areas and mitigations

| Risk | Mitigation |
|------|------------|
| Stage order drift without SDK session | Graph-enforced edges; Python pre/post validation unchanged |
| Parallel Task semantics differ | Explicit `launch_subagent` + gather; integration test with 7 call count |
| Tool name mismatch | Internal alias map `mcp__patools__*` → same handlers |
| JSON/schema regressions | `structured()` + existing `parse_json_object` retry; golden schema tests |
| Cost budget (`max_budget_usd`) | Router token budget + `AIWorkflowTracker.record_tokens`; config `max_cost_usd_per_run` |
| Provider fallback on security agents | `allow_fallback: false` on secure_* aliases; log `fallback_used` without content |
| Gemini not in requirements | Add via LiteLLM proxy route; remove direct `google.generativeai` in Phase 5 |
| Brain regression | Phase 6 is config-only first; no assembler code change in initial merge |
| Long-running Celery jobs | Feature flag per worker env; gradual org allowlist optional (`LLM_PROFILE_ID`) |

---

## Testing strategy

| Layer | Tests |
|-------|-------|
| Config | YAML validation, env substitution, startup failure on bad profile |
| Router | Mock LiteLLM responses, fallback chain, timeout/retry, circuit breaker, secret redaction |
| Tools | Normalization, path sandbox (project_workspace), artifact allowlist |
| Agent runtime | LangGraph mock LLM, parallel subagents, `launch_subagent` |
| Regression | All existing tests green with **default flags** (`claude_sdk`); parallel suite with `langgraph` |
| MCP security | Existing [stub_run_json_agent](backend/tests/services/mcp_security/conftest.py) + new runtime stubs |
| Project Analysis | Schema validator + fixture artifacts; workspace tests |
| SCA | [test_schema_strict_outputs.py](backend/tests/services/sca_intelligence/test_schema_strict_outputs.py), kill switch, audit |
| Guardrails | Extend no-LLM-import tests to full backend agent tree |
| Brain | Existing Brain unit tests; smoke `litellm-proxy` health with new aliases |

**No real API keys in CI** — use `respx`/`httpx` mock or LiteLLM mock provider.

---

## Rollback strategy

1. Set `AI_RUNTIME_ORCHESTRATOR=claude_sdk` + `AI_LLM_ROUTER_ENABLED=false` on workers/API.
2. Redeploy previous image if router code path regresses (Phase 1+ only).
3. Keep `claude-agent-sdk` in requirements until Phase 7 completes.

---

## Acceptance criteria (mapped to user requirements)

1. Default profile → identical artifacts/APIs/outputs (validated by golden schema + existing test suite on default flags).
2. No production agent path imports `claude_agent_sdk` after Phase 7.
3. All LLM calls via `ai_runtime.llm_router` after Phase 5.
4. Provider change = YAML/profile only.
5. Customer local models = new profile + `openai_compatible` routing.
6. Brain LiteLLM proxy remains healthy; shared alias catalog documented.
7. Artifact contracts unchanged ([CONTRACTS.md](backend/project_analysis/agent_helpers/CONTRACTS.md)).
8. All existing tests pass.
9. New `backend/tests/ai_runtime/*` pass.
10. No secrets in logs (`secrets.py` + `AI_CAPTURE_CONTENT` honored).
11. No provider SDK in business logic (AST guard).
12. Documented runbook + examples (Anthropic, Azure, Bedrock, Gemini, vLLM, local).

---

## Implementation order (first doc, then code)

1. **User approves this plan**
2. Write [docs/agent_migration_litellm_langgraph_plan.md](docs/agent_migration_litellm_langgraph_plan.md) (full inventory appendix)
3. Phase 1 PR: `ai_runtime` + config + tests only (no agent behavior change)
4. Phase 2 PR: tools + LangGraph runtime + feature flags
5. Phase 3–7 PRs as separate reviewable units per phase above

**Out of scope for initial migration:** Rewriting agent prompts, changing artifact schemas, IDE plugin ([plugins/ide](backend/plugins/ide)) internals, Brain embedder direct Voyage path.
