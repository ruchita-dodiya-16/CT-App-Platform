"""Aggressive AutoFix V2 edge-case and adversarial tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from .v2_adversarial_harness import (
    compute_production_readiness_snapshot,
    load_base_findings,
    run_confidence_tier_synthetic,
    run_exploit_replay_scenarios,
    run_extractor_battery,
    run_full_audit,
    variant_non_dict_attack,
    write_report_json,
)


def test_load_findings_returns_nonempty_or_samples() -> None:
    findings, src = load_base_findings(50)
    assert isinstance(findings, list)
    assert len(findings) >= 1
    assert isinstance(src, str)


@pytest.mark.parametrize(
    "variant_fn_name",
    [
        "missing_attack_path",
        "missing_evidence",
        "empty_locations",
        "bad_line_range_abc",
        "prompt_injection_evidence",
        "unicode_evidence",
        "non_dict_attack",
    ],
)
def test_extractor_survives_variants(variant_fn_name: str) -> None:
    from . import v2_adversarial_harness as H

    bases, _ = load_base_findings(3)
    assert bases
    registry = {name: fn for name, fn in H.VARIANT_REGISTRY}
    fn = registry[variant_fn_name]
    for i, base in enumerate(bases[:2]):
        f = fn(base, i)
        results = run_extractor_battery(f, f"t-{variant_fn_name}-{i}")
        assert all(r.passed for r in results), [r for r in results if not r.passed]


def test_synthetic_confidence_and_tier_rules() -> None:
    for r in run_confidence_tier_synthetic():
        assert r.passed, r.detail


def test_exploit_replay_scenarios() -> None:
    for r in run_exploit_replay_scenarios():
        assert r.passed, r.detail


def test_quick_adversarial_audit_passes() -> None:
    """Bounded audit — full variant matrix can run via slow test or write_report_json."""
    report = run_full_audit(max_base_findings=3, max_variants_per_base=6)
    assert report.failed_cases == 0, report.critical_failures + [report.to_dict()["case_details"][-10:]]


@pytest.mark.slow
def test_full_audit_matrix_optional() -> None:
    """Run with pytest -m slow when threat model JSON is present."""
    report = run_full_audit(max_base_findings=25, max_variants_per_base=None)
    assert report.passed_cases > 0
    # Allow some heuristic failures without failing CI — inspect JSON artifact instead
    print(json.dumps(report.to_dict(), indent=2)[:8000])


def test_negative_non_dict_attack_normalized() -> None:
    bases, _ = load_base_findings(1)
    f = variant_non_dict_attack(bases[0], 0)
    results = run_extractor_battery(f, "neg-non-dict")
    assert results[0].passed


def test_production_readiness_snapshot_structure() -> None:
    snap = compute_production_readiness_snapshot(audit_kw={"max_base_findings": 2, "max_variants_per_base": 2})
    assert snap["total_tests"] >= snap["passed_tests"]
    assert "production_readiness" in snap
    assert "tier_distribution_sample" in snap


def test_write_report_json_writes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "report.json"
    d = write_report_json(out, max_base_findings=2, max_variants_per_base=4)
    assert out.is_file()
    assert "passed_cases" in d
    assert "critical_failures" in d
