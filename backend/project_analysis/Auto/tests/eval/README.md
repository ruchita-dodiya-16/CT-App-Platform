# AutoFix Eval + Regression Harness (D2-T5)

This directory contains the **regression and quality evaluation harness** for AutoFix.
It proves patch quality does not regress and produces dashboard-ready JSON metrics.

---

## Purpose

The eval harness:
1. Runs a small **golden corpus** of JS/TS findings through the full AutoFix engine
   pipeline (codemods → validators → tiering → confidence).
2. Computes aggregate **quality metrics** (patch rate, apply rate, validation rate,
   syntax validity, tier distribution, diff size, failure reasons).
3. Compares results against a **committed baseline** and fails CI when any metric
   regresses beyond configured tolerances.
4. Produces **dashboard-ready JSON + Markdown** report artifacts.

---

## What the Golden Corpus Contains

Ten carefully chosen cases covering the most important fix patterns and edge cases:

| Case ID | Category | Language | Purpose |
|---------|----------|----------|---------|
| `hardcoded_secret_js` | hardcoded_secret | JavaScript | Const assignment with API key → env var |
| `hardcoded_secret_ts` | hardcoded_secret | TypeScript | Typed variable JWT secret → env var |
| `missing_auth_express_js` | missing_auth_guard | JavaScript | Express route missing auth middleware |
| `missing_auth_express_ts` | missing_auth_guard | TypeScript | TypeScript Express route missing auth |
| `already_fixed_secret_noop` | safe_noop | JavaScript | Already uses process.env — no patch |
| `already_guarded_route_noop` | safe_noop | JavaScript | Route already has requireAuth — no duplicate |
| `invalid_syntax_js` | invalid_syntax | JavaScript | Invalid JS input — must not crash |
| `comment_only_secret_noop` | safe_noop | JavaScript | Secret only in comment — no patch |
| `import_string_noop` | safe_noop | JavaScript | Secret-like text in import path — no patch |
| `multi_route_location_scoped` | missing_auth_guard | JavaScript | Multi-route file — only targeted route patched |

---

## How to Add a New Eval Case

1. Create a source file under `fixtures/corpus/<new_case_id>/input.<ext>`.
2. Create a finding JSON under `fixtures/findings/<new_case_id>.json`.
   - Copy an existing fixture and update the `_eval_meta` block and finding fields.
   - Set `<PLACEHOLDER>` in `locations[0]["file"]` — the runner replaces it at runtime.
3. Run the tests locally to confirm the case passes:
   ```bash
   cd backend
   pytest project_analysis/Auto/tests/eval -q -k new_case_id -v
   ```
4. If the metrics change intentionally, update the baseline (see below).

---

## How to Add / Update Baselines

After intentionally improving patch quality (e.g. a new codemod, improved validator):

```bash
cd backend
python -m project_analysis.Auto.tests.eval.run_eval \
    --output-dir /tmp/autofix-eval \
    --update-baseline \
    --verbose
```

This overwrites `fixtures/baselines/expected_metrics.json` with the fresh metrics.
Commit the updated baseline alongside your code change.

> **Never update the baseline to hide a regression.**
> Only update when the improvement is intentional and verified.

---

## How Metrics Are Calculated

All metrics are computed by `harness/metrics.py`:

| Metric | Definition |
|--------|-----------|
| `patch_generation_rate` | Fraction of non-skipped cases where a non-empty diff was produced |
| `patch_apply_success_rate` | Fraction of patch-generated cases where apply succeeded |
| `validation_pass_rate` | Fraction of non-skipped cases where all validators passed |
| `syntax_valid_rate` | Fraction of patched cases where syntax was valid after patching |
| `tier_distribution` | Count of TIER_1 / TIER_2 / TIER_3 results |
| `failure_reason_counts` | Aggregated validation failure and error strings |
| `avg_changed_lines` | Mean changed lines across patched cases |
| `p95_changed_lines` | 95th-percentile changed lines |
| `llm_usage_count` | Cases where LLM was invoked |
| `watchdog_revert_rate` | `null` — watchdog component not yet implemented |

---

## How Regression Thresholds Work

Default thresholds are in `harness/baseline.py::DEFAULT_THRESHOLDS`:

