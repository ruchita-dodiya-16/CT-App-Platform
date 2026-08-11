# Architecture — `backend/ai_engine` (Policy, Intelligence & Context Pack)

This document explains **how everything under `backend/ai_engine` connects**, **why it is split the way it is**, and **how agents relate to services and disk layout**. It complements `info.md` (product contracts and milestones) and `POLICY_INTELLIGENCE_EDGE_CASES.md` (testing).

---

## 1. Folder inventory and “orphan” check

Every file below has a **clear role**. Nothing is dead code; tests and docs are intentional.

| Path | Role | Used by |
|------|------|---------|
| **`context_pack_builder.py`** | Optional **ingestion**: heterogeneous files → one `org_context_pack.json` (Gemini/Anthropic routing, PDF/OCR, etc.) | Manual/scripts; `context_pack_bridge` for policy |
| **`policy_intelligence/`** | **Policy + Intelligence** implementation (Agent A) | Apps, hooks, orchestrators; `create_agents.py` registers SDK definitions |
| **`test_context_pack_builder.py`** | Pytest for context pack | CI / local `pytest` |
| **`test_policy_intelligence_phases.py`** | Pytest for policy layer (mostly no live SDK) | CI / local `pytest` |
| **`info.md`** | Contracts, milestones, module map, env vars | Humans + agents (read first) |
| **`POLICY_INTELLIGENCE_EDGE_CASES.md`** | QA checklist + auto/manual test mapping | QA |
| **`ARCHITECTURE.md`** | This file — structure and data flow | Humans |

**Outside `ai_engine` but required for registration:** `backend/project_analysis/helpers/create_agents.py` adds `create_policy_intelligence_agents()` and puts `backend/ai_engine` on `sys.path` so `policy_intelligence` imports resolve.

**Conclusion:** There are **no unused Python modules** in `A`. `context_pack_builder.py` is **optional** on the policy path but **not redundant** when org knowledge arrives as files rather than pre-extracted text.

---

## 2. High-level mental model

Three cooperating tracks:

1. **Context pack (optional)** — Normalize **raw org files** into one **JSON** artifact for LLMs.
2. **Policy layer** — Turn **text/JSON-derived documents** into **`org_rules.yaml`** and **`project_rules.yaml`** (durable rules store).
3. **Intelligence layer** — **Pre-code**: prompt → intent → guidance. **Post-code**: diff → validation output.

```mermaid
flowchart TB
  subgraph optional [Optional ingestion]
    FILES[Raw files PDF DOCX ...]
    CPB[context_pack_builder.py]
    PACK[(org_context_pack.json)]
    FILES --> CPB --> PACK
  end

  subgraph policy [Policy layer]
    BRIDGE[context_pack_bridge]
    DIST[policy_distillation_service]
    PROJ[project_policy_service]
    YAML_ORG[(org_rules.yaml)]
    YAML_PROJ[(project_rules.yaml)]
    PACK -.-> BRIDGE
    BRIDGE --> DIST
    DOCS[documents list] --> DIST
    DIST --> YAML_ORG
    PROJ --> YAML_PROJ
  end

  subgraph intel_pre [Pre-code intelligence]
    HOOK[hook_input_processor]
    INTENT[intent_analyzer_agent]
    SEL[rule_selector]
    GUID[guidance_agent]
    GP[GuidancePayload]
    HOOK --> INTENT
    YAML_ORG --> SEL
    YAML_PROJ --> SEL
    INTENT --> SEL
    SEL --> GUID
    GUID --> GP
  end

  subgraph intel_post [Post-code validation]
    VAL[validation_agent]
    VOUT[ValidationOutput]
    YAML_ORG --> VAL
    YAML_PROJ --> VAL
    DIFF[code_or_diff] --> VAL
    VAL --> VOUT
  end
```

---

## 3. On-disk layout (`workspace_manager.py`)

**Why:** Stable paths for uploads, rules, and project sandboxes so services and IDE hooks do not invent paths ad hoc.

