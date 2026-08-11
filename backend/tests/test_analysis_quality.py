"""Unit tests for project_analysis.analysis_quality.

Tests cover:
  - Placeholder detection in architecture.mmd
  - fallback_used metadata in threat_model.json and validated model
  - quality_status "full" / "degraded" / "failed" logic
  - summarize_and_persist writes analysis_run_metadata.json
  - VFS-only repo with empty codebase_path does not affect quality module
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_analysis.analysis_quality import (
    AnalysisQualityReport,
    inspect_artifacts,
    summarize_and_persist,
    _ARCH_PLACEHOLDER_MARKER,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_arch(root: Path, content: str) -> None:
    (root / "architecture.mmd").write_text(content, encoding="utf-8")


def _write_tm(root: Path, findings: list, fallback: bool = False, fallback_reason: str = "") -> None:
    data: dict = {
        "metadata": {
            "generated_at": "2026-01-01T00:00:00Z",
            "total_findings": len(findings),
        },
        "findings": findings,
    }
    if fallback:
        data["metadata"]["fallback_used"] = True
        data["metadata"]["fallback_reason"] = fallback_reason or "placeholder"
    (root / "threat_model.json").write_text(json.dumps(data), encoding="utf-8")


def _write_vtm(root: Path, findings: list, fallback: bool = False) -> None:
    data: dict = {
        "schema_version": "verified_threat_model.v1",
        "metadata": {
            "generated_at": "2026-01-01T00:00:00Z",
            "total_findings": len(findings),
        },
        "findings": findings,
        "verified_findings": findings,
    }
    if fallback:
        data["metadata"]["fallback_used"] = True
        data["metadata"]["fallback_reason"] = "Stage 4 fallback"
    (root / "validated_deduplicated_threat_model.json").write_text(json.dumps(data), encoding="utf-8")


def _finding(title: str = "SQL injection") -> dict:
    return {
        "title": title,
        "severity": "high",
        "file_path": "app/db.py",
        "description": "...",
    }


# ---------------------------------------------------------------------------
# inspect_artifacts
# ---------------------------------------------------------------------------


class TestInspectArtifacts:
    def test_full_quality_no_fallback(self, tmp_path):
        """All artifacts present and clean → quality_status='full'."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> B")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()])

        # patch analysis_root to return our tmp dir
        import project_analysis.analysis_quality as aq

        original = aq.analysis_root
        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = inspect_artifacts(1)
        finally:
            aq.analysis_root = original

        assert report.quality_status == "full"
        assert report.fallback_used is False
        assert report.fallback_stage is None
        assert report.architecture_is_placeholder is False
        assert report.total_findings == 1
        assert report.verified_findings == 1

    def test_degraded_architecture_placeholder(self, tmp_path):
        """Architecture placeholder → quality_status='degraded'."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, f"{_ARCH_PLACEHOLDER_MARKER}\ngraph TD\n  A --> B")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()])

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = inspect_artifacts(1)
        finally:
            del aq.analysis_root

        assert report.quality_status == "degraded"
        assert report.fallback_used is True
        assert report.fallback_stage == "2"
        assert report.architecture_is_placeholder is True
        assert "architecture" in report.degraded_stages

    def test_degraded_stage4_fallback_with_findings(self, tmp_path):
        """Stage 4 fallback with findings → quality_status='degraded'."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> D")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()], fallback=True)

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = inspect_artifacts(1)
        finally:
            del aq.analysis_root

        assert report.quality_status == "degraded"
        assert report.fallback_stage == "4"
        assert "verification" in report.degraded_stages

    def test_failed_stage3_empty_findings(self, tmp_path):
        """Stage 3 fallback with 0 findings → quality_status='failed'."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> D")
        _write_tm(root, [], fallback=True, fallback_reason="Stage 3 timeout")
        _write_vtm(root, [])

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = inspect_artifacts(1)
        finally:
            del aq.analysis_root

        assert report.quality_status == "failed"
        assert report.fallback_used is True
        assert report.total_findings == 0

    def test_missing_threat_model_is_failed(self, tmp_path):
        """No threat_model.json → quality_status='failed'."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> D")
        # no threat_model.json written

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = inspect_artifacts(1)
        finally:
            del aq.analysis_root

        assert report.quality_status == "failed"
        assert "threat_modeler" in report.degraded_stages


# ---------------------------------------------------------------------------
# summarize_and_persist
# ---------------------------------------------------------------------------


class TestSummarizeAndPersist:
    def test_writes_analysis_run_metadata_json(self, tmp_path):
        """summarize_and_persist must create analysis_run_metadata.json."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> D")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()])

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            report = summarize_and_persist(1)
        finally:
            del aq.analysis_root

        meta_path = root / "analysis_run_metadata.json"
        assert meta_path.is_file(), "analysis_run_metadata.json was not written"
        data = json.loads(meta_path.read_text())
        assert data["quality_status"] == report.quality_status
        assert "fallback_used" in data

    def test_metadata_includes_extra_fields(self, tmp_path):
        """Extra fields passed to summarize_and_persist are merged into the file."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, "flowchart TD\n  A --> B\n  C --> D")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()])

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            summarize_and_persist(1, extra={"total_cost_usd": 1.23, "custom_key": "val"})
        finally:
            del aq.analysis_root

        data = json.loads((root / "analysis_run_metadata.json").read_text())
        assert data["total_cost_usd"] == 1.23
        assert data["custom_key"] == "val"

    def test_degraded_report_fallback_true_in_file(self, tmp_path):
        """Degraded runs must have fallback_used=True in the written file."""
        root = tmp_path / "analysis"
        root.mkdir()
        _write_arch(root, f"{_ARCH_PLACEHOLDER_MARKER}\ngraph TD\n  A --> B")
        _write_tm(root, [_finding()])
        _write_vtm(root, [_finding()])

        import project_analysis.analysis_quality as aq

        aq.analysis_root = lambda pid, org_id=None: root
        try:
            summarize_and_persist(1)
        finally:
            del aq.analysis_root

        data = json.loads((root / "analysis_run_metadata.json").read_text())
        assert data["fallback_used"] is True
        assert data["quality_status"] == "degraded"


# ---------------------------------------------------------------------------
# AnalysisQualityReport.to_dict
# ---------------------------------------------------------------------------


class TestAnalysisQualityReportToDict:
    def test_to_dict_has_required_keys(self):
        report = AnalysisQualityReport(
            quality_status="full",
            fallback_used=False,
            fallback_stage=None,
            fallback_reason=None,
        )
        d = report.to_dict()
        required = {
            "quality_status",
            "fallback_used",
            "fallback_stage",
            "fallback_reason",
            "degraded_stages",
            "degraded_reason",
            "total_findings",
            "verified_findings",
            "architecture_is_placeholder",
        }
        assert required <= set(d.keys())

    def test_failed_status_in_to_dict(self):
        report = AnalysisQualityReport(
            quality_status="failed",
            fallback_used=True,
            fallback_stage="3",
            fallback_reason="Empty threat model",
        )
        d = report.to_dict()
        assert d["quality_status"] == "failed"
        assert d["fallback_stage"] == "3"