| Threshold | Default | Meaning |
|-----------|---------|---------|
| `patch_apply_success_rate_min_delta` | `0.0` | Rate must not drop at all |
| `validation_pass_rate_min_delta` | `0.0` | Rate must not drop at all |
| `syntax_valid_rate_floor` | `1.0` | Must be perfect for patched cases |
| `p95_changed_lines_max_increase` | `5.0` | p95 may grow by at most 5 lines |
| `no_llm_tier1` | `true` | LLM candidates must never reach TIER_1 |
| `no_noop_false_patch` | `true` | Noop cases must produce no patches |
| `invalid_syntax_crash_count_max` | `0` | Invalid input must never crash the harness |

Override thresholds by passing a `thresholds` dict to `EvalRunConfig` or
`compare_to_baseline()`.

---

## How to Run Locally

```bash
# Run all eval tests:
cd backend
pytest project_analysis/Auto/tests/eval -q

# Run just the golden corpus tests:
pytest project_analysis/Auto/tests/eval/test_eval_golden_corpus.py -v

# Run regression threshold tests:
pytest project_analysis/Auto/tests/eval/test_eval_regression_thresholds.py -v

# Run the CLI and generate reports:
python -m project_analysis.Auto.tests.eval.run_eval \
    --output-dir /tmp/autofix-eval \
    --verbose

# Run the Brain context comparison benchmark:
python -m project_analysis.Auto.tests.eval.run_autofix_brain_benchmark \
    --output /tmp/autofix-brain-benchmark.json
```

---

## CI Workflow Sketch

See `autofix-eval.workflow.example.yml` for a ready-to-use GitHub Actions
workflow.  Copy it to `.github/workflows/autofix-eval.yml` to activate it.

The workflow:
- Triggers on PRs touching `backend/project_analysis/Auto/**`.
- Runs `pytest project_analysis/Auto/tests/eval -q`.
- Generates and uploads JSON + Markdown report artifacts.
- Does **not** call any external services, LLM, or GitHub API.

---

## Why No Real LLM / Network / GitHub

The harness is designed to run in **any CI environment** without secrets or
external dependencies:

- **No LLM**: `AutoFixEngine(enable_ai_reasoner=False)` + `AUTOFIX_LLM_ENABLED=0`
- **No apply/PR/GitHub**: `AUTOFIX_ENABLE_AUTO_APPLY_TIER1=0`, `AUTOFIX_ENABLE_PR=0`
- **No real probes**: `AUTOFIX_VALIDATOR_PROBES=noop`, `AUTOFIX_SANDBOX_RUNNER=noop`
- **No ZAP/TruffleHog/Dagger**: noop probe registry never spawns external processes
- **Deterministic**: same commit = same output on any machine

---

## Future Context Graph Evidence Injection

Evidence profiles in `harness/fake_services.py` allow testing evidence-aware
policy gates **without** importing the Context Graph / KG:

```python
from harness.fake_services import get_evidence_profile

evidence = get_evidence_profile("tests_owner_present")
# EvidenceSummary(has_tests=True, has_owner=True, partial=False, source="eval_fake")
```

When the Context Graph is ready, replace the `eval_fake` profiles with real
`EvidenceSummary` instances built from live graph data.  The harness runner
accepts an `evidence_profile` field on every `EvalCase` — no other changes needed.

Available profiles: `stub`, `tests_owner_present`, `no_tests`,
`hot_path_no_tests`, `recent_incidents`.

---

## D2-T1 / D2-T2 / D2-T3 / D2-T4 Coverage

| Developer Task | Coverage in Harness |
|---------------|---------------------|
| **D2-T1** AST codemods (JS/TS) | `hardcoded_secret_js/ts`, `missing_auth_express_js/ts`, `multi_route_location_scoped` exercise the AST codemod path with regex fallback |
| **D2-T2** Validator probes | `AUTOFIX_VALIDATOR_PROBES=noop` ensures no real probes run; `NoopSandboxRunner` used by default |
| **D2-T3** LLM layer | `enable_ai_reasoner=False` by default; `FakeLLMGateway` available for future LLM eval cases via `harness/fake_services.py::make_fake_llm_gateway()` |
| **D2-T4** Policy layer | Engine calls `score_confidence_detailed()` / `assign_tier_detailed()`; results capture `confidence_decision` and `tier_decision` in `EvalCaseResult.metadata` |