```text
organisation_workspace/          # or ORG_WORKSPACE_ROOT
  <org_id>/
    uploaded_docs/
    rules/
      org_rules.yaml             # written by policy_distillation_service
    project_workspace/
      <project_id>/
        .claude/
        analysis/
        repos/
        runtime_configs/
        uploaded_project_docs/
        rules/
          project_rules.yaml     # written by project_policy_service
```

`ensure_org_workspace` / `ensure_project_workspace` create **directories** only. YAML files appear when distillation **saves** rules.

---

## 4. Policy + Intelligence package graph (`policy_intelligence/`)

### 4.1 Layers and why they are separated

| Layer | Responsibility | Why separate |
|-------|----------------|--------------|
| **`agent_helpers/*.py`** | Prompt + description **text** (contracts) | Same strings feed both runtime and `AgentDefinition` registration; single source of truth |
| **`agent_definitions.py`** | `AgentDefinition` map for Claude Agent SDK | Registration for `create_agents.py` / future Task orchestration |
| **`*_agent.py`** | One SDK call + JSON parse; **no I/O** | Testable “brain”; easy to mock; no accidental file writes from the model |
| **`*_service.py`** | Orchestration: load paths, call agent, merge, **save YAML** | Clear boundary: intelligence vs persistence |
| **`yaml_store` / `rules_schema` / `workspace_manager`** | Storage and validation | Rules stay schema-valid on disk |
| **`rule_merge_service` / `rule_selector` / `json_extract`** | Deterministic helpers | Cheap, stable; no LLM spend |

### 4.2 Module dependency overview

```mermaid
flowchart LR
  subgraph contracts [Contracts]
    AH[agent_helpers]
    AD[agent_definitions]
    RS[rules_schema]
  end

  subgraph sdk [SDK execution]
    SR[sdk_runner]
    AH --> AD
    AD --> SR
  end

  subgraph agents [Agent runners]
    PDA[policy_distiller_agent]
    PPA[project_policy_agent]
    IAA[intent_analyzer_agent]
    GA[guidance_agent]
    VA[validation_agent]
    SR --> PDA
    SR --> PPA
    SR --> IAA
    SR --> GA
    SR --> VA
    JE[json_extract] --> PDA
    JE --> PPA
    JE --> IAA
    JE --> GA
    JE --> VA
  end

  subgraph services [Services]
    PDS[policy_distillation_service]
    PPS[project_policy_service]
    GS[guidance_service]
    RVS[rule_validation_service]
    PDS --> PDA
    PPS --> PPA
    GS --> IAA
    GS --> GA
    RVS --> VA
  end

  subgraph storage [Storage]
    WM[workspace_manager]
    YS[yaml_store]
    RS --> YS
    WM --> YS
    PDS --> YS
    PPS --> YS
    GS --> YS
  end

  RMS[rule_merge_service]
  PDS --> RMS
  PPS --> RMS
  SEL[rule_selector] --> GS
  VOB[validation_output_builder] --> RVS
  CPB2[context_pack_bridge] --> PDS
```

### 4.3 The five Claude agents (SDK) — how they connect

All five use **`sdk_runner.run_policy_intelligence_agent(agent_key=...)`**, which:

1. Loads **`create_policy_intelligence_agents()`** (same definitions as `project_analysis.helpers.create_agents`).
2. Passes the full **`agents`** map into **`ClaudeAgentOptions`**.
3. Sets **`system_prompt`** to the **active** agent’s prompt (aligned with `agent_helpers`).

| Agent key | Module | Default model (see `agent_definitions.py`) | Purpose |
|-----------|--------|---------------------------------------------|---------|
| `policy_distiller` | `policy_distiller_agent.py` | Sonnet | Documents → JSON rules |
| `project_policy` | `project_policy_agent.py` | Sonnet | Project text/config → JSON rules |
| `intent_analyzer` | `intent_analyzer_agent.py` | Opus | User prompt → intent / entities / risk_areas |
| `guidance_agent` | `guidance_agent.py` | Opus | Intent + rules → guidance + relevant_rules |
| `validation_agent` | `validation_agent.py` | Haiku | Diff + rules → violations / suggestions |

