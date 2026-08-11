# Policy + Intelligence Layer — Architecture & Sequential Plan

**Read this file first** when adding agents or services for this layer.

## Implementation package (code)

| Location | Purpose |
|----------|---------|
| `backend/ai_engine/policy_intelligence/` | Phases 0–6: schemas, workspace, YAML I/O, agents, services, orchestrator facade |
| `backend/ai_engine/context_pack_builder.py` | Optional upstream: documents → `org_context_pack.json` (see `context_pack_bridge.py`) |
| `backend/project_analysis/helpers/create_agents.py` | Registers SDK agents via `create_policy_intelligence_agents()` |
| `backend/ai_engine/POLICY_INTELLIGENCE_EDGE_CASES.md` | Edge-case checklist for QA and integration tests |
| `backend/ai_engine/ARCHITECTURE.md` | System architecture: how modules and agents connect |

**Environment (optional):**

- `ORG_WORKSPACE_ROOT` — defaults to `organisation_workspace` under process CWD
- `POLICY_INTELLIGENCE_SDK_MODEL` — optional global override for the SDK session model (normally each agent uses its own default below)
- Per-agent model overrides: `POLICY_INTELLIGENCE_MODEL_POLICY_DISTILLER`, `POLICY_INTELLIGENCE_MODEL_PROJECT_POLICY`, `POLICY_INTELLIGENCE_MODEL_INTENT_ANALYZER`, `POLICY_INTELLIGENCE_MODEL_GUIDANCE_AGENT`, `POLICY_INTELLIGENCE_MODEL_VALIDATION_AGENT`
- **Built-in defaults:** PolicyDistiller + ProjectPolicy → `claude-sonnet-4-5`; IntentAnalyzer + GuidanceAgent → `claude-opus-4-5`; ValidationAgent → `claude-haiku-4-5`

**Registration:** `from project_analysis.helpers.create_agents import create_policy_intelligence_agents`

This document describes **Agent A** scope: policy distillation, `rules.yaml` generation, intent extraction, guidance injection, and (per full platform plan) post-generation validation contracts. Execution in code follows the **phased module list** in section 6 below.

---

## 1. Ownership (Agent A)

Agent A owns:

- **Policy Distillation Engine** — documents → structured rules
- **rules.yaml generation** — org- and project-level artifacts
- **Intent extraction** — from user prompts (IDE hooks)
- **Guidance injection** — intent + rules → actionable guidance

---

## 2. Interface contracts (critical, shared)

These shapes are shared across layers and should stay stable early.

### Artifacts on disk

| Artifact | Role |
|----------|------|
| `org_rules.yaml` | Organization-wide distilled rules |
| `project_rules.yaml` | Project-specific distilled rules |

### GuidancePayload (JSON)

```json
{
  "intent": "...",
  "relevant_rules": [],
  "guidance": []
}
```

### ValidationOutput (JSON) — consumed by validation layer / Agent B

```json
{
  "follows_rules": true,
  "violations": [],
  "suggestions": []
}
```

*The `policy_intelligence` package implements producers for this contract (`post_generation_validation_service`); other services may consume or extend it (Agent B integration).*

---

## 3. Mental model: four layers

1. **Policy layer** — Upload → agents → `org_rules.yaml`, `project_rules.yaml`
2. **Pre-generation intelligence** — Hook request → intent → rule selection → guidance (`hook_input_processor`, `guidance_service`)
3. **Post-generation validation** — Code diff → rule validation → `ValidationOutput` (`post_generation_validation_service`)
4. **System-level reasoning** *(existing)* — Project analysis baseline, PR / threat evolution

---

## 4. Parallelization (high level)

- **Agent A (this document):** policy distillation, YAML rules, intent, guidance.
- **Agent B (separate branch):** validation integration, `ValidationOutput` producers/consumers.

**Merge discipline:** freeze shared schemas first; integrate agents via orchestrator; strict module ownership to avoid conflicts.

---

## 5. Sequential execution plan (detailed)

Execute milestones **in order** below. Each step assumes the previous one’s outputs exist.

---

### Phase 1 — Foundation (files + rule engine)

**Goal:** Working pipeline: **docs → processing → `rules.yaml`**.

---

#### Step 1 — Milestone 1.1 — Organization workspace structure (Task A1)

**Objective:** Establish on-disk layout for orgs and projects.

**Base path:** `organisation_workspace/`

**Required structure:**

```text
organisation_workspace/
  └── <org_id>/
      ├── uploaded_docs/
      ├── rules/
      │   └── org_rules.yaml
      └── project_workspace/
          └── <project_id>/
              ├── .claude/
              ├── analysis/
              ├── repos/
              ├── runtime_configs/
              ├── uploaded_project_docs/
              └── rules/
                  └── project_rules.yaml
```

