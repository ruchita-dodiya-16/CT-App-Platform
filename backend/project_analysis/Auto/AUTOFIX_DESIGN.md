# AutoFix Engine Design (End-to-End)

## Purpose

The AutoFix subsystem converts verified security findings into safe, minimal code patches and classifies each fix into:

- `TIER_1`: safe deterministic fix (eligible for auto-apply + optional PR)
- `TIER_2`: useful patch candidate, requires review
- `TIER_3`: no safe patch candidate generated

It is integrated into the project-analysis pipeline after deterministic verification and writes `autofix_results.json` under each project analysis workspace.


## Scope and Design Goals

- Deterministic first: classification, codemods, validation, tiering are rule-based
- Minimal diffs only: never rewrite whole files
- Safety before automation: all patch candidates pass strict validators
- Fail-open orchestration: one finding failure does not break whole pipeline
- Controlled AI usage: only as assistant for unknown/tier2 scenarios, never as final authority for tier1 promotion
- Auditable outputs: every finding returns structured metadata, strategy, and validation details


## System Placement in Analysis Pipeline

1. `Runtime/Architecture/Threat/Verification` stages run in `meta_orchestrator_agent`
2. Verified findings artifact becomes `validated_deduplicated_threat_model.json`
3. `AutoFixEngine.run_and_save(...)` is invoked
4. AutoFix writes `analysis/autofix_results.json`
5. Orchestrator adds:
   - `autofix_results`
   - `autofix_summary` (`total_findings`, tier distribution, applied fixes)


## High-Level Components

### 1) Data Contracts (`models.py`)

- `FixType`: `DETERMINISTIC | HYBRID | AI_ONLY`
- `Tier`: `TIER_1 | TIER_2 | TIER_3`
- `FixPattern`: registry contract for each fix archetype
- `ValidationResults`: `{syntax, static, semantic, safe}` with `passed` property
- `AutoFixResult`: per-finding output payload with strategy + metadata
- `finding_utils.py`: shared location-line normalization helper for:
  - `"start-end"` string ranges
  - `{ "start": n, "end": n }` object ranges

### 2) Registry + Classifier (`registry.py`, `classifier.py`)

- `PATTERN_REGISTRY` holds all known patterns
- classifier first infers finding language from location file extension (`.py/.js/.ts`)
- language-aware filtering prevents selecting incompatible patterns (reduces false `pattern_language_mismatch`)
- deterministic scoring uses:
  - title keyword hits
  - archetype match
  - category match
- `FindingClassifier.classify(...)` returns best pattern or `None`

### 3) Codemod Layer (`codemods/`)

- `PatchResult` contract:
  - `original_code`
  - `modified_code`
  - `diff` (unified diff)
  - `success`
  - optional metadata
- Python codemods use `libcst` with scoped transforms by line-window/evidence
- JS/TS codemods use deterministic, line-scoped transformations for high-confidence route/token/secret patterns
- Current codemods:
  - Python: hardcoded secret -> env extraction
  - Python: CORS wildcard -> env-based allowed origins
  - Python: env extraction (hybrid config-like pattern)
  - JS/TS: hardcoded secret -> `process.env.*` replacement
  - JS/TS: missing auth middleware insertion on route definitions
  - JS/TS: insecure token storage write neutralization (review-oriented safe partial fix)
  - unified diff generation normalized to strict patch-apply expectations

### 4) Validation Layer (`validators/`)

`run_strict_validation(...)` composes 4 checks:

- Syntax:
  - Python: `compile(...)`
  - JS/TS: optional `node --check` path
- Static:
  - unresolved names delta check (Python)
  - import existence check (Python)
  - env import consistency (`os.getenv` requires `os` import) (Python)
  - JS/TS currently rely on syntax + patch-safety for static confidence
- Semantic:
  - required symbols support
  - auth marker and env usage consistency checks
- Patch safety:
  - rejects broad/unrelated edits
  - rejects large removals and out-of-scope modifications

### 5) Confidence + Tiering (`confidence.py`, `tiering.py`, `policy/`)

Both modules delegate to the policy package (see [`policy/README.md`](policy/README.md))
introduced in D2-T4.

**Public API (unchanged):**
- `score_confidence(pattern, validation, diff, ai_assisted, …) -> float`
- `assign_tier(pattern, validation, confidence, has_patch, …) -> TierAssignment`