**Why different models:** Heavier reasoning for distillation and guidance; faster/cheaper pass for validation; Opus for intent/guidance nuance (tunable via env — see `info.md`).

---

## 5. End-to-end flows (what calls what)

### 5.1 Org rules from raw text documents

1. Caller builds `documents: list[dict]` with `content` or `text` (and optional `name`).
2. **`distill_org_rules_to_workspace(org_id, documents)`**
   → `run_policy_distiller_agent` (SDK)
   → `merge_and_deduplicate_rules`
   → `save_rules` → **`org_rules.yaml`**.

### 5.2 Org rules from context pack JSON (optional)

1. **`build_org_context_pack`** in `context_pack_builder.py` produces **`org_context_pack.json`**.
2. **`distill_org_rules_from_context_pack(org_id, path)`**
   → `documents_from_context_pack_json` (`context_pack_bridge`)
   → same pipeline as **5.1**.

### 5.3 Project rules

1. **`distill_project_rules_to_workspace(org_id, project_id)`** reads `uploaded_project_docs/` and `runtime_configs/` (or accepts injected text).
2. **`run_project_policy_agent`** (SDK) → merge → **`project_rules.yaml`**.

### 5.4 Pre-code guidance (IDE hook)

1. Optional: **`process_hook_input`** → `HookRequest`.
2. **`build_guidance_payload`** (or **`build_guidance_payload_from_prompt`**)
   → **`run_intent_analyzer_agent`** (SDK)
   → **`load_rules`** for org + project YAML
   → **`select_relevant_rules`** (deterministic shortlist)
   → optionally **`run_guidance_agent`** (SDK) if `use_llm_guidance=True`
   → **`GuidancePayload`**.

**Why two steps (selector + LLM):** Reduce tokens and cost; still allow the model to refine “relevant_rules” and produce natural-language guidance.

### 5.5 Post-code validation

1. **`run_post_generation_validation`** → **`validate_code_against_rules`**
   → rule shortlist → **`run_validation_agent`** (SDK)
   → **`build_validation_output`** → **`ValidationOutput`**.

---

## 6. Facade (`policy_orchestrator.py`)

Thin wrappers for demos or a future HTTP layer:

- `run_phase1_workspace` — ensure dirs; return paths to YAML files.
- `run_org_pipeline` / `run_project_pipeline` — distillation.
- `run_pre_code_pipeline` — guidance from prompt + ids.
- `run_validation_pipeline` — validation from diff + ids.

**Why:** One import surface without pulling every service name into app code.

---

## 7. How `context_pack_builder.py` relates (summary)

- **Not imported** by `policy_intelligence` at startup (avoids heavy deps and API keys for consumers who only use YAML rules).
- **Use when** org policies arrive as **files**; it produces a **single JSON** tuned for LLM consumption.
- **Bridge** `context_pack_bridge.py` turns that JSON into **`documents`** so the **same PolicyDistiller path** as plain text is reused.

---

## 8. Registration outside `A`

`create_policy_intelligence_agents()` in **`project_analysis/helpers/create_agents.py`** exposes the same agent set to any future **meta-orchestrator** or **Task**-based flow without duplicating prompt strings.

---

## 9. Document map (what to read when)

| Need | Read |
|------|------|
| Milestones, contracts, env vars | `info.md` |
| Structure, agents, data flow (this file) | `ARCHITECTURE.md` |
| Test matrix / manual QA | `POLICY_INTELLIGENCE_EDGE_CASES.md` |
| Context pack ingestion details | Docstring + comments in `context_pack_builder.py` |

---

*Last updated to match `backend/ai_engine` layout and `policy_intelligence` modules as of this revision.*
