# Phase 1 — Implementation Reference (Agent A + Rules Engine)

This document describes **what is actually implemented** under `backend/ai_engine/` today: policy distillation agents, workspace-backed YAML artifacts, and the **rules engine** (loader, validator, accessor). It is written for **Phase 2** engineers who need contracts, file layout, and data flows without spelunking the codebase.

**Sources of truth in code:** `policy_intelligence/`, `rules_engine/`, `workspace_manager.py`, `rules_schema.py`, `yaml_store.py`, `rule_merge_service.py`, `policy_distillation_service.py`, `project_policy_service.py`, `sdk_runner.py`, `agent_helpers/policy_distiller.py`, `agent_helpers/project_policy.py`.

---

## 1. System overview (implemented)

Phase 1 delivers a **policy + rules pipeline** that:

1. **Generates** structured rules as JSON from LLM agents (**PolicyDistillerAgent**, **ProjectPolicyAgent**), then normalizes, deduplicates, validates, and **persists** them as YAML on disk (`org_rules.yaml`, `project_rules.yaml`).
2. **Consumes** those YAML files through a separate **rules engine** module: **load** → **validate (structured)** → **access APIs** with optional **org + project merge** and **source attribution**.

**How the pieces connect**

```text
Documents / workspace text
        │
        ▼
policy_distiller_agent.run_policy_distiller_agent  ──► JSON { "rules": [...] }
project_policy_agent.run_project_policy_agent      ──► JSON { "rules": [...] }
        │
        ▼
rule_merge_service (dedupe / merge with existing)
        │
        ▼
yaml_store.save_rules ──► org_rules.yaml / project_rules.yaml
        │
        ▼
rules_engine.loader ──► rules_engine.validator ──► rules_engine.accessor
        (read)              (structured errors)        (get_org_rules / get_project_rules / get_combined_rules)
```

**Not in scope for this doc:** Project Analysis / PR Analysis orchestrators; FastAPI routes for rules (unless added later). Other Policy + Intelligence agents (**IntentAnalyzer**, **GuidanceAgent**, **ValidationAgent**) exist under `policy_intelligence/` but are **not** the distillation path documented in the “agent implementations” section below (that section focuses on the two distillation agents as requested).

---

## 2. Actual file structure

### 2.1 Organisation workspace on disk

Created at runtime by `policy_intelligence.workspace_manager` (not committed to the repo). Base directory:

| Resolution | Code |
|------------|------|
| Default | `organisation_workspace/` under the process **current working directory** |
| Override | Environment variable `ORG_WORKSPACE_ROOT` (resolved path) |

**Layout (as created by `ensure_org_workspace` / `ensure_project_workspace`):**

```text
<ORG_WORKSPACE_ROOT>/
└── <org_id>/
    ├── uploaded_docs/                 # org-level uploads (consumed by callers building document lists)
    ├── rules/
    │   └── org_rules.yaml             # written by distill_org_rules_to_workspace
    └── project_workspace/
        └── <project_id>/
            ├── .claude/
            ├── analysis/
            ├── repos/
            ├── runtime_configs/       # text aggregated for ProjectPolicyAgent (up to cap in agent)
            ├── uploaded_project_docs/ # project docs (globbed, file-capped)
            └── rules/
                └── project_rules.yaml # written by distill_project_rules_to_workspace
```

**Path helpers:** `org_rules_path(org_id)`, `project_rules_path(org_id, project_id)` return the absolute paths above and ensure parent dirs exist.

### 2.2 `backend/ai_engine/` — Agent A and rules engine

| Path | Role |
|------|------|
| `backend/ai_engine/policy_intelligence/` | Schemas, workspace, YAML I/O, merge, distillation/project services, SDK runner, agent prompts under `agent_helpers/` |
| `backend/ai_engine/rules_engine/` | Phase 1B: **loader**, **validator** (structured), **accessor** (APIs), **schemas** (`RulesResponse`, `SourcedRule`, validation DTOs) |
| `backend/ai_engine/context_pack_builder.py` | Optional upstream for context packs (see `context_pack_bridge.py`) |
| `backend/ai_engine/policy_intelligence/policy_orchestrator.py` | Thin facade: `run_org_pipeline`, `run_project_pipeline`, workspace path discovery, etc. |
| `backend/ai_engine/info.md`, `ARCHITECTURE.md`, `POLICY_INTELLIGENCE_EDGE_CASES.md` | Additional layer docs (may mention registration patterns—verify against current `sdk_runner` / `agent_definitions`) |

