# AutoFix Policy Package

YAML-driven, graph-ready confidence scoring and tier assignment for the AutoFix engine.

## Overview

The `policy/` package externalises all thresholds, adjustments, and gates that previously
lived as magic numbers in `confidence.py` and `tiering.py`.  Every decision is now:

- **Auditable**: `ConfidenceDecision` and `TierDecision` carry full adjustment trails.
- **Tunable**: change thresholds in YAML without touching Python code.
- **Graph-ready**: `EvidenceSummary` is the seam for future Context Graph / KG injection.
- **Backward-compatible**: existing callers of `score_confidence` and `assign_tier` are
  unchanged — they receive the same return types with identical semantics.

---

## Module map

| File | Purpose |
|------|---------|
| `contracts.py` | Typed input/output models (frozen dataclasses) |
| `reasons.py` | Stable reason string constants |
| `loader.py` | YAML policy loader with caching and env-var overrides |
| `evaluator.py` | `score_confidence_v2` and `assign_tier_v2` — the core algorithms |
| `defaults.py` | Env-var helpers (booleans, paths) |
| `policies/confidence_policy.yaml` | Default confidence scoring policy |
| `policies/tiering_policy.yaml` | Default tiering policy |

---

## Key invariants

1. **LLM candidates can never be Tier-1.**
   `assign_tier_v2` enforces this regardless of confidence or evidence.
   `LLMDecision.allowed_tier` validates this at the contract level.

2. **Stub evidence skips all evidence-based adjustments.**
   When `evidence.source == "stub"` (the default when no Context Graph is available),
   the evaluator produces identical results to the pre-v2 code.  This is the backward-
   compatibility guarantee.

3. **Policy defaults mirror the original hardcoded values.**
   Changing the YAML defaults would change behaviour; always test before deploying.

4. **Every adjustment is recorded.**
   `ConfidenceDecision.adjustments` is a tuple of `ConfidenceAdjustment(name, delta, reason)`.
   Inspect this in tests or logs to understand why a score moved.

5. **Tier reasons are stable strings.**
   Use constants from `policy/reasons.py`; never compare against raw string literals in
   production code.

---

## YAML policy files

### `policies/confidence_policy.yaml`

Controls all numeric adjustments to the confidence score.

```yaml
base_scores:
  deterministic: 0.88   # Fallback when pattern.confidence_base is not set
  llm: 0.55             # LLM-generated candidates start lower

validation:
  all_passed_bonus: 0.08        # Reward when all checks pass
  syntax_fail_penalty: -0.25    # Largest penalty — hard to trust broken syntax
  ...

diff_size:
  small_max_lines: 12     # ≤ 12 changed lines → bonus
  small_bonus: 0.05
  large_min_lines: 40     # > 40 changed lines → penalty
  large_penalty: -0.10

ai_penalty: -0.12          # Applied when source="llm" or generated_by="llm"

caps:
  llm_max_score: 0.79    # Must stay below tier1_confidence_floor (0.82)
  partial_evidence_max_score: 0.90
  recent_incidents_max_score: 0.85

clamp:
  min: 0.0
  max: 1.0
```

### `policies/tiering_policy.yaml`

Controls tier assignment gates and thresholds.

```yaml
thresholds:
  tier1_confidence_floor: 0.82
  tier1_rce_confidence_floor: 0.88
  tier1_critical_confidence_floor: 0.88

diff:
  max_tier1_changed_lines: 20

tier1_hard_gates:
  requires_deterministic_source: true
  requires_exploit_blocked: true
  blocks_llm_source: true
  ...

source_max_tier:
  llm: TIER_2
  unknown: TIER_2

evidence_gates:
  require_test_coverage_for_tier1_default: false
  fail_on_partial_evidence_default: false
  recent_incidents_max_tier: TIER_2
  hot_path_no_tests_max_tier: TIER_2
```

---

## Environment variables

| Variable | Default | Effect |
|----------|---------|--------|
| `AUTOFIX_CONFIDENCE_POLICY_PATH` | *(package default)* | Override confidence YAML path |
| `AUTOFIX_TIERING_POLICY_PATH` | *(package default)* | Override tiering YAML path |
| `AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1` | `0` (off) | When `1`, Tier-1 requires `evidence.has_tests=True` (only with real evidence) |
| `AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE` | `0` (off) | When `1`, partial evidence caps at Tier-2 (only with real evidence) |
| `AUTOFIX_POLICY_LLM_MAX_TIER` | `TIER_2` | Maximum tier for LLM candidates |

