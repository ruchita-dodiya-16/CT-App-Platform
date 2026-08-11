"""Offline AutoFix Brain benchmark.

Run from the backend directory:

    python -m project_analysis.Auto.tests.eval.run_autofix_brain_benchmark

The benchmark executes the same fixed eval finding set in three modes:
baseline (no Brain context), fake_brain (plain fake context injected into the
engine), and brain_outage_fail_open (empty context). It does not call Brain,
GitHub, LLM providers, or external scanners.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_BACKEND = _HERE.parent.parent.parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _brain_context_map(finding: dict[str, Any], *, enabled: bool) -> dict[str, dict[str, Any]]:
    if not enabled:
        return {}
    from project_analysis.Auto.tests.eval.harness.fake_services import fake_brain_context_for_finding

    context = fake_brain_context_for_finding(finding)
    finding_id = str(finding.get("id") or finding.get("finding_id") or "finding_1")
    return {
        finding_id: context,
        "finding_1": context,
    }


def _run_engine_case(case, tmp_path: Path, *, brain_context: bool) -> tuple[Any, dict[str, Any]]:
    from project_analysis.Auto.engine import AutoFixEngine
    from project_analysis.Auto.tests.eval.harness.corpus import copy_case_repo_to_tmp, load_finding
    from project_analysis.Auto.tests.eval.harness.runner import _build_case_result

    started = time.monotonic()
    case_tmp = copy_case_repo_to_tmp(case, tmp_path)
    source_file = case_tmp / case.metadata.get("input_filename", "input.js")
    finding = load_finding(case, source_file)

    env_overrides = {
        "AUTOFIX_ENABLE_AUTO_APPLY_TIER1": "0",
        "AUTOFIX_DRY_RUN": "1",
        "AUTOFIX_ENABLE_PR": "0",
        "AUTOFIX_LLM_ENABLED": "0",
        "AUTOFIX_LLM_PROVIDER": "fake",
        "AUTOFIX_VALIDATOR_PROBES": "noop",
        "AUTOFIX_SANDBOX_RUNNER": "noop",
        "AUTOFIX_EXPLOIT_REPLAY_ENABLED": "0",
    }
    old_env = {key: os.environ.get(key) for key in env_overrides}
    os.environ.update(env_overrides)
    try:
        engine = AutoFixEngine(
            project_id=0,
            enable_ai_reasoner=False,
            brain_context_by_finding=_brain_context_map(finding, enabled=brain_context),
        )
        report = engine.run(validated_payload={"findings": [finding]})
    finally:
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    raw_result = (report.get("autofix_results") or [{}])[0]
    duration_ms = int((time.monotonic() - started) * 1000)
    return _build_case_result(case, raw_result, source_file, duration_ms), raw_result


def _run_mode(cases: list[Any], *, mode: str, brain_context: bool) -> dict[str, Any]:
    from project_analysis.Auto.tests.eval.harness.contracts import EvalCaseResult
    from project_analysis.Auto.tests.eval.harness.metrics import compute_metrics

    with tempfile.TemporaryDirectory(prefix=f"autofix_brain_{mode}_") as tmp:
        base = Path(tmp)
        results = []
        raw_results = []
        engine_errors = []
        for case in cases:
            try:
                result, raw_result = _run_engine_case(
                    case,
                    base,
                    brain_context=brain_context,
                )
            except Exception as exc:  # noqa: BLE001
                error = f"{type(exc).__name__}: {exc}"
                engine_errors.append({"case_id": case.case_id, "error": error})
                result = EvalCaseResult(
                    case_id=case.case_id,
                    status="error",
                    category=case.category,
                    language=case.language,
                    errors=(error,),
                )
                raw_result = {"metadata": {}, "error": error}
            results.append(result)
            raw_results.append(raw_result)

    metrics = compute_metrics(results)
    brain_changed = 0
    for raw in raw_results:
        metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
        audit = metadata.get("brain_context_audit") if isinstance(metadata.get("brain_context_audit"), dict) else {}
        if audit.get("has_prompt_context") or audit.get("evidence_keys"):
            brain_changed += 1
    total = max(1, len(results))
    correctness_score = round(sum(1 for result in results if result.status == "passed") / total, 4)
    return {
        "mode": mode,
        "metrics": {
            "fix_success_rate": metrics.patch_generation_rate,
            "validation_pass_rate": metrics.validation_pass_rate,
            "patch_correctness_score": correctness_score,
            "patch_apply_success_rate": metrics.patch_apply_success_rate,
            "tier_distribution": metrics.tier_distribution,
            "brain_changed_prompt_or_evidence_count": brain_changed,
        },
        "engine_errors": engine_errors,
        "measurement_note": (
            "Full AutoFix engine execution" if not engine_errors else
            "Engine dependencies unavailable; report contains harness error metrics only."
        ),
        "cases": [result.to_dict() for result in results],
    }


def _delta(fake_brain: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    brain_metrics = fake_brain["metrics"]
    base_metrics = baseline["metrics"]
    regressions: list[str] = []
    if brain_metrics["validation_pass_rate"] < base_metrics["validation_pass_rate"]:
        regressions.append("validation_pass_rate decreased")
    if brain_metrics["patch_correctness_score"] < base_metrics["patch_correctness_score"]:
        regressions.append("patch_correctness_score decreased")
    return {
        "fix_success_rate_delta": round(
            brain_metrics["fix_success_rate"] - base_metrics["fix_success_rate"], 4
        ),
        "validation_pass_rate_delta": round(
            brain_metrics["validation_pass_rate"] - base_metrics["validation_pass_rate"], 4
        ),
        "patch_correctness_score_delta": round(
            brain_metrics["patch_correctness_score"] - base_metrics["patch_correctness_score"], 4
        ),
        "tier_distribution_delta": {
            tier: brain_metrics["tier_distribution"].get(tier, 0)
            - base_metrics["tier_distribution"].get(tier, 0)
            for tier in ("TIER_1", "TIER_2", "TIER_3")
        },
        "regressions_vs_baseline": regressions,
    }


def _pass_conditions(report: dict[str, Any]) -> dict[str, Any]:
    baseline = report["modes"]["baseline"]["metrics"]
    brain = report["modes"]["fake_brain"]["metrics"]
    outage = report["modes"]["brain_outage_fail_open"]["metrics"]
    no_engine_errors = not any(
        report["modes"][mode].get("engine_errors")
        for mode in ("baseline", "fake_brain", "brain_outage_fail_open")
    )
    conditions = {
        "engine_executed_all_modes": no_engine_errors,
        "brain_validation_not_lower": brain["validation_pass_rate"] >= baseline["validation_pass_rate"],
        "brain_quality_not_lower": brain["patch_correctness_score"] >= baseline["patch_correctness_score"],
        "outage_matches_baseline": outage == baseline,
    }
    return {
        **conditions,
        "passed": all(conditions.values()),
        "note": (
            "Fake Brain context measures prompt/evidence injection with deterministic "
            "offline fixtures; it does not measure live Brain retrieval quality."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline AutoFix Brain benchmark")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional JSON report path.",
    )
    parser.add_argument(
        "--case",
        action="append",
        default=None,
        help="Run only the named case id. Can be passed multiple times.",
    )
    args = parser.parse_args(argv)

    from project_analysis.Auto.tests.eval.harness.corpus import load_eval_cases

    cases = load_eval_cases()
    if args.case:
        wanted = set(args.case)
        cases = [case for case in cases if case.case_id in wanted]
    if not cases:
        print("ERROR: no benchmark cases selected", file=sys.stderr)
        return 2

    baseline = _run_mode(cases, mode="baseline", brain_context=False)
    fake_brain = _run_mode(cases, mode="fake_brain", brain_context=True)
    outage = _run_mode(cases, mode="brain_outage_fail_open", brain_context=False)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "fixed_finding_set": [case.case_id for case in cases],
        "modes": {
            "baseline": baseline,
            "fake_brain": fake_brain,
            "brain_outage_fail_open": outage,
        },
        "delta": _delta(fake_brain, baseline),
    }
    report["pass_conditions"] = _pass_conditions(report)

    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
        print(f"Wrote AutoFix Brain benchmark report: {args.output}")
    print(encoded)
    return 0 if report["pass_conditions"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
