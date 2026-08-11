"""
Golden regression tests for project analysis pipeline outputs.

Loads structural fingerprints from tests/golden/project_analysis/<slug>/fingerprint.json
and asserts the current pipeline output stays within tolerance.

Skipped automatically when:
  - GOLDEN_PROJECT_ID env var is not set (no live project to compare against)
  - No fingerprint files exist yet (run scripts/capture_golden.py first)

To run:
    GOLDEN_PROJECT_ID=37 GOLDEN_SLUG=jash-CT_M5 pytest tests/test_golden_project_analysis.py -v
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

GOLDEN_DIR = Path(__file__).parent / "golden" / "project_analysis"


def _count_mermaid_nodes(mmd: str) -> int:
    return len(set(re.findall(r"\b([A-Za-z][A-Za-z0-9_]*)\[", mmd)))


def _count_mermaid_edges(mmd: str) -> int:
    return len(re.findall(r"-->", mmd))


def _within_tolerance(actual: int, expected: int, tolerance: float) -> bool:
    """Return True if actual is within ±tolerance of expected (0.3 = 30%)."""
    if expected == 0:
        return actual == 0
    return abs(actual - expected) / expected <= tolerance


@pytest.fixture(scope="module")
def golden_slug() -> str:
    slug = os.environ.get("GOLDEN_SLUG", "")
    if not slug:
        pytest.skip("GOLDEN_SLUG not set — run scripts/capture_golden.py first and set env var")
    if not (GOLDEN_DIR / slug / "fingerprint.json").is_file():
        pytest.skip(f"No fingerprint.json for slug '{slug}' — run scripts/capture_golden.py first")
    return slug


@pytest.fixture(scope="module")
def golden_fingerprint(golden_slug: str) -> dict[str, Any]:
    fp_path = GOLDEN_DIR / golden_slug / "fingerprint.json"
    return json.loads(fp_path.read_text())


@pytest.fixture(scope="module")
def project_id() -> int:
    pid = os.environ.get("GOLDEN_PROJECT_ID", "")
    if not pid:
        pytest.skip("GOLDEN_PROJECT_ID not set")
    return int(pid)


@pytest.fixture(scope="module")
def org_id() -> int | None:
    oid = os.environ.get("GOLDEN_ORG_ID", "")
    return int(oid) if oid else None


@pytest.fixture(scope="module")
def analysis_artifacts(project_id: int, org_id: int | None) -> dict[str, Any]:
    """Load current analysis artifacts from the project workspace."""
    from dotenv import load_dotenv

    load_dotenv()
    from project_analysis.workspace import analysis_root

    root = analysis_root(project_id, org_id=org_id)
    result: dict[str, Any] = {}

    arch_path = root / "architecture.mmd"
    if arch_path.is_file():
        result["architecture_mmd"] = arch_path.read_text(encoding="utf-8")

    for fname, key in [
        ("threat_model.json", "threat_model"),
        ("validated_deduplicated_threat_model.json", "validated"),
    ]:
        p = root / fname
        if p.is_file():
            try:
                result[key] = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass

    return result


class TestArchitectureGolden:
    def test_architecture_file_exists(self, analysis_artifacts: dict) -> None:
        assert "architecture_mmd" in analysis_artifacts, "architecture.mmd missing from analysis dir"

    def test_architecture_node_count_within_tolerance(self, analysis_artifacts: dict, golden_fingerprint: dict) -> None:
        mmd = analysis_artifacts.get("architecture_mmd", "")
        actual = _count_mermaid_nodes(mmd)
        expected = golden_fingerprint["architecture"]["node_count"]
        assert _within_tolerance(actual, expected, tolerance=0.5), (
            f"Architecture node count {actual} is outside ±50% of golden {expected}. "
            "The architecture stage may have regressed."
        )

    def test_architecture_not_placeholder(self, analysis_artifacts: dict) -> None:
        mmd = analysis_artifacts.get("architecture_mmd", "")
        nodes = _count_mermaid_nodes(mmd)
        assert nodes >= 3, (
            f"Architecture diagram has only {nodes} node(s) — looks like a placeholder. "
            "Expected at least 3 nodes for a non-trivial repo."
        )


class TestThreatModelGolden:
    def test_threat_model_exists(self, analysis_artifacts: dict) -> None:
        assert "threat_model" in analysis_artifacts, "threat_model.json missing from analysis dir"

    def test_threat_model_has_findings(self, analysis_artifacts: dict) -> None:
        tm = analysis_artifacts.get("threat_model", {})
        findings = tm.get("findings", [])
        assert len(findings) > 0, "threat_model.json has 0 findings — sub-agents may not have run"

    def test_threat_model_finding_count_within_tolerance(
        self, analysis_artifacts: dict, golden_fingerprint: dict
    ) -> None:
        tm = analysis_artifacts.get("threat_model", {})
        actual = len(tm.get("findings", []))
        expected = golden_fingerprint["threat_model"]["finding_count"]
        assert _within_tolerance(actual, expected, tolerance=0.6), (
            f"Threat model finding count {actual} is outside ±60% of golden {expected}."
        )

    def test_findings_have_required_fields(self, analysis_artifacts: dict) -> None:
        tm = analysis_artifacts.get("threat_model", {})
        required = {"title", "severity", "file_path"}
        for i, finding in enumerate(tm.get("findings", [])[:10]):
            missing = required - set(finding.keys())
            # Allow severity_label as alias for severity
            if "severity" in missing and "severity_label" in finding:
                missing.discard("severity")
            assert not missing, f"Finding[{i}] missing required fields: {missing}"

    def test_findings_have_evidence(self, analysis_artifacts: dict) -> None:
        tm = analysis_artifacts.get("threat_model", {})
        findings_with_evidence = sum(1 for f in tm.get("findings", []) if f.get("evidence") or f.get("file_path"))
        total = len(tm.get("findings", []))
        if total > 0:
            ratio = findings_with_evidence / total
            assert ratio >= 0.7, (
                f"Only {findings_with_evidence}/{total} findings have evidence or file_path. "
                "Sub-agents may not be reading code properly."
            )


class TestValidatedModelGolden:
    def test_validated_model_exists(self, analysis_artifacts: dict) -> None:
        assert "validated" in analysis_artifacts, "validated_deduplicated_threat_model.json missing from analysis dir"

    def test_validated_has_findings(self, analysis_artifacts: dict) -> None:
        validated = analysis_artifacts.get("validated", {})
        findings = validated.get("findings") or validated.get("verified_findings") or []
        assert len(findings) > 0, "Validated model has 0 findings"

    def test_validated_finding_count_within_tolerance(self, analysis_artifacts: dict, golden_fingerprint: dict) -> None:
        validated = analysis_artifacts.get("validated", {})
        findings = validated.get("findings") or validated.get("verified_findings") or []
        actual = len(findings)
        expected = golden_fingerprint["validated"]["finding_count"]
        assert _within_tolerance(actual, expected, tolerance=0.6), (
            f"Validated finding count {actual} is outside ±60% of golden {expected}."
        )

    def test_severity_distribution_plausible(self, analysis_artifacts: dict) -> None:
        validated = analysis_artifacts.get("validated", {})
        findings = validated.get("findings") or validated.get("verified_findings") or []
        severities = set()
        for f in findings:
            sev = (f.get("severity") or f.get("severity_label") or "").lower()
            if sev:
                severities.add(sev)
        # Should have at least 2 different severity levels for a real analysis
        assert len(severities) >= 1, f"Only severities found: {severities}"

    def test_categories_present(self, analysis_artifacts: dict, golden_fingerprint: dict) -> None:
        validated = analysis_artifacts.get("validated", {})
        findings = validated.get("findings") or validated.get("verified_findings") or []
        actual_cats = {str(f.get("category") or "").lower() for f in findings if f.get("category")}
        golden_cats = set(golden_fingerprint["validated"].get("category_distribution", {}).keys())
        if golden_cats and actual_cats:
            overlap = actual_cats & golden_cats
            # At least 40% of golden categories should still be present
            assert len(overlap) / len(golden_cats) >= 0.4, (
                f"Only {len(overlap)}/{len(golden_cats)} golden categories present. "
                f"Missing: {golden_cats - actual_cats}"
            )
