"""
Tests: pipeline completes in degraded mode when stages fail.

Verifies:
  - Quality gate failures populate degraded_stages on PipelineContext
  - Pipeline still completes even when individual stages time out or fail
  - PipelineContext.is_degraded returns True when any stage is degraded
  - mark_degraded accumulates stage names correctly
"""

from __future__ import annotations

import pytest

from project_analysis.pipeline_context import (
    ArchitectureSkeleton,
    ManifestData,
    PipelineContext,
    RuntimeSummary,
    ThreatModel,
    ValidatedThreatModel,
)
from project_analysis.quality_gates import (
    check_architecture_gate,
    check_threat_model_gate,
    check_validated_model_gate,
)


class TestPipelineContextDegradedMode:
    def test_not_degraded_initially(self):
        ctx = PipelineContext(scope=None)
        assert not ctx.is_degraded
        assert ctx.degraded_stages == []

    def test_mark_degraded_adds_stage(self):
        ctx = PipelineContext(scope=None)
        ctx.mark_degraded("architecture")
        assert ctx.is_degraded
        assert "architecture" in ctx.degraded_stages

    def test_mark_degraded_idempotent(self):
        ctx = PipelineContext(scope=None)
        ctx.mark_degraded("architecture")
        ctx.mark_degraded("architecture")  # second call should not duplicate
        assert ctx.degraded_stages.count("architecture") == 1

    def test_multiple_stages_degraded(self):
        ctx = PipelineContext(scope=None)
        ctx.mark_degraded("architecture")
        ctx.mark_degraded("threat_modeler")
        assert "architecture" in ctx.degraded_stages
        assert "threat_modeler" in ctx.degraded_stages
        assert len(ctx.degraded_stages) == 2


class TestQualityGateAndDegradedIntegration:
    """Integration: quality gate failures map to degraded_stages."""

    def test_empty_architecture_triggers_degraded(self):
        ctx = PipelineContext(scope=None)
        verdict = check_architecture_gate("")
        if not verdict.passed:
            ctx.mark_degraded("architecture")
        assert ctx.is_degraded

    def test_valid_architecture_no_degradation(self):
        ctx = PipelineContext(scope=None)
        mmd = "flowchart LR\n    A[Service] --> B[DB]\n    B --> C[Cache]\n    C --> D[Queue]"
        verdict = check_architecture_gate(mmd)
        if not verdict.passed:
            ctx.mark_degraded("architecture")
        assert not ctx.is_degraded

    def test_empty_threat_model_triggers_degraded(self):
        ctx = PipelineContext(scope=None)
        verdict = check_threat_model_gate({})
        if not verdict.passed:
            ctx.mark_degraded("threat_modeler")
        assert ctx.is_degraded

    def test_pipeline_can_complete_with_degraded_stages(self):
        """Degraded pipeline context is still usable with partial data."""
        ctx = PipelineContext(scope=None, correlation_id="test-123")

        # Stage 2 succeeds
        ctx.architecture = ArchitectureSkeleton(
            mermaid="flowchart LR\n    A[Service] --> B[DB]\n    B --> C[Cache]\n    C --> D[Queue]",
            node_count=4,
        )

        # Stage 3 fails quality gate
        ctx.threat_findings = ThreatModel(findings=[])  # empty findings = degraded
        verdict = check_threat_model_gate({"findings": []})
        if not verdict.passed:
            ctx.mark_degraded("threat_modeler")

        # Stage 4 still runs on empty threat model
        ctx.validated_findings = ValidatedThreatModel(findings=[])
        ctx.mark_degraded("verification")

        # Pipeline context is fully populated even in degraded state
        assert ctx.is_degraded
        assert len(ctx.degraded_stages) == 2
        assert ctx.architecture is not None
        assert ctx.threat_findings is not None
        assert ctx.validated_findings is not None
        assert ctx.correlation_id == "test-123"


class TestPipelineContextDataFields:
    def test_manifest_data_vfs_mode(self):
        manifest = ManifestData(
            data={"_summary": {"total_files": 42, "vfs_mode": True}},
            total_files=42,
            vfs_mode=True,
        )
        assert manifest.vfs_mode is True
        assert manifest.total_files == 42

    def test_runtime_summary_text(self):
        rs = RuntimeSummary(
            summary_text="Config found in docker-compose.yml",
            locations=["docker-compose.yml", ".env"],
        )
        assert "docker-compose.yml" in rs.summary_text
        assert len(rs.locations) == 2

    def test_threat_model_with_findings(self):
        findings = [{"title": "SQL Injection", "severity": "critical", "file_path": "src/db.py"}]
        tm = ThreatModel(findings=findings)
        assert len(tm.findings) == 1

    def test_validated_model_with_findings(self):
        findings = [{"title": "Verified: SQL Injection", "severity": "critical"}]
        vm = ValidatedThreatModel(findings=findings)
        assert len(vm.findings) == 1