**Rules:**

- Additive only: create missing folders; do not break existing flows.
- Do not modify existing project analysis logic.
- Deliverable: **workspace manager** (Python) that ensures this tree exists for a given `org_id` / `project_id`.

**Exit criteria:** Calling the manager for a new org/project yields a valid tree and placeholder paths for rules files.

---

#### Step 2 — Milestone 1.2 — Policy distillation engine (Task A2)

**Objective:** Turn uploaded organizational documents into **`organisation_workspace/<org_id>/rules/org_rules.yaml`**.

**Inputs:**

- `org_id`
- List of documents (paths and/or text content, per implementation)

**Outputs:**

- Merged, deduplicated **`org_rules.yaml`**

**YAML shape (per rule):**

```yaml
rules:
  - id: rule_1
    title: ...
    description: ...
    severity: high
    applies_to: [code, api]
    patterns: []
    anti_patterns: []
    guidance: []
```

**Requirements:**

- Use **Claude Agent SDK** (per org standards: `create_agents.py`, orchestration patterns, `agent_helpers` — do not invent a parallel agent framework).
- Extract structured rules (security, best practices, compliance-style constraints).
- Merge and deduplicate (e.g. by stable id / title / normalized description).
- Emit **valid YAML**.

**Agent name (design target):** `PolicyDistillerAgent`

**Deliverables:**

- Agent definition + prompt template
- YAML writer utility
- End-to-end callable entrypoint: documents in → `org_rules.yaml` written

**Exit criteria:** Given sample org docs, `org_rules.yaml` validates and loads; duplicates are collapsed per policy.

---

#### Step 3 — Milestone 1.3 — Project rule engine (Task A3)

**Objective:** Generate **`project_workspace/<project_id>/rules/project_rules.yaml`**.

**Inputs:**

- Project docs (`uploaded_project_docs/`, etc.)
- Runtime configs (`runtime_configs/`)
- Optional: repo-derived signals

**Outputs:**

- **`project_rules.yaml`** (same schema family as org rules, emphasis on system-specific risks)

**Requirements:**

- **Extend** policy distillation logic (shared helpers, not a forked second system).
- Focus extraction on **system-specific** risks and constraints.

**Agent name (design target):** `ProjectPolicyAgent`

**Deliverable:** Python module callable with `org_id`, `project_id`, and inputs above.

**Exit criteria:** Project rules file exists, merges cleanly with org rules conceptually (org = baseline, project = overlay).

---

### Phase 2 — Pre-code intelligence (hook-facing)

**Goal:** From a **user prompt** and loaded rules, produce **GuidancePayload**.

**Hook shaping:** `hook_input_processor.py` builds a stable `HookRequest` from `user_prompt`, `org_id`, and `project_id` (stdlib only). Callers may also invoke `guidance_service` with raw strings.

---

#### Step 4 — Milestone 2.2 — Intent extraction (Task A4)

**Objective:** Extract structured intent from the user prompt (e.g. IDE hook).

**Input:**

```json
{ "user_prompt": "..." }
```

**Output:**

```json
{
  "intent": "...",
  "entities": [],
  "risk_areas": []
}
```

**Requirements:**

- **Claude Agent SDK**, wired like other agents (`create_agents.py`, `agent_helpers`).
- Lightweight, fast, and as deterministic as the stack allows (temperature, prompts, JSON schema).

**Agent name:** `IntentAnalyzerAgent`

**Deliverable:** Agent implementation + single public function: `user_prompt` → JSON above.

**Exit criteria:** Stable JSON keys; empty arrays when unknown; intent string non-empty for normal prompts.

---

#### Step 5 — Milestone 2.3 — Guidance generator (Task A5)

**Objective:** Map **intent** + **org_rules** + **project_rules** → **GuidancePayload**.

**Inputs:**

- `intent` (string, from Step 4)
- `org_rules.yaml` (parsed or path)
- `project_rules.yaml` (parsed or path)

**Output:** **GuidancePayload**

```json
{
  "intent": "...",
  "relevant_rules": [],
  "guidance": []
}
```

**Behavior:**

- Select **only** rules relevant to intent and risk_areas (when available from Step 4).
- Produce **actionable** guidance strings (checklists, constraints, “do / don’t”).

**Agent name:** `GuidanceAgent`

**Deliverable:** Python module: load YAMLs + intent → GuidancePayload.

**Exit criteria:** Downstream consumer can inject `guidance` and `relevant_rules` into a coding agent context without manual curation.

---

## 6. Module map (`backend/ai_engine/policy_intelligence/`)

