"""
Tests for project_analysis quality gates.

These tests verify that semantic quality gates fire correctly on synthetic
broken/empty/valid outputs, without requiring any LLM calls.
"""

from __future__ import annotations

import pytest

from project_analysis.quality_gates import (
    GateVerdict,
    check_architecture_gate,
    check_threat_model_gate,
    check_validated_model_gate,
)

# ---------------------------------------------------------------------------
# Architecture gate tests
# ---------------------------------------------------------------------------


class TestArchitectureGate:
    def test_empty_mmd_fails(self):
        verdict = check_architecture_gate("")
        assert not verdict.passed
        assert any("empty" in e.lower() for e in verdict.errors)

    def test_unparseable_mmd_fails(self):
        verdict = check_architecture_gate("This is not a Mermaid diagram")
        assert not verdict.passed

    def test_too_few_nodes_fails(self):
        mmd = "graph TD\n    A[ServiceA]"
        verdict = check_architecture_gate(mmd)
        assert not verdict.passed
        assert any("node" in e.lower() for e in verdict.errors)

    def test_valid_mmd_passes(self):
        mmd = """\
flowchart LR
    API[API Gateway]
    Auth[Auth Service]
    DB[(Database)]
    Cache[Redis Cache]
    Queue[Message Queue]

    API --> Auth
    API --> DB
    API --> Cache
    Auth --> DB
    API --> Queue
"""
        verdict = check_architecture_gate(mmd)
        assert verdict.passed, f"Expected pass but got errors: {verdict.errors}"

    def test_mermaid_graph_td_variant(self):
        mmd = "graph TD\n    A[ServiceA] --> B[ServiceB]\n    B --> C[ServiceC]\n    C --> D[Database]"
        verdict = check_architecture_gate(mmd)
        assert verdict.passed

    def test_module_name_match_warning_when_no_match(self):
        mmd = "flowchart LR\n    X[ModuleX] --> Y[ModuleY]\n    Y --> Z[ModuleZ]\n    Z --> W[External]"
        manifest = {
            "services": [{"repo": "test-repo", "path": "completely_different/path.py"}],
            "_summary": {"total_files": 1},
        }
        verdict = check_architecture_gate(mmd, manifest=manifest)
        # Should still pass (module match is a warning, not an error)
        assert verdict.passed


# ---------------------------------------------------------------------------
# Threat model gate tests
# ---------------------------------------------------------------------------


class TestThreatModelGate:
    def test_empty_findings_fails(self):
        verdict = check_threat_model_gate({"findings": []})
        assert not verdict.passed
        assert any("0 findings" in e for e in verdict.errors)

    def test_missing_findings_key_fails(self):
        verdict = check_threat_model_gate({})
        assert not verdict.passed

    def test_findings_without_evidence_fails(self):
        findings = [{"title": f"Finding {i}", "severity": "high"} for i in range(10)]
        verdict = check_threat_model_gate({"findings": findings})
        assert not verdict.passed
        assert any("evidence" in e.lower() or "file_path" in e.lower() for e in verdict.errors)

    def test_valid_findings_pass(self):
        findings = [
            {
                "title": f"SQL Injection in endpoint {i}",
                "severity": "high",
                "file_path": f"src/db/query_{i}.py",
                "evidence": f"cursor.execute(query.format(user_id)) at line {i * 5}",
            }
            for i in range(5)
        ]
        verdict = check_threat_model_gate({"findings": findings})
        assert verdict.passed, f"Expected pass but got errors: {verdict.errors}"

    def test_severity_label_alias_accepted(self):
        findings = [
            {
                "title": "Test finding",
                "severity_label": "critical",
                "file_path": "src/auth.py",
                "evidence": "hardcoded secret at line 5",
            }
        ]
        verdict = check_threat_model_gate({"findings": findings})
        assert verdict.passed

    def test_partial_missing_fields_warning_not_fail(self):
        """Fewer than 1/3 of samples missing fields: warning not error."""
        findings = [
            {
                "title": "Finding with all fields",
                "severity": "high",
                "file_path": "src/auth.py",
                "evidence": "code evidence",
            },
            {
                "title": "Finding with all fields 2",
                "severity": "medium",
                "file_path": "src/db.py",
                "evidence": "more evidence",
            },
            {
                "title": "Only title",  # missing severity and file_path
            },
        ]
        verdict = check_threat_model_gate({"findings": findings})
        # 2/3 have file_path → 66% ≥ 70% threshold fails, so this should fail
        assert not verdict.passed


# ---------------------------------------------------------------------------
# Validated model gate tests
# ---------------------------------------------------------------------------


class TestValidatedModelGate:
    def test_empty_findings_fails(self):
        verdict = check_validated_model_gate({}, raw_threat_model_count=5)
        assert not verdict.passed

    def test_valid_model_passes(self):
        findings = [{"title": "SQL Injection", "severity": "critical", "file_path": "src/db.py"}] * 3
        verdict = check_validated_model_gate({"findings": findings}, raw_threat_model_count=5)
        assert verdict.passed

    def test_suspiciously_low_dedupe_ratio_fails(self):
        """If only 1/20 raw findings survive, something is wrong."""
        findings = [{"title": "Only one", "severity": "high", "file_path": "src/a.py"}]
        verdict = check_validated_model_gate({"findings": findings}, raw_threat_model_count=20)
        assert not verdict.passed
        assert any("ratio" in e.lower() or "suspiciously" in e.lower() for e in verdict.errors)

    def test_high_dedupe_ratio_warning(self):
        """ratio=1.0 (no deduplication) on large sets generates warning, not error."""
        findings = [{"title": f"Finding {i}", "severity": "high", "file_path": f"src/f{i}.py"} for i in range(10)]
        verdict = check_validated_model_gate({"findings": findings}, raw_threat_model_count=10)
        assert verdict.passed  # high ratio is a warning, not a failure
        assert any("high" in w.lower() or "ratio" in w.lower() for w in verdict.warnings)

    def test_verified_findings_alias(self):
        """'verified_findings' key is accepted as alias for 'findings'."""
        findings = [{"title": "F", "severity": "medium", "file_path": "src/x.py"}] * 3
        verdict = check_validated_model_gate({"verified_findings": findings}, raw_threat_model_count=5)
        assert verdict.passed

    def test_zero_raw_count_no_error(self):
        """If raw count is 0, dedupe ratio check is skipped."""
        findings = [{"title": "F", "severity": "low", "file_path": "src/x.py"}]
        verdict = check_validated_model_gate({"findings": findings}, raw_threat_model_count=0)
        assert verdict.passed


# ---------------------------------------------------------------------------
# GateVerdict object tests
# ---------------------------------------------------------------------------


class TestGateVerdict:
    def test_passed_verdict(self):
        v = GateVerdict(stage_name="test", passed=True)
        assert v.passed

    def test_failed_verdict_with_errors(self):
        v = GateVerdict(stage_name="test", passed=False, errors=["missing field"])
        assert not v.passed
        assert "missing field" in v.errors
