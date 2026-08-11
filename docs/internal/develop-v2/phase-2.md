# Phase 2 — Implementation Reference (IDE Hooks: Pre- + Post-Generation)

This document is the **single source of truth** for what Phase 2 implements in code: the `backend/ai_engine/phase2/` package, how it composes Phase 1 policy agents and the Phase 1B rules engine, and how IDE-facing flows behave end-to-end.

**Related:** [Phase-1.md](./Phase-1.md) (workspace layout, YAML rules, `rules_engine` accessor).

**Constraints verified from code:** No Phase 1 or Phase 1B modules were modified to add Phase 2; Phase 2 is additive under `backend/ai_engine/phase2/`.

---

## 1. System overview (Phase 2)

### 1.1 What Phase 2 adds

Phase 2 provides **two orchestrated call paths** for AI IDE integration:

| Flow | Entry point | Purpose |
|------|-------------|---------|
| **Pre-generation** | `phase2.orchestrators.pre_generation.run_pre_generation` | Before the coding model runs: normalize hook payload → extract **intent** → load **combined org + project rules** → optional **LLM guidance** → return a **`GuidanceResponse`**. |
| **Post-generation** | `phase2.orchestrators.post_generation.run_post_generation` | After code is produced: normalize payload → **parse diff** → load combined rules → **narrow rules** (files + keywords) → **LLM validation** → return a **`ValidationResponse`**. |

Architecturally:

```text
                    ┌─────────────────────────────────────┐
                    │  Phase 1: policy_intelligence       │
                    │  (SDK runners + agent prompts)      │
                    │  intent_analyzer / guidance_agent   │
                    │  / validation_agent                 │
                    └──────────────▲──────────────────────┘
                                   │ wraps
┌──────────────┐    ┌──────────────┴──────────────┐    ┌─────────────────────┐
│ IDE hook     │───▶│  backend/ai_engine/phase2/ │───▶│ Phase 1B: rules_engine │
│ (dict JSON)  │    │  hooks / agents /          │    │ get_combined_rules   │
└──────────────┘    │  orchestrators             │    └─────────────────────┘
                    └────────────────────────────┘
```

Phase 2 does **not** re-implement LLM prompts. It **calls** Phase 1 runners (`run_intent_analyzer_agent`, `run_guidance_agent`, `run_validation_agent`) via `policy_intelligence.sdk_runner`, which loads definitions from `policy_intelligence.agent_definitions.create_policy_intelligence_agents()`.

### 1.2 How it connects to Phase 1

- **Rules on disk** — Same artifacts as Phase 1: `org_rules.yaml`, `project_rules.yaml` under `organisation_workspace/` (see Phase-1.md). Phase 2 loads them through **`rules_engine.accessor.get_combined_rules(org_id, project_id)`** (project rule `id` overrides org when merged).
- **Agents** — Intent, guidance, and validation **behavior and prompts** live in `policy_intelligence/agent_helpers/` and are executed by modules in `policy_intelligence/` (e.g. `intent_analyzer_agent.py`). Phase 2 adds thin **wrappers** under `phase2/agents/` that add accessor-based loading, file filtering, and error tuples.
- **Orchestration pattern** — Similar in spirit to `project_analysis`’s staged pipeline (single responsibility per stage, structured outputs), but Phase 2 is **standalone**: it does not import `meta_orchestrator_agent` or `create_project_analysis_agents`. Policy agents are registered in **`policy_intelligence.agent_definitions`**, not in `project_analysis/helpers/create_agents.py` (that file only defines project/PR analysis agents).

---

## 2. Dependency on Phase 1 (critical)

### 2.1 What Phase 2 consumes

| Artifact / module | Role in Phase 2 |
|-------------------|-----------------|
| `organisation_workspace/<org_id>/rules/org_rules.yaml` | Read indirectly via `get_combined_rules` |
| `organisation_workspace/<org_id>/project_workspace/<project_id>/rules/project_rules.yaml` | Same |
| `rules_engine.accessor.get_combined_rules` | Single entry for merged, validated `RuleRecord` lists + `errors` |
| `policy_intelligence.rule_selector.select_relevant_rules` | Keyword + severity scoring on `IntentOutput` (after optional file filter) |
| `policy_intelligence.intent_analyzer_agent.run_intent_analyzer_agent` | JSON intent extraction |
| `policy_intelligence.guidance_agent.run_guidance_agent` | JSON guidance + `relevant_rules` |
| `policy_intelligence.validation_agent.run_validation_agent` + `validation_output_builder.build_validation_output` | JSON → `ValidationOutput` |
| `policy_intelligence.rules_schema` | `IntentOutput`, `GuidancePayload`, `ValidationOutput`, `RuleRecord` |