### 2.3 `rules_engine` modules (summary)

| File | Responsibility |
|------|----------------|
| `loader.py` | Resolve paths via `workspace_manager`; `yaml.safe_load` for raw dicts; optional `yaml_store.load_rules` for validated `RuleRecord` lists; **no file mutation** |
| `validator.py` | `validate_rules_document`, `validate_rule` → `ValidationResult` / `ValidationError` (no exceptions for document validation) |
| `accessor.py` | `get_org_rules`, `get_project_rules`, `get_combined_rules` → `RulesResponse` |
| `schemas.py` | `RulesResponse`, `SourcedRule`, `ValidationResult`, `ValidationError` |
| `utils.py` | `file_exists_safely` |

---

## 3. Agent implementations (distillation)

Both agents are **“intelligence only”** in their core runners: they return Python `list[dict]` parsed from model JSON. **File writes** happen in the **service** layer (`policy_distillation_service`, `project_policy_service`), not inside the agent modules.

### 3.1 PolicyDistillerAgent

| Aspect | Implementation detail |
|--------|------------------------|
| **Module** | `policy_intelligence/policy_distiller_agent.py` |
| **Prompt contract** | `policy_intelligence/agent_helpers/policy_distiller.py` — `policy_distiller_description`, `policy_distiller_prompt` |
| **Purpose** | From **organizational document text**, emit a single JSON object with a `rules` array of structured rules (machine-oriented; no file I/O in the agent itself). |
| **Input** | `run_policy_distiller_agent(org_id, documents: list[dict])` where each document may supply `content` or `text`, and `name` or `path`. Documents are formatted into a user message with headers `### Document i: <name>` plus body. |
| **Output** | `list[dict[str, Any]]` — only dict entries from `parse_json_object(text)["rules"]`. Raises `ValueError` if `'rules'` is missing or not a list. |
| **Execution** | `sdk_runner.run_policy_intelligence_agent(agent_key="policy_distiller", user_message=..., cwd=..., model=...)` → concatenated SDK text → `json_extract.parse_json_object` (first `{...}` in response; strips markdown fences if present). |
| **Model** | Default from `agent_definitions.create_policy_intelligence_agents()` (`claude-sonnet-4-5` unless overridden by env `POLICY_INTELLIGENCE_MODEL_POLICY_DISTILLER` or `model=` argument / `POLICY_INTELLIGENCE_SDK_MODEL`). |

**Prompt output shape (excerpt — see full string in code):** top-level JSON `{"rules":[{ "id", "title", "description", "severity", "applies_to", "patterns", "anti_patterns", "guidance", "tags", "source_refs" }]}` with constraints: JSON only, unique IDs, merge duplicates in-model, ground in supplied text.

### 3.2 ProjectPolicyAgent

| Aspect | Implementation detail |
|--------|------------------------|
| **Module** | `policy_intelligence/project_policy_agent.py` |
| **Prompt contract** | `agent_helpers/project_policy.py` — `project_policy_description`, `project_policy_prompt` |
| **Purpose** | From **project docs + runtime config + optional repo signals**, emit project-scoped rules as JSON (no file I/O in the agent). |
| **Input** | `run_project_policy_agent(project_docs_text=..., runtime_configs_text=..., repo_signals_text=..., org_id=..., project_id=...)` — payload is built as **JSON string** (`json.dumps`) with size caps on each field (`project_docs` ≤ 200k chars, `runtime_configs` / `repo_signals` ≤ 80k each in the dict). |
| **Output** | Same pattern as distiller: `list[dict]` from `{"rules": [...]}`. Raises if `rules` missing or not a list. |
| **Workspace helper** | `collect_project_inputs_from_workspace(org_id, project_id)` reads `uploaded_project_docs/**` (default glob `**/*`, max 200 files) and `runtime_configs/**/*` (max 100 files), concatenates text with per-file caps via `_read_text_files` (total char cap 120k). **Repo signals** are currently returned as `""` (third tuple element). |
| **Execution** | Same SDK runner with `agent_key="project_policy"`. |

---

## 4. Rule generation pipeline (Docs → Agent → processing → YAML)

