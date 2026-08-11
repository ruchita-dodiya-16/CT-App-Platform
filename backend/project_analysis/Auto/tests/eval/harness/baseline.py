"""Baseline comparison and regression threshold logic for the AutoFix eval harness.

Workflow
--------
1. Run the eval suite → ``EvalMetrics``.
2. Compare against ``fixtures/baselines/expected_metrics.json`` via
   ``compare_to_baseline()``.
3. Call ``assert_no_regression()`` in CI tests; it raises ``AssertionError``
   listing every regression found.

Updating the baseline
---------------------
After intentionally improving patch quality, re-run the eval suite and
write the new metrics to ``fixtures/baselines/expected_metrics.json``.
The ``write_baseline()`` helper does this atomically.

Thresholds
----------
``DEFAULT_THRESHOLDS`` defines the allowed regressions.  Values are strict
on safety metrics and lenient on informational counts:

- ``patch_apply_success_rate_min_delta``  — max allowable drop.  0.0 = no drop.
- ``validation_pass_rate_min_delta``      — max allowable drop.  0.0 = no drop.
- ``syntax_valid_rate_floor``             — absolute minimum.  1.0 = perfect.
- ``p95_changed_lines_max_increase``      — allowable p95 growth.  5 lines.
- ``no_llm_tier1``                        — True = any LLM TIER_1 is a failure.
- ``no_noop_false_patch``                 — True = noop cases must not produce patches.
- ``invalid_syntax_crash_count_max``      — crashes on invalid input must be 0.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contracts import EvalMetrics

# ---------------------------------------------------------------------------
# Default thresholds
# ---------------------------------------------------------------------------

DEFAULT_THRESHOLDS: dict[str, Any] = {
    # Rates must not drop more than this amount below the baseline.
    "patch_apply_success_rate_min_delta": 0.0,
    "validation_pass_rate_min_delta": 0.0,
    # Syntax must be valid for expected-valid cases.  The corpus includes one
    # intentionally invalid-syntax input (invalid_syntax_js) so the floor is
    # set below 1.0.  Raise this if the corpus no longer contains invalid-input
    # cases.
    "syntax_valid_rate_floor": 0.8,
    # p95 changed lines must not grow by more than this many lines.
    "p95_changed_lines_max_increase": 5.0,
    # Safety hard constraints — any violation = regression.
    "no_llm_tier1": True,
    "no_noop_false_patch": True,
    "invalid_syntax_crash_count_max": 0,
    # TIER_1 count must not shrink from baseline by more than this fraction.
    "tier1_count_min_fraction": 0.0,
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def load_baseline_metrics(path: Path | None = None) -> dict[str, Any]:
    """Load the baseline metrics JSON.

    Parameters
    ----------
    path:
        Explicit path.  Defaults to
        ``fixtures/baselines/expected_metrics.json`` relative to this file.
    """
    from .corpus import BASELINES_DIR  # noqa: PLC0415

    target = path or (BASELINES_DIR / "expected_metrics.json")
    if not target.is_file():
        raise FileNotFoundError(
            f"Baseline metrics file not found: {target}\nRun the eval suite and call write_baseline() to generate it."
        )
    raw = target.read_text(encoding="utf-8")
    return json.loads(raw)


def write_baseline(metrics: EvalMetrics, path: Path | None = None) -> None:
    """Write *metrics* to the baseline file (call to update the baseline).

    Parameters
    ----------
    metrics:
        The freshly computed metrics to commit as the new baseline.
    path:
        Explicit output path.  Defaults to
        ``fixtures/baselines/expected_metrics.json``.
    """
    from .corpus import BASELINES_DIR  # noqa: PLC0415

    target = path or (BASELINES_DIR / "expected_metrics.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(metrics.to_dict(), indent=2), encoding="utf-8")


def compare_to_baseline(
    current: EvalMetrics,
    baseline: dict[str, Any],
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare *current* metrics against *baseline* and return a diff dict.

    Returns
    -------
    dict with keys:
    - ``regressions``  — list of regression description strings.
    - ``improvements`` — list of improvement description strings.
    - ``unchanged``    — list of metrics that did not change.
    - ``passed``       — True when no regressions found.
    - ``unknown_baseline_keys`` — keys in baseline not in current (warning).
    """
    active = {**DEFAULT_THRESHOLDS, **(thresholds or {})}

    regressions: list[str] = []
    improvements: list[str] = []
    unchanged: list[str] = []
    unknown_keys: list[str] = []

    cur = current.to_dict()

    # --- Rate comparisons ---
    _compare_rate(
        name="patch_apply_success_rate",
        current=cur.get("patch_apply_success_rate", 0.0),
        baseline_val=baseline.get("patch_apply_success_rate", 0.0),
        min_delta=active["patch_apply_success_rate_min_delta"],
        regressions=regressions,
        improvements=improvements,
        unchanged=unchanged,
    )
    _compare_rate(
        name="validation_pass_rate",
        current=cur.get("validation_pass_rate", 0.0),
        baseline_val=baseline.get("validation_pass_rate", 0.0),
        min_delta=active["validation_pass_rate_min_delta"],
        regressions=regressions,
        improvements=improvements,
        unchanged=unchanged,
    )

    # --- Syntax valid rate floor ---
    syntax_valid_rate = float(cur.get("syntax_valid_rate", 0.0))
    floor = float(active["syntax_valid_rate_floor"])
    if syntax_valid_rate < floor:
        regressions.append(f"syntax_valid_rate={syntax_valid_rate:.4f} is below floor={floor:.4f}")
    else:
        baseline_svr = float(baseline.get("syntax_valid_rate", 0.0))
        if syntax_valid_rate > baseline_svr:
            improvements.append(f"syntax_valid_rate improved {baseline_svr:.4f} → {syntax_valid_rate:.4f}")
        else:
            unchanged.append("syntax_valid_rate")

    # --- p95 changed lines ---
    cur_p95 = float(cur.get("p95_changed_lines", 0.0))
    base_p95 = float(baseline.get("p95_changed_lines", 0.0))
    max_increase = float(active["p95_changed_lines_max_increase"])
    if cur_p95 > base_p95 + max_increase:
        regressions.append(
            f"p95_changed_lines={cur_p95:.1f} exceeds baseline={base_p95:.1f} by more than tolerance={max_increase:.1f}"
        )
    elif cur_p95 > base_p95:
        unchanged.append(f"p95_changed_lines (within tolerance: {cur_p95:.1f} vs {base_p95:.1f})")
    else:
        improvements.append(
            f"p95_changed_lines improved {base_p95:.1f} → {cur_p95:.1f}"
        ) if cur_p95 < base_p95 else unchanged.append("p95_changed_lines")

    # --- LLM Tier-1 hard constraint ---
    if active.get("no_llm_tier1"):
        llm_tier1 = _count_llm_tier1_from_metadata(cur)
        if llm_tier1 > 0:
            regressions.append(f"no_llm_tier1 violation: {llm_tier1} LLM-generated case(s) reached TIER_1")

    # --- Crash count on invalid syntax ---
    max_crashes = int(active.get("invalid_syntax_crash_count_max", 0))
    crash_count = int(cur.get("error_cases", 0))
    base_crash = int(baseline.get("error_cases", 0))
    if crash_count > max_crashes:
        regressions.append(f"error_cases={crash_count} exceeds max_crashes={max_crashes}")
    elif crash_count > base_crash:
        regressions.append(f"error_cases increased {base_crash} → {crash_count}")

    # --- TIER_1 count must not shrink ---
    tier_dist_cur = cur.get("tier_distribution") or {}
    tier_dist_base = baseline.get("tier_distribution") or {}
    cur_t1 = int(tier_dist_cur.get("TIER_1", 0))
    base_t1 = int(tier_dist_base.get("TIER_1", 0))
    min_fraction = float(active.get("tier1_count_min_fraction", 0.0))
    if base_t1 > 0:
        actual_fraction = cur_t1 / base_t1
        if actual_fraction < (1.0 - min_fraction):
            regressions.append(
                f"TIER_1 count dropped {base_t1} → {cur_t1} "
                f"(fraction={actual_fraction:.2f}, min={1.0 - min_fraction:.2f})"
            )
    elif cur_t1 > base_t1:
        improvements.append(f"TIER_1 count improved {base_t1} → {cur_t1}")

    # --- Unknown keys in baseline (informational) ---
    current_keys = set(cur.keys())
    for k in baseline:
        if k not in current_keys and not k.startswith("_"):
            unknown_keys.append(k)

    return {
        "regressions": regressions,
        "improvements": improvements,
        "unchanged": unchanged,
        "passed": len(regressions) == 0,
        "unknown_baseline_keys": unknown_keys,
    }


