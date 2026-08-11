# Policy + Intelligence — edge cases for testing

Use this checklist for manual QA, integration tests, and regression runs. Pair with `backend/ai_engine/info.md` for architecture. Run SDK cases only when `claude_agent_sdk` is installed and API credentials are available.

**Test layout:** `PYTHONPATH` must include `backend` and `backend/ai_engine` (see `test_policy_intelligence_phases.py`).

---

## 1. Workspace and paths (`workspace_manager.py`)

| # | Case | Expectation |
|---|------|-------------|
| 1.1 | Fresh `org_id` / `project_id` | All dirs from `info.md` exist under `ORG_WORKSPACE_ROOT` (default `organisation_workspace/`). |
| 1.2 | `ORG_WORKSPACE_ROOT` points at non-existent parent | Parent dirs created; no exception. |
| 1.3 | `ORG_WORKSPACE_ROOT` is absolute vs relative | Resolved consistently; second call is idempotent (no duplicate errors). |
| 1.4 | `org_id` / `project_id` with path-like characters (`../`, `\`, spaces) | No path escape from workspace root; safe behavior or explicit sanitization (document if you add it). |
| 1.5 | Very long `org_id` / `project_id` | OS path limits; graceful failure or success per filesystem. |

---

## 2. Rules schema and YAML (`rules_schema.py`, `yaml_store.py`)

| # | Case | Expectation |
|---|------|-------------|
| 2.1 | Empty `rules: []` | `validate_rules_document` returns `[]`; save/load round-trip OK. |
| 2.2 | Missing optional fields (`tags`, `source_refs`) | Normalized on load/validate; save writes full shape. |
| 2.3 | Invalid `severity` (e.g. `SEVERE`) | Coerced to `medium` or rejected per `validate_rule_dict` behavior. |
| 2.4 | Duplicate rule `id`s in one file | Merge service / downstream behavior defined; no silent corruption. |
| 2.5 | Non-UTF-8 file on disk | `load_yaml` / `read_text` behavior (replace errors vs failure). |
| 2.6 | `save_yaml` with non-rules dict (no `rules` key) | Saves without rules validation branch. |
| 2.7 | Corrupt YAML (syntax error) | `yaml.safe_load` raises; caller surfaces error. |

---

## 3. Rule merge (`rule_merge_service.py`)

| # | Case | Expectation |
|---|------|-------------|
| 3.1 | Two rules same title+description, different severity | Higher severity wins; refs/tags merged. |
| 3.2 | Invalid rule dict in batch | Skipped (`validate_rule_dict` fails); others kept. |
| 3.3 | `merge_with_existing` + empty new list | Existing file content preserved. |
| 3.4 | Huge number of guidance strings | Cap at 50 lines per merge logic; no unbounded growth. |

---

## 4. Context pack bridge (`context_pack_bridge.py`)

| # | Case | Expectation |
|---|------|-------------|
| 4.1 | Missing file | `FileNotFoundError`. |
| 4.2 | Pack with empty `documents`, `rules`, `definitions` | Returns minimal or empty synthetic docs list. |
| 4.3 | Very large `rules` JSON | Truncated at 80k chars in bridge; distiller still invoked. |
| 4.4 | Invalid JSON file | JSON decode error propagates. |

---

## 5. Claude Agent SDK — all agents (`sdk_runner.py`, `agent_definitions.py`)

**Agent keys:** `policy_distiller`, `project_policy`, `intent_analyzer`, `guidance_agent`, `validation_agent`.

| # | Case | Expectation |
|---|------|-------------|
| 5.1 | `claude_agent_sdk` not installed | Clear `RuntimeError` message. |
| 5.2 | Invalid `agent_key` | `KeyError`. |
| 5.3 | `create_policy_intelligence_agents()` | Returns five `AgentDefinition`s; importable from `create_agents.create_policy_intelligence_agents`. |
| 5.4 | Session uses full `agents` map + active `system_prompt` | Same prompt text as `agent_helpers` for that key (no drift). |
| 5.5 | Model selection | Call `model=` → `AgentDefinition.model` (Sonnet for distiller/project_policy, Opus for intent/guidance, Haiku for validation) → `POLICY_INTELLIGENCE_SDK_MODEL` → `claude-haiku-4-5`. Per-agent env: `POLICY_INTELLIGENCE_MODEL_<AGENT_KEY>`. |
| 5.6 | `cwd` missing or unreadable | SDK or OS error surfaced. |
| 5.7 | Network / rate limit / auth failure | SDK exception; service logs; no partial YAML write (or transactional behavior if you add it). |
| 5.8 | Model returns markdown fences around JSON | `parse_json_object` strips fences; still parses. |
| 5.9 | Model returns non-JSON | `ValueError` from `parse_json_object`; service should catch or fail loudly. |
| 5.10 | Empty model response | Parse failure or empty rules; defined behavior. |
| 5.11 | **policy_distiller** — empty `documents` | Returns `[]` without SDK call. |
| 5.12 | **project_policy** — empty project + config dirs | Large empty JSON payload; model still returns JSON shape or error. |
| 5.13 | **intent_analyzer** — empty `user_prompt` | JSON with empty `intent` allowed by prompt; stable keys. |
| 5.14 | **guidance_agent** — huge org+project rules arrays | Capped at 200 each in caller; no token blowup beyond model limits. |
| 5.15 | **validation_agent** — diff > 200k chars | Truncated in caller; note possible missed violations near tail. |

---

## 6. Org / project distillation services

| # | Case | Expectation |
|---|------|-------------|
| 6.1 | `distill_org_rules_to_workspace` with `merge_existing=False` | Overwrites or replaces per implementation. |
| 6.2 | Existing `org_rules.yaml` corrupt | Merge logs warning; define whether overwrite or abort. |
| 6.3 | `distill_project_rules_from_workspace` with no uploaded files | Empty or minimal text to project agent. |
| 6.4 | Concurrent writes same org | Last write wins unless file locking added. |

---

## 7. Hook and guidance (`hook_input_processor`, `intent_analyzer_agent`, `rule_selector`, `guidance_service`)

| # | Case | Expectation |
|---|------|-------------|
| 7.1 | `process_hook_input` strips whitespace; copies metadata | Stable `HookRequest`. |
| 7.2 | Missing `org_rules.yaml` | Empty org rules; selector fallback to severity ordering. |
| 7.3 | Missing both YAMLs | `relevant_rules` from LLM or empty; guidance may be empty. |
| 7.4 | `use_llm_guidance=False` | No guidance agent call; selector-only `relevant_rules`. |
| 7.5 | Intent with no token overlap to any rule | Fallback: top-severity rules up to `max_rules`. |
| 7.6 | Unicode / emoji in `user_prompt` | Intent agent still returns JSON. |

---

## 8. Validation pipeline (`validation_*`, `rule_validation_service`, `post_generation_validation_service`)

| # | Case | Expectation |
|---|------|-------------|
| 8.1 | Empty `code_or_diff` | Model judgment or empty violations. |
| 8.2 | `build_validation_output` — violations present | `follows_rules` forced `False`. |
| 8.3 | Suggestions as strings vs objects | Both normalized. |
| 8.4 | `intent_hint=None` | Uses “general code change” for rule shortlist. |

---

## 9. Async / runtime environment

| # | Case | Expectation |
|---|------|-------------|
| 9.1 | Call `run_policy_intelligence_agent` inside running asyncio loop (e.g. FastAPI) | `asyncio.new_event_loop()` in sync wrapper may conflict; prefer `run_policy_intelligence_agent_async` from async context or run in thread pool. |
| 9.2 | Windows vs POSIX paths in `cwd` | SDK receives valid string path. |

---

## 10. Integration streaks (end-to-end)

| # | Flow | Expectation |
|---|------|-------------|
| 10.1 | Workspace → distill org → distill project → guidance | YAMLs exist; `GuidancePayload` has `intent` + lists. |
| 10.2 | Context pack JSON → `distill_org_rules_from_context_pack` | `org_rules.yaml` non-empty if pack had content. |
| 10.3 | Guidance → later validation on generated code | `ValidationOutput` shape matches contract in `info.md`. |
| 10.4 | `policy_orchestrator` facades | Each entrypoint callable without import errors (given PYTHONPATH). |

---

## 11. `context_pack_builder.py` (adjacent, optional)

| # | Case | Expectation |
|---|------|-------------|
| 11.1 | Mixed file types in one org pack | Single merged JSON; policy bridge ingests summaries. |
| 11.2 | PDF text-only path vs OCR path | Distinct code paths; org rules still distillable from pack text. |

---

## Automated coverage (`test_policy_intelligence_phases.py`)

Run from `backend` with:

```powershell
$env:PYTHONPATH="d:\Platform\platform\backend;d:\Platform\platform\backend\ai_engine"
python -m pytest A/test_policy_intelligence_phases.py A/test_policy_intelligence_agents_comprehensive.py -v
```

- **`test_policy_intelligence_phases.py`** — fast unit/smoke (workspace, schema, merge, bridge, SDK wiring without live calls).
- **`test_policy_intelligence_agents_comprehensive.py`** — **folder-based E2E** with all five agents **mocked** (distill, merge/corrupt YAML, project docs on disk, guidance + validation chains, orchestrator, truncation caps).

| Doc row | Test function |
|---------|----------------|
| EC-1.1 | `test_ec_1_1_fresh_org_project_all_subdirs_exist` |
| EC-1.2 | `test_ec_1_2_deep_org_workspace_root_created` |
| EC-1.3 | `test_ec_1_3_idempotent_second_call` |
| EC-2.1 | `test_ec_2_1_empty_rules_list_roundtrip` |
| EC-2.2 | `test_ec_2_2_missing_optional_tags_source_refs_normalized` |
| EC-2.3 | `test_ec_2_3_invalid_severity_coerced_to_medium` |
| EC-2.6 | `test_ec_2_6_save_yaml_non_rules_dict` |
| EC-2.7 | `test_ec_2_7_corrupt_yaml_raises` |
| EC-3.2 | `test_ec_3_2_invalid_rule_dict_skipped` |
| EC-3.3 | `test_ec_3_3_merge_with_existing_empty_new` |
| EC-3.4 | `test_ec_3_4_guidance_merge_capped_at_50` |
| EC-4.1–4.4 | `test_ec_4_*` |
| EC-5.2–5.5, 5.8–5.9, 5.11 | `test_ec_5_*` (no live SDK) |
| EC-7.4, 7.5 | `test_ec_7_4_*`, `test_ec_7_5_*` |
| EC-8.2, 8.3 | `test_ec_8_*` |
| EC-10.4 | `test_ec_10_4_policy_orchestrator_entrypoints` |
| Registration | `test_create_agents_policy_intelligence_registration` |

---

## Manual / parallel checklist (critical)

Do these **by hand** (or with live API) while CI runs the automated file above.

**A — SDK & credentials (blocks most of §5, §6, §7 full path, §8 live, §10 E2E)**

1. **5.1 / 5.7** — Real `ClaudeSDKClient` session: auth, rate limits, timeout; confirm no partial `org_rules.yaml` on hard failure (or document behavior).
2. **5.6** — `cwd` invalid / unreadable: SDK error surfaces clearly.
3. **5.10** — Model returns empty text: distiller/intent/guidance/validation behavior and logs.
4. **5.12–5.15** — Project distillation with empty dirs; intent with empty prompt; huge rules arrays; 200k+ char diff truncation effect on findings.

**B — Org / project distillation (§6)**

5. **6.1** — `merge_existing=False` overwrites prior `org_rules.yaml` as you expect.
6. **6.2** — Corrupt existing YAML on disk + distill with `merge_existing=True`: warning path vs crash.
7. **6.4** — Two processes writing same org rules (last-write-wins sanity).

**C — Full guidance path (§7 with real LLM)**

8. **7.3, 7.6** — No YAML files; Unicode/emoji-only `user_prompt`; `use_llm_guidance=True` end-to-end.

**D — Validation live (§8)**

9. **8.1, 8.4** — Empty diff + `intent_hint=None` through `run_post_generation_validation` with real SDK.

**E — Environment / hosting (§9)**

10. **9.1** — Call sync `run_policy_intelligence_agent` from inside an **already running** asyncio loop (e.g. FastAPI): document deadlock / “nested loop” or use `run_policy_intelligence_agent_async` in executor.

**F — End-to-end (§10–11)**

11. **10.1–10.3** — Workspace → distill org → distill project → `build_guidance_payload` → validate snippet on real keys.
12. **11.1–11.2** — `context_pack_builder` mixed inputs + PDF text vs OCR path; then `distill_org_rules_from_context_pack`.

**G — Security / path abuse (§1.4–1.5)**

13. **1.4–1.5** — `org_id` with `..`, spaces, very long strings: confirm containment under `ORG_WORKSPACE_ROOT` (or accept OS error).

---

*Rows not listed in “Automated coverage” remain manual or future work unless added to `test_policy_intelligence_phases.py`.*