> **Note**: `AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1` and
> `AUTOFIX_POLICY_FAIL_ON_PARTIAL_EVIDENCE` default to `0` for backward
> compatibility.  Enable them in production once the Context Graph integration
> is complete and real evidence is injected.

---

## Contracts

### EvidenceSummary

The integration seam for future Context Graph / KG data.

```python
from project_analysis.Auto.policy.contracts import EvidenceSummary

# Stub (no real evidence — evaluator skips evidence adjustments)
ev = EvidenceSummary()  # source="stub"

# Real evidence (from Context Graph)
ev = EvidenceSummary(
    source="context_graph",
    has_tests=True,
    has_owner=True,
    is_hot_path=False,
    recent_incidents=False,
    partial=False,
    unhealthy_sources=(),
)
```

### ValidationSummary

Built from `ValidationResults` via `from_validation_results()`:

```python
from project_analysis.Auto.policy.contracts import ValidationSummary

vs = ValidationSummary.from_validation_results(validation_results, exploit_validation=ev)
```

### FixCandidateSummary

Built from the existing `assign_tier`/`score_confidence` call arguments:

```python
from project_analysis.Auto.policy.contracts import FixCandidateSummary

cs = FixCandidateSummary.from_existing_inputs(
    pattern=pattern,
    diff=diff,
    ai_assisted=ai_assisted,
    exploit_type=exploit_ctx.exploit_type,
    exploit_status=ev.status,
    severity=str(finding.get("severity") or ""),
    has_patch=patch_result.success,
)
```

### ConfidenceDecision / TierDecision

Full audit-trail objects with stable reason strings and `to_dict()` for serialization.

---

## Usage in engine

The engine stores `ConfidenceDecision.to_dict()` and `TierDecision.to_dict()` in
`AutoFixResult.metadata` under the keys `"confidence_decision"` and `"tier_decision"`.
These are **additive** — all existing result fields remain unchanged.

```python
result_metadata["confidence_decision"] = conf_decision.to_dict()
result_metadata["tier_decision"] = tier_decision.to_dict()
```

In the output JSON (`autofix_results.json`), this appears as:

```json
{
  "metadata": {
    "confidence_decision": {
      "score": 0.9501,
      "base_score": 0.92,
      "adjustments": [{"name": "validation_all_passed", "delta": 0.08, "reason": "..."}],
      "reasons": [],
      "capped_by": []
    },
    "tier_decision": {
      "tier": "TIER_1",
      "reasons": ["tier1_requirements_satisfied"],
      "confidence_score": 0.9501,
      "required_human_review": false
    }
  }
}
```

---

## Custom policy override (for tuning / experiments)

```bash
export AUTOFIX_CONFIDENCE_POLICY_PATH=/path/to/my_confidence_policy.yaml
export AUTOFIX_TIERING_POLICY_PATH=/path/to/my_tiering_policy.yaml
```

In tests, pass `reload=True` to bypass the cache after writing a custom YAML:

```python
from project_analysis.Auto.policy.loader import load_confidence_policy, clear_cache

def test_custom_policy(tmp_path):
    policy_file = tmp_path / "confidence.yaml"
    policy_file.write_text(yaml.dump({...}))
    clear_cache()
    policy = load_confidence_policy(path=policy_file, reload=True)
```

---

## Future: Context Graph integration

When Developer 1 delivers the Context Graph layer, replace `stub_evidence()` calls in
the engine with real evidence:

```python
# Current (stub):
from project_analysis.Auto.llm.evidence import stub_evidence
evidence = stub_evidence()

# Future (real evidence from Context Graph):
from kg.evidence_adapter import resolve_evidence
evidence = resolve_evidence(finding=finding, project_id=project_id)
# Returns an EvidenceSummary with source != "stub"
```

The evaluator automatically activates evidence-based gates once `evidence.is_stub` is
`False`.  No Python code changes are required — only the evidence injection point changes.