| Phase | Module | Role |
|-------|--------|------|
| 0 | `rules_schema.py` | `RuleRecord`, `IntentOutput`, `GuidancePayload`, `ValidationOutput`, validation helpers |
| 1 | `workspace_manager.py` | `ensure_org_workspace`, `ensure_project_workspace`, rule paths |
| 1 | `yaml_store.py` | `load_yaml` / `save_yaml` with rules validation |
| 2 | `agent_helpers/*.py` | Prompt + description contracts |
| 2 | `sdk_runner.py` | Claude Agent SDK: `ClaudeAgentOptions(agents=…)` from `agent_definitions` + `ClaudeSDKClient`; active agent prompt as `system_prompt` |
| 2 | `policy_distiller_agent.py` | Org distiller (no I/O) |
| 2 | `rule_merge_service.py` | Dedup / merge |
| 2 | `policy_distillation_service.py` | Orchestrates org YAML write |
| 2 | `context_pack_bridge.py` | Optional: `org_context_pack.json` → distiller documents |
| 3 | `project_policy_agent.py` | Project distiller (no I/O) |
| 3 | `project_policy_service.py` | Orchestrates project YAML write |
| 4 | `hook_input_processor.py` | `HookRequest` / `process_hook_input` |
| 4 | `intent_analyzer_agent.py` | Intent SDK agent |
| 4 | `rule_selector.py` | Deterministic shortlist |
| 4 | `guidance_agent.py` | Guidance SDK agent |
| 4 | `guidance_service.py` | End-to-end `GuidancePayload` |
| 5 | `validation_agent.py` | Validation SDK agent |
| 5 | `validation_output_builder.py` | JSON → `ValidationOutput` |
| 5 | `rule_validation_service.py` | Load rules + run validation agent |
| 5 | `post_generation_validation_service.py` | Facade |
| 6 | `agent_definitions.py` | `AgentDefinition` map |
| 6 | `policy_orchestrator.py` | Thin facades for demos/tests |
| 6 | `project_analysis/helpers/create_agents.py` | `create_policy_intelligence_agents()` |

Runtime intelligence uses **`claude_agent_sdk`** (`ClaudeAgentOptions` + `ClaudeSDKClient`) with prompts aligned to `AgentDefinition` entries.

---

## 7. Agent roster (Agent A)

| Agent | Responsibility |
|-------|------------------|
| **PolicyDistillerAgent** | Docs → rule JSON (service writes YAML) |
| **ProjectPolicyAgent** | Project inputs → rule JSON |
| **IntentAnalyzerAgent** | `user_prompt` → intent / entities / risk_areas |
| **GuidanceAgent** | Intent + rules → guidance + relevant rules |
| **ValidationAgent** | Code/diff + rules → violations / suggestions |

**Orchestration:**

- Register definitions with **`create_policy_intelligence_agents()`** in `create_agents.py`.
- **Execution:** each agent run goes through **`sdk_runner.run_policy_intelligence_agent(agent_key=…)`**, which passes the full **`AgentDefinition`** map into **`ClaudeAgentOptions.agents`** and sets **`system_prompt`** to the active agent’s **`AgentDefinition.prompt`** (Claude Agent SDK — not raw REST/Anthropic client).
- Optional coordination via **`meta_orchestrator_agent.py`** (not wired automatically yet).
- Prompt source of truth: **`policy_intelligence/agent_helpers/`** (imported into **`agent_definitions.py`**).

---

## 8. Git branching (suggested)

| Track | Branch |
|-------|--------|
| Agent A | `feature/policy-intelligence` |
| Agent B (validation) | `feature/validation-integration` or `feature/validation-integration-agents` |

**PR strategy:** one milestone ≈ one PR; merge Phase 1 before heavy Phase 2 + validation parallel work.

---

## 9. Execution discipline

- Additive-only changes; no breaking existing analysis pipelines.
- Small, testable modules with clear inputs/outputs.
- Shared schemas frozen before wide integration.

---

## 10. Session report template (mandatory per milestone)

```markdown
# Agent Session Report

## Agent name
(e.g. PolicyDistillerAgent)

## Work done
- …

## Files created
- …

## Design decisions
- …

## Assumptions
- …

## Limitations
- …

## TODO
- …
```

---

## 11. Out of scope / follow-ups

- Wiring **Policy + Intelligence** into **`meta_orchestrator_agent.py`** (shared multi-stage run) — add only when product flow is defined.
- Changes to existing **project analysis** or **PR threat** pipelines beyond `create_agents.py` registration.

---

*End of plan — implementation under `backend/ai_engine/policy_intelligence/`.*