### 2.2 Assumptions Phase 2 makes

- **`org_id` and `project_id`** identify the workspace subtree; rules files may be missing (accessor surfaces errors; wrappers degrade gracefully).
- **Rule shape** matches `RuleRecord` / Phase 1 YAML contract (see Phase-1.md). Phase 2’s file matcher uses **`applies_to`** as `fnmatch` patterns.
- **`claude_agent_sdk`** is available when LLM paths run; wrappers catch failures and return fallbacks.

### 2.3 What must not change in Phase 1 (without coordinating Phase 2)

- **SDK runner contract** — `run_policy_intelligence_agent(agent_key=..., user_message=...)` and JSON parsing via `parse_json_object`.
- **Agent keys** — `"intent_analyzer"`, `"guidance_agent"`, `"validation_agent"` and their **output JSON shapes** expected by Phase 2 wrappers.
- **`rules_engine` accessor semantics** — merge-by-`id`, `RulesResponse.errors`, stable `RuleRecord` fields.

---

## 3. Agents (Phase 1 runners + Phase 2 wrappers)

Phase 2 **does not define new Claude Agent SDK agents**. The table below maps **logical names** to **Phase 1 modules** and **Phase 2 wrapper** behavior.

### 3.1 IntentAnalyzerAgent

| | |
|--|--|
| **Phase 1 module** | `policy_intelligence/intent_analyzer_agent.py` → `run_intent_analyzer_agent` |
| **Phase 2 wrapper** | `phase2/agents/intent_analyzer.py` → `extract_intent` |
| **Purpose** | Turn a free-text IDE prompt into structured **`IntentOutput`**: `intent`, `entities`, `risk_areas`. |
| **Input** | `user_prompt: str`; optional `cwd`, `model`. User message to SDK: `f"user_prompt:\n{user_prompt}"`. |
| **Output** | `IntentOutput`; Phase 2 returns `(IntentOutput, list[str])` — second element is error strings. |
| **On failure** | Phase 2 catches exceptions and returns `IntentOutput(intent=user_prompt[:500], entities=[], risk_areas=[])` plus an error message. |
| **Prompt** | `agent_helpers/intent_analyzer.py` — JSON only: `intent`, `entities`, `risk_areas`. |
| **Default model** | `claude-opus-4-5` (overridable via `POLICY_INTELLIGENCE_MODEL_INTENT_ANALYZER` / `model=` / `POLICY_INTELLIGENCE_SDK_MODEL`). |

### 3.2 GuidanceAgent

| | |
|--|--|
| **Phase 1 module** | `policy_intelligence/guidance_agent.py` → `run_guidance_agent` |
| **Phase 2 wrapper** | `phase2/agents/guidance_agent.py` → `generate_guidance` |
| **Purpose** | From intent + rules, produce **`relevant_rules`** (full rule dicts) and **`guidance`** (short imperative lines). Prompt instructs: copy rules from input only; cap 25 relevant rules. |
| **Input (SDK)** | JSON user message: `intent`, `risk_areas`, `org_rules`, `project_rules` (each list capped at 200 dicts in Phase 1 runner). |
| **Phase 2 behavior** | Loads rules via **`get_combined_rules`**, applies **`filter_rules_by_files`**, then **`select_relevant_rules`** (max 25, `min_score=0.0`). If `use_llm_guidance` is False or no rules selected: returns **`GuidancePayload`** with `guidance=[]` and selected rule dicts. If LLM runs: passes **all** combined rule dicts as **`org_rules`** and **`project_rules=[]`** to `run_guidance_agent` (merged set is flattened into one list for the agent API). |
| **Output** | `GuidancePayload` (`policy_intelligence.rules_schema`); Phase 2 returns `(GuidancePayload, errors)`. |
| **Fallback** | On LLM failure: `relevant_rules` from selector + up to 2 `guidance` strings per selected rule from rule records. |
| **Prompt** | `agent_helpers/guidance_agent.py`. |
| **Default model** | `claude-opus-4-5`. |

### 3.3 ValidationAgent (post-generation “rule validator”)

