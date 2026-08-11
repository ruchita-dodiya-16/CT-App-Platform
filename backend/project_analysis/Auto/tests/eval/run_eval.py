"""CLI entry point for the AutoFix D2-T5 eval harness.

Usage
-----
::

    # From the backend/ directory:
    python -m project_analysis.Auto.tests.eval.run_eval --output-dir /tmp/autofix-eval

    # From anywhere (with PYTHONPATH set):
    python /path/to/run_eval.py --output-dir /tmp/autofix-eval

Exit codes
----------
0 — eval suite passed (or --no-fail-on-regression was given).
1 — regression detected.
2 — harness configuration / setup error.

Options
-------
--output-dir DIR    Write JSON and markdown reports to this directory.
--no-fail-on-regression
                    Exit 0 even when regressions are detected (useful when
                    generating reports without blocking CI).
--update-baseline   After running, overwrite
                    fixtures/baselines/expected_metrics.json with the fresh
                    metrics.  Use only after a deliberate quality improvement.
--verbose           Print per-case results to stdout.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure backend/ is on sys.path when run directly.
_HERE = Path(__file__).resolve().parent
_BACKEND = _HERE.parent.parent.parent.parent  # backend/
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def main(argv: list[str] | None = None) -> int:
    """Run the eval harness and return an exit code."""
    parser = argparse.ArgumentParser(
        description="AutoFix D2-T5 eval + regression harness",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write JSON and markdown reports.",
    )
    parser.add_argument(
        "--no-fail-on-regression",
        action="store_true",
        default=False,
        help="Exit 0 even when regressions are detected.",
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        default=False,
        help="Update fixtures/baselines/expected_metrics.json with fresh metrics.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        default=False,
        help="Print per-case results to stdout.",
    )
    args = parser.parse_args(argv)

    # Import harness modules after path setup.
    try:
        from project_analysis.Auto.tests.eval.harness.baseline import (
            DEFAULT_THRESHOLDS,
            compare_to_baseline,
            load_baseline_metrics,
            write_baseline,
        )
        from project_analysis.Auto.tests.eval.harness.contracts import EvalRunConfig
        from project_analysis.Auto.tests.eval.harness.corpus import load_eval_cases
        from project_analysis.Auto.tests.eval.harness.reporting import (
            write_eval_report,
            write_markdown_summary,
            write_metrics_summary,
        )
        from project_analysis.Auto.tests.eval.harness.runner import run_eval_suite
    except ImportError as exc:
        print(f"ERROR: Failed to import eval harness: {exc}", file=sys.stderr)
        return 2

    # Load cases.
    try:
        cases = load_eval_cases()
    except Exception as exc:
        print(f"ERROR: Failed to load eval cases: {exc}", file=sys.stderr)
        return 2

    print(f"Running AutoFix eval harness: {len(cases)} cases...", flush=True)

    # Run suite.
    import tempfile

    with tempfile.TemporaryDirectory(prefix="autofix_eval_") as tmp:
        config = EvalRunConfig(
            enable_llm=False,
            use_fake_llm=True,
            enable_apply=False,
            output_dir=args.output_dir,
        )
        report = run_eval_suite(cases=cases, tmp_path=Path(tmp), config=config)

    m = report.metrics
    print(f"Cases: {m.total_cases} total | {m.passed_cases} passed | {m.failed_cases} failed | {m.error_cases} errors")
    print(
        f"Rates: patch_gen={m.patch_generation_rate:.0%} "
        f"apply={m.patch_apply_success_rate:.0%} "
        f"validation={m.validation_pass_rate:.0%} "
        f"syntax={m.syntax_valid_rate:.0%}"
    )
    print(f"Tiers: {m.tier_distribution}")

    if args.verbose:
        print("\nPer-case results:")
        for r in report.cases:
            print(
                f"  [{r.status:7s}] {r.case_id:45s} tier={r.tier or '—':6s} "
                f"patch={'yes' if r.patch_generated else 'no '} "
                f"lines={r.changed_lines}"
            )

    # Write reports.
    if args.output_dir:
        out = args.output_dir
        out.mkdir(parents=True, exist_ok=True)
        write_eval_report(report, out / "autofix_eval_report.json")
        write_metrics_summary(m, out / "autofix_eval_metrics.json")
        write_markdown_summary(report, out / "autofix_eval_summary.md")
        print(f"\nReports written to: {out}")

    # Baseline comparison.
    regression_detected = False
    try:
        baseline = load_baseline_metrics()
        comparison = compare_to_baseline(m, baseline, DEFAULT_THRESHOLDS)

        # Attach comparison to report for display.
        regressions = comparison.get("regressions") or []
        improvements = comparison.get("improvements") or []

        if regressions:
            print(f"\nREGRESSIONS DETECTED ({len(regressions)}):")
            for r in regressions:
                print(f"  - {r}")
            regression_detected = True
        else:
            print("\nNo regressions detected against baseline.")

        if improvements:
            print(f"\nImprovements ({len(improvements)}):")
            for imp in improvements:
                print(f"  + {imp}")

    except FileNotFoundError:
        print("\nWARNING: No baseline file found. Skipping regression check.")
        print("Run with --update-baseline to create an initial baseline.")

    # Optionally update baseline.
    if args.update_baseline:
        write_baseline(m)
        print("\nBaseline updated: fixtures/baselines/expected_metrics.json")

    if regression_detected and not args.no_fail_on_regression:
        print("\nExit 1: regression detected.", file=sys.stderr)
        return 1

    print("\nExit 0: eval harness completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