### 4.1 Org rules — `distill_org_rules_to_workspace`

1. **Ensure dirs:** `ensure_org_workspace(org_id)`.
2. **Agent:** `run_policy_distiller_agent(org_id, documents, ...)` → list of rule dicts.
3. **Dedupe:** `merge_and_deduplicate_rules(raw)` — see §4.2.
4. **Optional merge with file:** If `merge_existing` and `org_rules.yaml` exists, `load_rules` + `merge_with_existing` (errors logged, merge skipped on failure).
5. **Persist:** `save_rules(out_path, merged)` → validates via `policy_intelligence.rules_schema.validate_rules_document` inside `save_yaml` when dict has `"rules"`.

**Alternate entry:** `distill_org_rules_from_context_pack` reads JSON via `context_pack_bridge.documents_from_context_pack_json` and calls the same distill function.

### 4.2 Deduplication and merge semantics (`rule_merge_service.py`)

- **`merge_and_deduplicate_rules`:** Each raw dict is passed through `validate_rule_dict`; invalid dicts are **skipped** (silent). Dedup key: normalized `title` + `description` prefix (`_norm_key`). Colliding entries merge: max **severity**, union of list fields, longer description wins, combined tags/refs, capped merged guidance list (50 items).
- **`merge_with_existing`:** Concatenates existing + new as dicts, then runs `merge_and_deduplicate_rules` again (semantic dedupe, not only by `id`).

### 4.3 Project rules — `distill_project_rules_to_workspace`

1. `ensure_project_workspace(org_id, project_id)`.
2. If `project_docs_text` is omitted, `collect_project_inputs_from_workspace` fills docs/runtime (and empty repo signals).
3. `run_project_policy_agent(...)`.
4. Same `merge_and_deduplicate_rules` + optional `merge_with_existing` + `save_rules` → `project_rules.yaml`.

### 4.4 Where YAML is written

| File | Writer |
|------|--------|
| `org_rules.yaml` | `yaml_store.save_rules` ← `policy_distillation_service.distill_org_rules_to_workspace` |
| `project_rules.yaml` | `yaml_store.save_rules` ← `project_policy_service.distill_project_rules_to_workspace` |

Serialization: `yaml.safe_dump`, `default_flow_style=False`, `allow_unicode=True`, `sort_keys=False`.

---

## 5. `rules.yaml` — real structure and semantics

### 5.1 On-disk shape

Top-level mapping with a single key `rules` whose value is a **list of rule objects**.

### 5.2 `RuleRecord` (`policy_intelligence/rules_schema.py`)

| Field | Type | Notes |
|-------|------|--------|
| `id` | `str` | Required for contract; normalization can derive from title if empty (`_slug_id` + `_auto`). |
| `title` | `str` | Required non-empty for `validate_rule_dict` success. |
| `description` | `str` | |
| `severity` | `str` | Expected `low` \| `medium` \| `high` \| `critical`. **Writer path:** invalid severity is **coerced to `medium`** in `validate_rule_dict`. |
| `applies_to` | `list[str]` | |
| `patterns` | `list[str]` | |
| `anti_patterns` | `list[str]` | |
| `guidance` | `list[str]` | |
| `tags` | `list[str]` | Optional on dataclass; default empty. |
| `source_refs` | `list[str]` | Optional; default empty. |

**Required keys** for `validate_rules_document` (when loading/saving rules documents): the eight keys in `REQUIRED_RULE_KEYS` (`id`, `title`, `description`, `severity`, `applies_to`, `patterns`, `anti_patterns`, `guidance`). During validation, **missing** keys among these may be **defaulted** (empty strings / empty lists / `"medium"` for severity) before per-rule validation — see `rules_schema.validate_rules_document`.

### 5.3 Deviations / dual behavior (important)

| Topic | Behavior |
|-------|----------|
| **Severity** | **Persistence path** (`validate_rule_dict`): invalid severity → **`medium`**. **Read path** in `rules_engine.validator`: invalid severity → **validation error** (strict enum). So: a file saved with coerced severity is fine; hand-edited YAML with garbage severity may load via lenient path but fail **rules_engine** strict validation. |
| **Agent JSON vs schema** | Agents are instructed to emit optional `tags` / `source_refs`; prompts show example `applies_to` values like `"code"`, `"api"` — not limited by code to an enum. |