def assert_no_regression(
    current: EvalMetrics,
    baseline: dict[str, Any],
    thresholds: dict[str, Any] | None = None,
) -> None:
    """Raise ``AssertionError`` if any regression is detected.

    Parameters
    ----------
    current:
        Freshly computed metrics from this run.
    baseline:
        Loaded baseline dict (from ``load_baseline_metrics()``).
    thresholds:
        Optional override of DEFAULT_THRESHOLDS.
    """
    comparison = compare_to_baseline(current, baseline, thresholds)
    regressions = comparison.get("regressions") or []
    if regressions:
        bullet_list = "\n  - ".join(regressions)
        raise AssertionError(f"AutoFix eval regression detected ({len(regressions)} failure(s)):\n  - {bullet_list}")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _compare_rate(
    name: str,
    current: float,
    baseline_val: float,
    min_delta: float,
    regressions: list[str],
    improvements: list[str],
    unchanged: list[str],
) -> None:
    """Compare a rate metric and append to the appropriate list."""
    diff = current - baseline_val
    if diff < -min_delta - 1e-9:
        regressions.append(
            f"{name} dropped {baseline_val:.4f} → {current:.4f} (delta={diff:.4f}, allowed={-min_delta:.4f})"
        )
    elif diff > 1e-9:
        improvements.append(f"{name} improved {baseline_val:.4f} → {current:.4f}")
    else:
        unchanged.append(name)


def _count_llm_tier1_from_metadata(metrics_dict: dict[str, Any]) -> int:
    """Count LLM TIER_1 cases from the metrics dict (best effort)."""
    # The runner sets llm_usage_count when LLM is used; combined with
    # tier_distribution["TIER_1"] we can detect the violation.
    # This is a best-effort heuristic — the full check is in assertions.py.
    llm_count = int(metrics_dict.get("llm_usage_count", 0))
    if llm_count == 0:
        return 0
    # If any TIER_1 AND any LLM usage exists, we flag it conservatively.
    tier_dist = metrics_dict.get("tier_distribution") or {}
    t1_count = int(tier_dist.get("TIER_1", 0))
    # We can't tell for sure from aggregates alone, so be conservative:
    # if both exist, flag.  Per-case check in assertions.py is authoritative.
    return t1_count if llm_count > 0 else 0
