# AutoFix LLM Layer (D2-T3)

## Purpose

The `llm/` package provides a safe, budgeted, testable LLM layer for AutoFix that can generate and repair Tier-2 fix candidates. It is an alternative backend for `ai_reasoner.py` that supports multi-candidate generation and a verifier-grounded repair loop.

**Key guarantee:** AI-generated patches can NEVER become Tier-1. Only deterministic codemods can reach Tier-1.

---

## Why AI is Tier-2 Only

Tier-1 means "safe for automatic application without human review." AI-generated patches do not meet this bar because:

1. They are probabilistic — the model may misunderstand the vulnerability.
2. They are not formally verified — only validators run, which may miss edge cases.
3. They lack the determinism of codemods — the same input may produce different outputs.
4. `tiering.assign_tier()` explicitly requires `not ai_assisted` for Tier-1.
5. The engine has an explicit guard: `if ai_tier == Tier.TIER_1: ai_tier = Tier.TIER_2`.
6. `LLMDecision.__post_init__` raises `ValueError` if `allowed_tier="TIER_1"`.

This is a three-layer defense that cannot be bypassed.

---

## Architecture

```
AutoFixEngine._attempt_ai_patch()
    │
    └─► ai_reasoner.ClaudeAIReasoner.generate_patch_with_ai_sync()
            │
            ├── [AUTOFIX_LLM_ENABLED=0] → claude_agent_sdk path (legacy)
            │
            └── [AUTOFIX_LLM_ENABLED=1] → _generate_via_llm_layer()
                    │
                    └─► llm/repair_loop.run_llm_fix_pipeline()
                            │
                            ├── budget.BudgetTracker  (pre/post-call limits)
                            ├── gateway.LLMGateway    (real or fake)
                            │       ├── LiteLLMGateway (AUTOFIX_LLM_PROVIDER=litellm)
                            │       └── FakeLLMGateway (AUTOFIX_LLM_PROVIDER=fake)
                            ├── prompts/              (YAML templates)
                            ├── safety.check_candidate()  (15 guardrails)
                            ├── validate_fn callback      (validators/validation_engine)
                            └── ranking.rank_candidates() (deterministic)
```

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_LLM_ENABLED` | `0` | Set to `1` to enable the LLM layer. Default is disabled. |
| `AUTOFIX_LLM_PROVIDER` | `fake` | LLM provider: `fake` (tests) or `litellm` (production). |
| `AUTOFIX_LLM_MODEL` | `""` | Model name passed to LiteLLM (e.g. `gpt-4o`, `claude-3-5-sonnet-20241022`). |
| `AUTOFIX_LLM_MAX_CANDIDATES` | `3` | Max candidates to generate per finding. |
| `AUTOFIX_LLM_MAX_REPAIR_ROUNDS` | `3` | Max repair attempts for a failing candidate. |
| `AUTOFIX_LLM_MAX_TOKENS_PER_RUN` | `20000` | Total token budget per finding. |
| `AUTOFIX_LLM_MAX_COST_USD_PER_RUN` | `1.00` | Cost budget per finding in USD. |
| `AUTOFIX_LLM_TIMEOUT_SECONDS` | `60` | Timeout for each LLM call. |
| `AUTOFIX_LLM_PROMPT_DIR` | `""` | Override directory for YAML prompt files. |
| `AUTOFIX_LLM_RECORD_FIXTURES` | `0` | Enable fixture recording (local use only). |

---

## Running Offline Tests

All tests are deterministic and require no network access, no real LLM, and no API keys.

```bash
# Run all LLM layer tests
pytest backend/project_analysis/Auto/tests -q -k "llm or ai_reasoner or repair or budget"

