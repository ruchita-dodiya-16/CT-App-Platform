"""Metrics computation for the AutoFix eval harness.

All functions are deterministic and produce JSON-serialisable output.
Division-by-zero is guarded throughout.
"""

from __future__ import annotations

from collections import Counter

from .contracts import EvalCaseResult, EvalMetrics

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compute_metrics(results: list[EvalCaseResult]) -> EvalMetrics:
    """Compute aggregate metrics from a list of case results.

    Parameters
    ----------
    results:
        All results from one suite run.  Empty list is valid (all zeros).
    """
    if not results:
        return EvalMetrics(
            metadata={"note": "no cases in suite"},
        )

    total = len(results)
    passed = sum(1 for r in results if r.status == "passed")
    failed = sum(1 for r in results if r.status == "failed")
    skipped = sum(1 for r in results if r.status == "skipped")
    error = sum(1 for r in results if r.status == "error")

    non_skipped = [r for r in results if r.status not in ("skipped",)]
    non_skipped_count = len(non_skipped)

    # Patch generation rate: fraction of non-skipped cases with a patch.
    patch_gen_count = sum(1 for r in non_skipped if r.patch_generated)
    patch_generation_rate = _safe_rate(patch_gen_count, non_skipped_count)

    # Patch apply success rate: among those with a patch, fraction applied.
    patched_cases = [r for r in non_skipped if r.patch_generated]
    patch_apply_count = sum(1 for r in patched_cases if r.patch_applied)
    patch_apply_success_rate = _safe_rate(patch_apply_count, len(patched_cases))

    # Validation pass rate: fraction of non-skipped cases where validation passed.
    validation_pass_count = sum(1 for r in non_skipped if r.validation_passed)
    validation_pass_rate = _safe_rate(validation_pass_count, non_skipped_count)

    # Syntax valid rate: among patched cases, fraction with syntax valid.
    syntax_checked = [r for r in patched_cases if r.syntax_valid_after_patch is not None]
    syntax_valid_count = sum(1 for r in syntax_checked if r.syntax_valid_after_patch)
    syntax_valid_rate = _safe_rate(syntax_valid_count, len(syntax_checked))

    # Distributions.
    tier_dist = tier_distribution(results)
    cat_dist = category_distribution(results)
    failure_reasons = count_failure_reasons(results)

    # Changed lines stats.
    all_changed_lines = [r.changed_lines for r in results if r.patch_generated]
    avg_lines = _safe_avg(all_changed_lines)
    p95_lines = percentile(all_changed_lines, 95)

    # LLM usage.
    llm_count = sum(1 for r in results if r.llm_used)

    # Watchdog — not yet implemented; always None.
    watchdog_rate: float | None = None

    total_duration = sum(r.duration_ms for r in results)

    return EvalMetrics(
        total_cases=total,
        passed_cases=passed,
        failed_cases=failed,
        skipped_cases=skipped,
        error_cases=error,
        patch_generation_rate=patch_generation_rate,
        patch_apply_success_rate=patch_apply_success_rate,
        validation_pass_rate=validation_pass_rate,
        syntax_valid_rate=syntax_valid_rate,
        tier_distribution=tier_dist,
        category_distribution=cat_dist,
        failure_reason_counts=failure_reasons,
        avg_changed_lines=avg_lines,
        p95_changed_lines=p95_lines,
        llm_usage_count=llm_count,
        watchdog_revert_rate=watchdog_rate,
        duration_ms_total=total_duration,
        metadata={"watchdog_note": "watchdog component not yet implemented"},
    )


def tier_distribution(results: list[EvalCaseResult]) -> dict[str, int]:
    """Return a deterministically ordered count of tier assignments.

    Tiers with zero results are still included for stability.
    """
    dist: dict[str, int] = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
    for r in results:
        if r.tier is not None:
            tier_key = r.tier if r.tier in dist else "TIER_3"
            dist[tier_key] = dist.get(tier_key, 0) + 1
    return dist


def category_distribution(results: list[EvalCaseResult]) -> dict[str, int]:
    """Return an alphabetically ordered count of category assignments."""
    counts: Counter[str] = Counter(r.category for r in results)
    return dict(sorted(counts.items()))


def count_failure_reasons(results: list[EvalCaseResult]) -> dict[str, int]:
    """Aggregate all validation failure and error strings across results.

    Returns a dict of reason → count, sorted by count descending then
    alphabetically for determinism.
    """
    counts: Counter[str] = Counter()
    for r in results:
        for reason in r.validation_failures:
            counts[reason] += 1
        for err in r.errors:
            # Truncate long error strings for readability.
            short = err[:120] if len(err) > 120 else err
            counts[short] += 1
    # Sort: highest count first, then alphabetical for ties.
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def percentile(values: list[int | float], p: float) -> float:
    """Compute the *p*-th percentile of *values*.

    Uses nearest-rank method.  Returns 0.0 for empty lists.

    Parameters
    ----------
    values:
        Numeric values (e.g. changed_lines counts).
    p:
        Percentile in [0, 100].
    """
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    # Nearest rank: ceil(p/100 * n), 1-indexed.
    rank = max(1, int(_ceil(p / 100.0 * n)))
    rank = min(rank, n)
    return float(sorted_vals[rank - 1])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_rate(numerator: int, denominator: int) -> float:
    """Return numerator / denominator, or 0.0 when denominator is zero."""
    if denominator == 0:
        return 0.0
    return round(numerator / denominator, 4)


def _safe_avg(values: list[int | float]) -> float:
    """Return mean of *values*, or 0.0 when empty."""
    if not values:
        return 0.0
    return round(sum(values) / len(values), 4)


def _ceil(x: float) -> int:
    """Integer ceiling without importing math."""
    n = int(x)
    return n + 1 if x > n else n
