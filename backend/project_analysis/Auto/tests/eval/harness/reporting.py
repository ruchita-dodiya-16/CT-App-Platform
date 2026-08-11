"""Reporting utilities for the AutoFix eval harness.

Outputs
-------
- ``autofix_eval_report.json``   — full per-case results + metrics.
- ``autofix_eval_metrics.json``  — metrics only (dashboard-friendly).
- ``autofix_eval_summary.md``    — human-readable markdown summary.

Rules
-----
- No full source code in reports.
- Include version, timestamp, git SHA.
- Paths are relative where possible.
- Files are written atomically (write to tmp then rename).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .contracts import EvalMetrics, EvalReport

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def write_eval_report(report: EvalReport, output_path: Path) -> None:
    """Write the full eval report as JSON to *output_path*.

    Parameters
    ----------
    report:
        The completed ``EvalReport`` from ``run_eval_suite``.
    output_path:
        Destination file path.  Parent directories are created if needed.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(report.to_dict(), indent=2)
    _atomic_write(output_path, content)


def write_metrics_summary(metrics: EvalMetrics, output_path: Path) -> None:
    """Write only the metrics dict as JSON to *output_path*.

    Useful when the full report is too large for dashboard ingestion.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(metrics.to_dict(), indent=2)
    _atomic_write(output_path, content)


def render_markdown_summary(report: EvalReport) -> str:
    """Render a human-readable markdown summary of *report*.

    The summary includes:
    - Run metadata (version, timestamp, git SHA).
    - Aggregate metrics table.
    - Tier distribution.
    - Top failure reasons.
    - Per-case status table.
    """
    m = report.metrics
    lines: list[str] = []

    # Header
    lines.append("# AutoFix Eval Report")
    lines.append("")
    lines.append(f"**Version:** {report.version}  ")
    lines.append(f"**Generated:** {report.generated_at.strftime('%Y-%m-%d %H:%M:%S UTC')}  ")
    if report.git_sha:
        lines.append(f"**Git SHA:** `{report.git_sha}`  ")
    lines.append("")

    # Summary counts
    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|--------|-------|")
    lines.append(f"| Total cases | {m.total_cases} |")
    lines.append(f"| Passed | {m.passed_cases} |")
    lines.append(f"| Failed | {m.failed_cases} |")
    lines.append(f"| Skipped | {m.skipped_cases} |")
    lines.append(f"| Errors | {m.error_cases} |")
    lines.append("")

    # Rates
    lines.append("## Rates")
    lines.append("")
    lines.append("| Metric | Rate |")
    lines.append("|--------|------|")
    lines.append(f"| Patch generation rate | {m.patch_generation_rate:.1%} |")
    lines.append(f"| Patch apply success rate | {m.patch_apply_success_rate:.1%} |")
    lines.append(f"| Validation pass rate | {m.validation_pass_rate:.1%} |")
    lines.append(f"| Syntax valid rate | {m.syntax_valid_rate:.1%} |")
    lines.append(f"| LLM usage count | {m.llm_usage_count} |")
    wdr = f"{m.watchdog_revert_rate:.1%}" if m.watchdog_revert_rate is not None else "N/A (not implemented)"
    lines.append(f"| Watchdog revert rate | {wdr} |")
    lines.append("")

    # Changed lines
    lines.append("## Diff Size")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|--------|-------|")
    lines.append(f"| Avg changed lines | {m.avg_changed_lines:.1f} |")
    lines.append(f"| p95 changed lines | {m.p95_changed_lines:.1f} |")
    lines.append("")

    # Tier distribution
    lines.append("## Tier Distribution")
    lines.append("")
    lines.append("| Tier | Count |")
    lines.append("|------|-------|")
    for tier, count in sorted(m.tier_distribution.items()):
        lines.append(f"| {tier} | {count} |")
    lines.append("")

    # Category distribution
    if m.category_distribution:
        lines.append("## Category Distribution")
        lines.append("")
        lines.append("| Category | Count |")
        lines.append("|----------|-------|")
        for cat, count in m.category_distribution.items():
            lines.append(f"| {cat} | {count} |")
        lines.append("")

    # Failure reasons
    if m.failure_reason_counts:
        lines.append("## Top Failure Reasons")
        lines.append("")
        lines.append("| Reason | Count |")
        lines.append("|--------|-------|")
        for reason, count in list(m.failure_reason_counts.items())[:10]:
            lines.append(f"| `{reason}` | {count} |")
        lines.append("")

    # Baseline comparison
    if report.baseline_comparison:
        comp = report.baseline_comparison
        regressions = comp.get("regressions") or []
        improvements = comp.get("improvements") or []
        lines.append("## Baseline Comparison")
        lines.append("")
        if not regressions:
            lines.append("✅ **No regressions detected.**")
        else:
            lines.append(f"❌ **{len(regressions)} regression(s) detected:**")
            for r in regressions:
                lines.append(f"  - {r}")
        if improvements:
            lines.append("")
            lines.append(f"📈 **{len(improvements)} improvement(s):**")
            for imp in improvements:
                lines.append(f"  - {imp}")
        lines.append("")

    # Per-case table
    lines.append("## Per-Case Results")
    lines.append("")
    lines.append("| Case ID | Category | Language | Status | Tier | Patch | Validation | Lines |")
    lines.append("|---------|----------|----------|--------|------|-------|------------|-------|")
    for case in report.cases:
        status_icon = {"passed": "✅", "failed": "❌", "skipped": "⏭", "error": "💥"}.get(case.status, case.status)
        tier_str = case.tier or "—"
        patch_str = "yes" if case.patch_generated else "no"
        val_str = "pass" if case.validation_passed else "fail"
        lines_str = str(case.changed_lines) if case.patch_generated else "—"
        lines.append(
            f"| {case.case_id} | {case.category} | {case.language} "
            f"| {status_icon} {case.status} | {tier_str} | {patch_str} "
            f"| {val_str} | {lines_str} |"
        )
    lines.append("")

    return "\n".join(lines)


def write_markdown_summary(report: EvalReport, output_path: Path) -> None:
    """Write the markdown summary to *output_path*."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = render_markdown_summary(report)
    _atomic_write(output_path, content)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _atomic_write(path: Path, content: str) -> None:
    """Write *content* to *path* atomically via a temp file."""
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".tmp_eval_")
    try:
        with open(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        Path(tmp).replace(path)
    except Exception:
        try:
            Path(tmp).unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass
        raise