**New policy-v2 API:**
- `score_confidence_detailed(…) -> ConfidenceDecision` — full audit trail
- `assign_tier_detailed(…) -> TierDecision` — stable reason strings
- `policy.evaluator.score_confidence_v2(candidate, validation, evidence, policy) -> ConfidenceDecision`
- `policy.evaluator.assign_tier_v2(candidate, validation, evidence, confidence, policy) -> TierDecision`

**Confidence derives from (YAML-configurable):**
- Pattern reliability (`confidence_base` from registry)
- Validation status (bonuses / penalties per check)
- Diff characteristics (small-diff bonus, large-diff penalty)
- AI assistance penalty
- Exploit replay confidence blending
- Evidence adjustments (only when `evidence.source != "stub"`)

**Tiering policy (YAML-configurable):**
- `TIER_1` only for deterministic, exploit BLOCKED, all validations pass, minimal diff,
  confidence ≥ 0.82, not AI-generated; evidence gates apply when real evidence is present
- `TIER_2` for any candidate that has a safe patch but fails one or more Tier-1 gates
- `TIER_3` for no patch, unsafe patch, or hard-invalid syntax/static

**All thresholds live in YAML** — change them without editing Python:
- `policy/policies/confidence_policy.yaml`
- `policy/policies/tiering_policy.yaml`

**Policy metadata stored in `AutoFixResult.metadata`** (additive, backward-compatible):
```json
{
  "confidence_decision": { "score": 0.95, "adjustments": [...], "capped_by": [] },
  "tier_decision":       { "tier": "TIER_1", "reasons": ["tier1_requirements_satisfied"] }
}
```

### 6) AI Assistant (`ai_reasoner.py`)

- Used for:
  - unknown pattern fallback
  - optional uplift attempts from deterministic `TIER_2`
- Guardrails:
  - minimal diff response only
  - line-change cap
  - unrelated-code rejection
  - deterministic validators always run after AI patch proposal
- AI-assisted outcomes are not allowed to become `TIER_1`

### 7) Auto-Apply + PR Subsystem (`applier/`)

- `apply_patch.py`: strict unified-diff applier with hash + target checks
- `git_manager.py`: branch/stage/commit/push/clean-state operations
- `pr_creator.py`: idempotent PR creation via `gh`
- `config.py`:
  - `DRY_RUN`
  - allowed pattern scope for auto-apply
  - max PRs per run
- default allowlist includes Python and selected JS/TS deterministic patterns


## End-to-End Finding Lifecycle

For each finding:

1. Resolve source file path from finding location metadata
2. Infer language from extension
3. Classify to a registered pattern
4. Generate patch:
   - deterministic codemod if available
   - AI assist only in allowed scenarios
5. Run strict validation
6. Score confidence
7. Assign tier
8. If `TIER_1` and auto-apply enabled:
   - enforce safety gates
   - apply patch
   - post-apply validation
   - git branch/commit/push
   - create PR (if enabled and under rate limit)
9. Return `AutoFixResult`


## Auto-Apply Safety Gates

Before applying any tier1 patch:

- pattern must be in allowed scope
- validations must fully pass
- changed lines must be <= configured threshold
- exactly one file modified
- idempotency check (already-applied skip)
- repo clean-state check
- preimage hash check for target file
- rollback on failed post-apply syntax/static
- rollback on git/pr failure paths


## Output Contract

Per finding output includes:

- `finding_id`
- `pattern_id`
- `tier`
- `patch`
- `confidence`
- `validation_results`:
  - `syntax`
  - `static`
  - `semantic`
  - `safe`
- `strategy`
- `metadata` (file path, apply/pr status, failure reason, etc.)


## Error Handling and Fault Isolation

- Per-finding `try/except` in engine loop
- If one finding fails, engine emits `processing_error` for that item and continues
- Unknown/missing source gracefully yields `source_unavailable`
- All failures degrade to safe tiers rather than crashing pipeline


## Path Resolution Strategy

AutoFix supports multiple file-path forms in findings:

- absolute paths
- workspace-relative paths
- repo-qualified paths like `repo/codebase/...`
- normalized repo-name variants (`org/repo`, `org_repo`, `org-repo`, leaf name)