| | |
|--|--|
| **Phase 1 module** | `policy_intelligence/validation_agent.py` → `run_validation_agent` |
| **Phase 2 wrapper** | `phase2/agents/rule_validator_agent.py` → `validate_against_rules` |
| **Purpose** | Given **selected rule dicts** + **code/diff text**, emit `follows_rules`, `violations`, `suggestions`. |
| **Input (SDK)** | `rules_context` (max 300 dicts), `code_or_diff` (max **200,000** chars). Phase 2 passes **`diff.raw_text`** (truncated diff string from normalizer, max 200k at parse time). |
| **Phase 2 behavior** | `get_combined_rules` → `filter_rules_by_files` using **`NormalizedDiff.file_paths`** → `IntentOutput(intent=intent_hint or "code change")` → `select_relevant_rules` (max **40**, `min_score=0.0`) → `run_validation_agent` → `build_validation_output`. |
| **Output** | `ValidationOutput` dataclass; Phase 2 returns `(ValidationOutput, errors)`. |
| **Fallback** | On rule load failure: `follows_rules=True`, suggestion text about missing rules. On agent failure: `follows_rules=True`, suggestion to review manually. |
| **Prompt** | `agent_helpers/validation_agent.py` — violations include `rule_id`, `detail`, `severity`. |
| **Default model** | `claude-haiku-4-5`. |

### 3.4 Naming note

`phase2/agents/rule_validator_agent.py` is a **wrapper**, not a new SDK agent registration. The registered agent key remains **`validation_agent`**.

---

## 4. Pre-generation flow (hook before code)

**Entry:** `run_pre_generation(payload, cwd=..., model=..., use_llm_guidance=True)`
**Payload:** dict or `PreHookPayload` — expects `user_prompt`, `org_id`, `project_id`; optional `files`, `repository`, `metadata`.

| Step | Component | What happens |
|------|-----------|--------------|
| 1 | `process_pre_hook` | Dict → `PreHookPayload` (trim strings, parse `files` as `FileContext` or raw strings). |
| 2 | Validation | If missing `org_id` / `project_id` / empty `user_prompt`, return **`GuidanceResponse`** with errors and empty rules/guidance. |
| 3 | `extract_intent` | `run_intent_analyzer_agent` → `IntentOutput`; errors appended on failure. |
| 4 | `generate_guidance` | `get_combined_rules` → extend `errors` with accessor messages → `filter_rules_by_files` if `hook.file_paths` → `select_relevant_rules(intent, file_filtered, [], max_rules=25)` → optional `run_guidance_agent`. |
| 5 | Response | **`GuidanceResponse`**: `intent`, `relevant_rules`, `guidance`, `rule_count=len(relevant_rules)`, `errors`. |

**Data transformations:** Raw JSON → typed payload → `IntentOutput` → `RuleRecord` lists → dicts for JSON / response → optional LLM refines `relevant_rules` + `guidance` lines.

**IDE receives:** Serialize via **`GuidanceResponse.to_dict()`** — includes `has_guidance` boolean; always includes **`errors`** list (may be empty).

---

## 5. Post-generation flow (hook after code)

**Entry:** `run_post_generation(payload, cwd=..., model=...)`
**Payload:** dict or `PostHookPayload` — expects `diff` (or aliases `code_or_diff` / `code`), `org_id`, `project_id`; optional `intent_hint`, `files`, `metadata`.

| Step | Component | What happens |
|------|-----------|--------------|
| 1 | `process_post_hook` | Dict → `PostHookPayload`. |
| 2 | Validation | Empty `diff` → **`ValidationResponse`** with `follows_rules=True`, empty violations/suggestions, **`errors`** (e.g. `"Empty diff"`). |
| 3 | `normalize_diff` | Parse unified diff → `NormalizedDiff` (files, hunks, `raw_text`, `truncated` if >200k chars). Non-unified input becomes a single synthetic file **`(inline)`**. |
| 4 | File paths | Use `diff.file_paths`; if empty but hook supplied `files`, use **`hook.file_paths`**. |
| 5 | `validate_against_rules` | Load rules → file filter → keyword select (40 rules) → `run_validation_agent` with **`diff.raw_text`**. |
| 6 | Response | **`ValidationResponse`**: `follows_rules`, `violations` / `suggestions` as **dicts** (`asdict` of dataclasses), `files_analyzed`, **`rule_count`** (see §7.2), `errors`. |

**Violation detection:** Heuristic + LLM judgment per `validation_agent` prompt; `build_validation_output` forces `follows_rules=False` if any violations exist.

---

## 6. Data contracts

### 6.1 Phase 1 canonical types (`policy_intelligence.rules_schema`)

These are the **stable contracts** shared with other layers:

**GuidancePayload** (used inside Phase 2 before wrapping):

```json
{
  "intent": "string",
  "relevant_rules": [ { "...": "full RuleRecord-shaped dict" } ],
  "guidance": [ "imperative line 1", "line 2" ]
}
```

**ValidationOutput** (Phase 1 dataclass → Phase 2 serializes to dicts in `ValidationResponse`):