### 5.4 Minimal valid example (illustrative)

```yaml
rules:
  - id: org_sec_001
    title: No hardcoded secrets
    description: Secrets must be loaded from a vault or environment.
    severity: high
    applies_to:
      - "*.py"
    patterns:
      - "os.environ"
    anti_patterns:
      - "password ="
    guidance:
      - "Use vault or secret manager integration."
    tags:
      - "secrets"
    source_refs:
      - "Security policy section 3"
```

---

## 6. Rules engine (Phase 1B) — detail

### 6.1 Loader (`rules_engine/loader.py`)

| Function | Behavior |
|----------|----------|
| `load_org_rules_raw(org_id)` / `load_project_rules_raw(...)` | `yaml.safe_load` from resolved path; **`None`** if missing or parse error. |
| `load_org_rules` / `load_project_rules` | Delegates to `yaml_store.load_rules` when file exists; **empty list** on missing file, YAML error, or validation error from `load_rules`. |

**File resolution:** Always `org_rules_path` / `project_rules_path` from `workspace_manager` (respects `ORG_WORKSPACE_ROOT`).

### 6.2 Validator (`rules_engine/validator.py`)

Validates **without raising** for full-document checks:

- Root must be a `dict` with key `rules` (non-`None`); `rules` must be a `list`.
- Per rule: required keys present; `severity` ∈ `{low, medium, high, critical}`; `title` non-empty string; list fields are lists; core string fields are strings.
- Builds `RuleRecord` via `rule_dict_to_record` for each fully valid row; rows with field errors are omitted from `rules` and listed in `errors`.

**Functions:** `validate_rules_document(data)`, `validate_rule(rule_dict, index=0)`.

### 6.3 Accessor (`rules_engine/accessor.py`)

| API | Returns | Notes |
|-----|---------|--------|
| `get_org_rules(org_id)` | `RulesResponse` | Loads raw YAML; runs `rules_engine.validator.validate_rules_document`; on missing/unreadable file, sets **errors** and empty rules; fallback path attempts `load_org_rules` only in a narrow edge case (see code). |
| `get_project_rules(org_id, project_id)` | `RulesResponse` | Same pattern for project file. |
| `get_combined_rules(org_id, project_id)` | `RulesResponse` | Calls both; **concatenates errors**; merges lists with **project overrides org by `id`**: org rules whose `id` appears in project list are dropped; then project rules appended. **`sourced_rules`** preserves `source` = `"org"` \| `"project"`. |

**`RulesResponse` fields:** `rules`, `sourced_rules`, `org_id`, optional `project_id`, `errors` (string messages). **`to_dict()`** available on response and `SourcedRule`.

---

## 7. Data flow (end-to-end)

**Generation path**

1. Caller supplies **org documents** as dicts **or** uses context pack bridge → `distill_org_rules_to_workspace`.
2. **PolicyDistillerAgent** returns JSON `rules` → merge/dedupe → **`org_rules.yaml`**.
3. For projects, workspace collects **uploaded_project_docs** + **runtime_configs** (and optional injected text) → **ProjectPolicyAgent** → merge/dedupe → **`project_rules.yaml`**.

**Consumption path**

1. Downstream code calls **`get_org_rules` / `get_project_rules` / `get_combined_rules`** (or lower-level **`load_*`** / **`validate_rules_document`**).
2. Validator enforces structure; accessors surface **errors** without requiring callers to catch exceptions for normal “bad file” cases.
3. **`RuleRecord`** instances are ready for serialization (`to_dict()`), filtering, or feeding other services (e.g. `rule_selector`, validation services — separate modules).

---

## 8. Design decisions (from code)

| Decision | Rationale in implementation |
|----------|----------------------------|
| **YAML on disk** | Human-diffable, shared with `yaml_store` validation on write; easy inspection under `organisation_workspace`. |
| **Org vs project files** | Separation of concerns: org-wide policy vs project-specific obligations; merge semantics explicit in `get_combined_rules`. |
| **JSON from LLM, then YAML** | Agents return strict JSON shape; services normalize and persist through a single schema (`RuleRecord`). |
| **Semantic dedupe on write** | `merge_and_deduplicate_rules` reduces duplicate titles/descriptions from multi-pass or repeated runs. |
| **`rules_engine` separate package** | Read/validate/access APIs decoupled from SDK and distillation; safe defaults (empty lists, structured errors). |
| **Claude Agent SDK session** | `sdk_runner` registers **all** policy agents but sets `system_prompt` to the **active** agent’s prompt for that run. |