# Run full Auto test suite (LLM tests + existing tests)
pytest backend/project_analysis/Auto/tests -q
```

The `AUTOFIX_LLM_PROVIDER=fake` default ensures `FakeLLMGateway` is always used in tests.

---

## How to Add a New Provider

1. Implement the `LLMGateway` protocol in a new file under `llm/`:
   ```python
   class MyProviderGateway:
       def generate_fix(self, request, prompt, prompt_version=""): ...
       def repair_fix(self, request, prompt, prompt_version=""): ...
       def rank_candidates(self, request, candidates, prompt, prompt_version=""): ...
       def health(self): ...
   ```
2. Add `"myprovider"` to `_ALLOWED_PROVIDERS` in `config.py`.
3. Add a conditional branch in `ai_reasoner._generate_via_llm_layer()`.
4. Add tests using `FakeLLMGateway` (no real provider calls in tests).

---

## How EvidenceSummary Will Be Populated by Context Graph

Currently `EvidenceSummary` is always a stub (`source="stub"`, `partial=True`). In the future:

1. The Context Graph / KG layer calls `evidence.inject(...)` with real data after resolving:
   - `has_tests`: does this module have test coverage?
   - `has_owner`: is there a CODEOWNERS entry?
   - `is_hot_path`: is this code on a critical request path?
   - `route_hint`: HTTP route associated with the finding
   - `dependencies`: downstream services that depend on this code
2. The populated `EvidenceSummary` is passed into `LLMFixRequest.evidence`.
3. `repair_loop.py` serializes it into prompts via `prompts.py`.
4. Ranking uses it as a tiebreaker (never to promote Tier-1).

No KG modules are ever imported inside the `llm/` package — injection is always from outside.

---

## How Validator Feedback Drives Repair

1. Initial candidate fails validation (e.g. `syntax="fail"` or `exploit_replay="fail"`).
2. `repair_loop._build_validator_feedback(candidate)` extracts structured feedback from candidate metadata.
3. `LLMRepairRequest` is created with `validator_feedback` dict.
4. `prompts.build_repair_prompt()` renders the full validator feedback into the repair prompt.
5. Gateway calls `repair_fix()` with the enriched prompt.
6. Safety check + validation runs on the repaired candidate.
7. If it passes, it joins the candidate pool and is ranked.
8. This repeats up to `max_repair_rounds` (default 3).

---

## Safety Guarantees

The `safety.check_candidate()` function enforces 15 rules before any patch is accepted:

1. JSON parses successfully
2. Required fields exist (patch_unified_diff, explanation)
3. Has non-empty unified diff
4. Diff applies cleanly via `diff_utils.apply_unified_diff`
5. No path traversal (`../`) in files_touched or diff headers
6. No full-file rewrite (>80% lines changed)
7. No unrelated file modifications (warns, doesn't fail)
8. No generated secrets (password/key/token patterns)
9. No test file deletions
10. No dangerous commands (subprocess, os.system, eval)
11. No auth disablement (empty authentication_classes, bypass_auth=True)
12. No broad except swallowing security errors (warning)
13. No "TODO: implement security later" comments (warning)
14. No dependency installation (pip install, npm install)
15. No Tier-1 metadata claims

---

## Module Map

| File | Purpose |
|------|---------|
| `contracts.py` | Typed data models (EvidenceSummary, LLMFixRequest, etc.) |
| `config.py` | LLMConfig from env vars |
| `gateway.py` | LLMGateway protocol + LiteLLMGateway |
| `fake_gateway.py` | FakeLLMGateway for tests |
| `prompts.py` | Prompt construction helpers |
| `prompt_loader.py` | YAML loading, version hashing, variable validation |
| `prompts/` | YAML prompt templates |
| `safety.py` | 15-rule output guardrails |
| `budget.py` | Token/cost/round budget enforcement |
| `candidate.py` | Normalization + stable ID generation |
| `ranking.py` | Deterministic ranking |
| `repair_loop.py` | Multi-candidate pipeline + repair loop |
| `telemetry.py` | Structured logging helpers |
| `evidence.py` | EvidenceSummary stub factory |

---

## Follow-Up Tasks

- **D2-T4 (Tiering/Confidence Policy):** Ensure confidence scoring for LLM candidates uses `score_confidence(ai_assisted=True)` and that the LLM candidate's `confidence` from the model is treated as `ai_confidence` (already done in engine via `_score_ai_only_confidence`).
- **D2-T5 (Eval Harness):** Wire `FakeLLMGateway` + fixture recordings into an offline eval harness that measures patch quality against known-good diffs.
- **Context Graph Integration:** Replace `evidence.stub_evidence()` with `evidence.inject(...)` calls from the KG layer when available.