```json
{
  "follows_rules": true,
  "violations": [
    { "rule_id": "string", "detail": "string", "severity": "low|medium|high" }
  ],
  "suggestions": [
    { "text": "string", "related_rule_ids": ["..."] }
  ]
}
```

**IntentOutput:**

```json
{
  "intent": "string",
  "entities": ["..."],
  "risk_areas": ["..."]
}
```

**Stability:** Field names and meanings for `GuidancePayload`, `ValidationOutput`, and `IntentOutput` should remain stable for IDE clients and any future API layer. Changing them requires versioning or coordinated updates.

### 6.2 Phase 2 orchestrator responses

**GuidanceResponse** (`phase2/schemas/guidance.py`) — what **`run_pre_generation`** returns:

| Field | Meaning |
|-------|---------|
| `intent` | String (from guidance payload / analyzer) |
| `relevant_rules` | List of rule dicts |
| `guidance` | List of short strings |
| `rule_count` | `len(relevant_rules)` |
| `errors` | Non-fatal pipeline errors (missing ids, SDK failures, rule load messages) |

**ValidationResponse** (`phase2/schemas/validation.py`) — what **`run_post_generation`** returns:

| Field | Meaning |
|-------|---------|
| `follows_rules` | Boolean |
| `violations` | List of dicts (same shape as `ValidationViolation` as dict) |
| `suggestions` | List of dicts (same shape as `ValidationSuggestion` as dict) |
| `files_analyzed` | Paths from diff (or hook files if diff had no paths) |
| `rule_count` | **Currently always `0`** in `post_generation.py` (placeholder; not populated from selected rule count) |
| `errors` | Pipeline errors |

**Implementation note:** `ValidationResponse.rule_count` is not yet wired to the number of rules passed to the validation agent; consumers should treat it as reserved or use `len(violations)` / internal metrics until populated.

---

## 7. Module breakdown (`backend/ai_engine/phase2/`)

| Area | Purpose | Key files |
|------|---------|-----------|
| **`schemas/`** | Typed hook I/O and orchestrator responses | `hook_payloads.py` (`PreHookPayload`, `PostHookPayload`, `FileContext`), `guidance.py` (`GuidanceResponse`), `validation.py` (`ValidationResponse`) |
| **`hooks/`** | Normalize IDE dicts; parse diffs | `input_processor.py` (`process_pre_hook`, `process_post_hook`), `diff_normalizer.py` (`normalize_diff`, `NormalizedDiff`, `FileDiff`, `DiffHunk`, 200k cap) |
| **`agents/`** | Thin wrappers over Phase 1 + accessor | `intent_analyzer.py`, `guidance_agent.py`, `rule_validator_agent.py` |
| **`orchestrators/`** | Single entrypoints for IDE | `pre_generation.py` (`run_pre_generation`), `post_generation.py` (`run_post_generation`) |
| **`utils/`** | Cross-cutting helpers | `rule_matcher.py` (`filter_rules_by_files` via `fnmatch`) |

---

## 8. End-to-end data flow

```text
Developer prompt
       │
       ▼
  run_pre_generation
       │
       ├─▶ IntentOutput (intent, entities, risk_areas)
       ├─▶ get_combined_rules ──▶ RuleRecord[] (+ errors)
       ├─▶ filter_rules_by_files (optional)
       ├─▶ select_relevant_rules
       └─▶ GuidanceAgent (optional) ──▶ GuidanceResponse
       │
       ▼
  [IDE / model generates code]
       │
       ▼
  Generated diff text
       │
       ▼
  run_post_generation
       │
       ├─▶ normalize_diff ──▶ file paths + raw_text
       ├─▶ get_combined_rules
       ├─▶ filter_rules_by_files + select_relevant_rules
       └─▶ ValidationAgent ──▶ ValidationResponse
```

---

## 9. Design decisions (from code)

| Decision | Rationale |
|----------|-----------|
| **Intent separate from guidance** | Intent is fast to reason about and feeds both keyword rule selection and the guidance LLM; keeps concerns testable. |
| **Guidance is rule-driven** | Prompt forbids inventing rules; guidance lines are anchored in org/project policy YAML. |
| **Validation after generation** | Only then is there concrete code/diff to compare against obligations; pre-hook cannot validate code that does not exist yet. |
| **Accessor instead of `yaml_store` directly** | Centralizes merge semantics, validation errors, and future caching boundaries. |
| **File filter before keyword selector** | Reduces noise when many rules exist; empty `applies_to` rules remain global. |
| **Validation uses raw diff string** | Matches Phase 1 `run_validation_agent` contract; structured diff is for **path extraction** and metadata. |
| **Errors collected, not raised** | IDE integrations get a consistent response object even when LLM or files fail. |