This avoids false `source_unavailable` outcomes when orchestrator outputs and repo folder names differ in formatting.

Line-window extraction for codemods/patch-safety now also supports both line formats emitted by upstream artifacts:

- string range: `"12-18"`
- object range: `{ "start": 12, "end": 18 }`


## Git/PR Behavior

- branch format: `autofix/<finding_id>`
- commit format: `fix(security): <finding_title>`
- PR title: `AutoFix: <finding_title>`
- PR body contains vulnerability summary, fix explanation, validation JSON, confidence
- idempotency:
  - existing branch/PR detection
  - already-applied patch skip path


## Operational Modes

- Dry-run simulation:
  - reports tier1 apply intent without mutating files
- Real apply mode:
  - writes files and attempts branch/commit/push/pr
- PR enabled/disabled:
  - can apply and commit without opening PR if desired


## Orchestrator Output Nuance

When the meta orchestrator falls back (for example, SDK response extraction warning), `last_cli_output.json` may contain minimal placeholders (including empty findings), even if the real artifact files were generated correctly under `analysis/`.

Operational guidance:

- treat `analysis/validated_deduplicated_threat_model.json` as the authoritative AutoFix input artifact
- treat `analysis/autofix_results.json` as authoritative AutoFix output
- do not rely solely on fallback-minimal sections in `last_cli_output.json` for finding counts


## Known Constraints (Current Implementation)

- JS/TS deterministic coverage is now present for hardcoded secrets and missing-auth route cases, but not all JS/TS security archetypes are codemodded yet
- Some JS/TS token-storage findings are intentionally emitted as partial/remediation guidance rather than full auth redesign
- Some hybrid patterns intentionally return review-oriented outcomes when deterministic codemod is unavailable
- Auto-apply requires an actual git clone context with `.git` available in the target repo root
- `ALLOWED_AUTO_FIX_PATTERNS` currently includes `env_config`, but there is no active `env_config` pattern id in `registry.py`; this entry is effectively inert until a matching pattern is added


## Current Pattern Coverage Snapshot

- Python deterministic:
  - `hardcoded_secret`
  - `cors_wildcard`
- Python hybrid/AI-assisted:
  - `missing_auth_check`
  - `csrf_missing`
  - `idor` (AI-only)
- JavaScript deterministic/hybrid:
  - `hardcoded_secret_js`
  - `missing_auth_check_js`
  - `insecure_token_storage_js`
- TypeScript deterministic/hybrid:
  - `hardcoded_secret_ts`
  - `missing_auth_check_ts`
  - `insecure_token_storage_ts`


## File/Module Map

- `engine.py`: orchestrator core
- `models.py`: typed contracts
- `registry.py`: pattern catalog + deterministic scoring
- `classifier.py`: thin classification adapter
- `codemods/`: transformation implementations
- `validators/`: strict validation suite
- `confidence.py`: confidence scoring
- `tiering.py`: tier policy
- `ai_reasoner.py`: bounded AI assistant
- `applier/`: patch apply + git + PR automation
- `tests/`: behavioral and adversarial coverage


## Extension Guide

To add a new deterministic pattern safely:

1. Add `FixPattern` entry in `registry.py`
2. Implement codemod function returning `PatchResult`
3. Add semantic/static validators if needed
4. Add tests:
   - positive patch generation
   - no-op safety
   - adversarial input
   - tier expectation
5. Decide whether pattern can be auto-applied and include/exclude in allowed scope


## Security Posture Summary

AutoFix is designed as a constrained patching system, not a code generator:

- deterministic checks govern acceptance
- validators are mandatory for every patch candidate
- tier1 automation is gated and reversible
- AI suggestions are advisory and bounded
- failures default to conservative tiers rather than risky mutation


## Regression Harness (D2-T5)

The AutoFix regression harness lives under `tests/eval/`.

It runs a small golden corpus of JS/TS findings through the full engine pipeline
and compares aggregate quality metrics against a committed baseline.  It is
usable in CI to fail PRs that regress patch quality.

See `tests/eval/README.md` for full documentation on:
- how to add new eval cases
- how to update the baseline after intentional improvements
- how to run the harness locally
- how evidence profiles allow future Context Graph injection without KG imports

Quick start:

```bash
cd backend
pytest project_analysis/Auto/tests/eval -q
```