---

## 9. Limitations and gaps

- **No HTTP API in this doc:** Rules are file-based unless a future layer wraps `accessor` (verify `backend/api` before assuming routes exist).
- **Import path:** `policy_intelligence` and `rules_engine` are imported as top-level packages when `backend/ai_engine` is on `PYTHONPATH` (typical for tests and ai_engine scripts). Main FastAPI app layout may differ—confirm `sys.path` / package layout for your runtime.
- **`policy_intelligence.__init__.py`** references registering agents via `project_analysis.helpers.create_agents`; **current** `create_agents.py` in this repo only defines project/PR analysis agents. **Actual SDK registration used by distillation** is `policy_intelligence.agent_definitions.create_policy_intelligence_agents()` via `sdk_runner`.
- **ProjectPolicy `repo_signals`:** Collected as empty string unless caller passes `repo_signals_text` explicitly.
- **Deduplication:** Skips invalid dicts silently in `merge_and_deduplicate_rules`; possible **data loss** if agent output is malformed.
- **Char / file caps** in project input collection and JSON payload — very large repos may be truncated.
- **Caching:** No cache in rules engine; every accessor call re-reads disk (as implemented).
- **Strict vs lenient validation:** Coercion of severity on **write** vs strict severity in **rules_engine** validator — integrators must understand both paths (§5.3).

---

## 10. Phase 2 readiness — how to build on this

### 10.1 Use directly (stable contracts)

- **Filesystem layout** and **`org_rules_path` / `project_rules_path`** — changing these breaks existing workspaces.
- **`RuleRecord` / `rules` document shape** — keep the eight core fields stable for downstream agents and YAML on disk.
- **`rules_engine.accessor`:** Prefer **`get_combined_rules(org_id, project_id)`** when both scopes matter; use **`sourced_rules`** when org vs project attribution matters.
- **Distillation entrypoints:** `distill_org_rules_to_workspace`, `distill_project_rules_to_workspace`, and facade **`policy_orchestrator.run_org_pipeline` / `run_project_pipeline`**.
- **Merge rule for combined view:** Project **`id`** overrides org **`id`** in `get_combined_rules`.

### 10.2 Contracts not to break lightly

- JSON agent output must remain parseable as `{"rules":[...]}` for distillation runners.
- **`save_rules`** / `validate_rules_document` expectations for YAML writes.
- **`ORG_WORKSPACE_ROOT`** semantics for any deployment that overrides paths.

### 10.3 Natural extension points (Phase 2)

| Area | Hook / extension |
|------|------------------|
| **Before code generation** | `guidance_service` / `hook_input_processor` (use combined rules via accessor instead of ad-hoc paths). |
| **After code / diff** | `post_generation_validation_service` / `rule_validation_service` — already load rules from workspace; align with `get_combined_rules` if a single source of truth is needed. |
| **Caching / performance** | Wrap accessor or loader with a cache keyed by `(org_id, project_id, mtime)`. |
| **API layer** | Thin FastAPI routes calling `get_*_rules` returning `RulesResponse.to_dict()`. |

### 10.4 Evolving vs stable

| Stable | Evolving |
|--------|----------|
| `RuleRecord` core fields, YAML location, merge override by `id` | Prompt text, model env vars, caps on document sizes, optional registration in shared `create_agents` |

---

## Appendix — SDK runner and environment (reference)

- **Runner:** `policy_intelligence.sdk_runner.run_policy_intelligence_agent` / `run_policy_intelligence_agent_async`
- **Agent map:** `policy_intelligence.agent_definitions.create_policy_intelligence_agents()`
- **Useful env vars:** `ORG_WORKSPACE_ROOT`, `POLICY_INTELLIGENCE_SDK_MODEL`, per-agent `POLICY_INTELLIGENCE_MODEL_<AGENT_KEY>` (see `agent_definitions.py`)

---

*Document enriched from codebase snapshot. When in doubt, prefer reading: `policy_distillation_service.py`, `project_policy_service.py`, `rules_schema.py`, `yaml_store.py`, `rules_engine/accessor.py`.*