---

## 10. Limitations and edge cases

| Area | Behavior / risk |
|------|-----------------|
| **Intent quality** | Depends on `IntentAnalyzerAgent`; fallback truncates prompt to 500 chars as intent. |
| **Keyword rule selection** | `select_relevant_rules` uses token overlap + severity boost; weak intent → fallback to highest-severity rules (see Phase 1 `rule_selector.py`). |
| **File patterns** | `applies_to` is matched with **`fnmatch`**, not regex; complex patterns may not match as authors expect. |
| **Guidance agent project_rules=[]** | Combined rules are passed entirely via `org_rules` parameter to match the existing Phase 1 runner signature; source separation is **not** passed separately to the LLM (merge already applied in accessor). |
| **Diff formats** | Non-unified diffs are treated as a single inline file `(inline)`; binary or word-level diffs are not specialized. |
| **Validation LLM** | May false negative/positive; prompt asks to return `follows_rules: true` with empty violations when evidence is insufficient. |
| **Performance** | No caching; each call re-reads rules and may invoke three LLM stages (pre) or one (post). Diff capped at 200k chars; validation agent truncates at 200k. |
| **`ValidationResponse.rule_count`** | Currently **0**; do not rely on it until implemented. |

---

## 11. Phase 3 readiness

### 11.1 How Phase 3 can build on Phase 2

| Integration | Use |
|-------------|-----|
| **HTTP / FastAPI** | Wrap `run_pre_generation` / `run_post_generation`; map JSON body ↔ dict payloads; return `to_dict()` responses. |
| **PR / Slack / monitoring** | Reuse `GuidanceResponse.to_dict()` and `ValidationResponse.to_dict()`; add correlation IDs in `metadata` on payloads. |
| **Project Analysis** | Keep separate; do not merge orchestrators into `meta_orchestrator_agent` without an explicit product decision. |
| **Hardening** | Populate `rule_count` on post-generation; add caching of `get_combined_rules` by `(org_id, project_id, mtime)`; async wrappers if the API is high-QPS. |

### 11.2 Stable vs evolving

| Stable | Evolving |
|--------|----------|
| `GuidancePayload` / `ValidationOutput` field names in Phase 1 schema | Prompt text, model defaults, caps (200/300 rules, 200k diff) |
| Orchestrator function names and payload shapes | Exact error message strings |
| `rules_engine` accessor behavior | Whether guidance LLM receives split org vs project arrays |

---

## Appendix A — Environment and SDK (reference)

- **Runner:** `policy_intelligence.sdk_runner.run_policy_intelligence_agent`
- **Agent map:** `policy_intelligence.agent_definitions.create_policy_intelligence_agents()`
- **Overrides:** `POLICY_INTELLIGENCE_MODEL_<AGENT_KEY>`, `POLICY_INTELLIGENCE_SDK_MODEL`, `ORG_WORKSPACE_ROOT`

---

## Appendix B — Implementation session notes (preserved)

The following bullets summarize the original Phase 2 implementation pass and remain accurate unless superseded by sections above.

### Key discovery

Phase 1 (`policy_intelligence/`) already contained working runners for intent, guidance, and validation. Phase 2 **does not duplicate** them; it adds:

1. **Rules engine accessor integration** — `get_combined_rules` with structured errors.
2. **Diff parsing** — `NormalizedDiff` for files/hunks/paths.
3. **File-aware rule filtering** — `fnmatch` on `applies_to` before keyword selection.

### Files created (tree)

```
backend/ai_engine/phase2/
├── __init__.py
├── schemas/
│   ├── __init__.py
│   ├── hook_payloads.py
│   ├── guidance.py
│   └── validation.py
├── hooks/
│   ├── __init__.py
│   ├── input_processor.py
│   └── diff_normalizer.py
├── agents/
│   ├── __init__.py
│   ├── intent_analyzer.py
│   ├── guidance_agent.py
│   └── rule_validator_agent.py
├── orchestrators/
│   ├── __init__.py
│   ├── pre_generation.py
│   └── post_generation.py
└── utils/
    ├── __init__.py
    └── rule_matcher.py
```

### Original decisions (aligned with §9)

Compose Phase 1; accessor over raw paths; errors accumulated; file-aware filtering; structured diff for paths while LLM still sees raw text.

### Original assumptions

`backend/ai_engine/` on `PYTHONPATH`; `claude_agent_sdk` for LLM paths; agents registered in `policy_intelligence.agent_definitions`.

---

*Last updated from codebase: `phase2/` orchestrators, agents, hooks, schemas, and `policy_intelligence` agent runners.*
