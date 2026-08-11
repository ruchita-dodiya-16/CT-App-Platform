"""Tests for scanner_stage.py — async scanner orchestration."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from project_analysis.Auto.scanner_stage import (
    ScannerResult,
    ScannerStageResult,
    _scanner_available,
    run_all_scanners,
    save_unified_findings,
)

FIXTURES = Path(__file__).parent / "fixtures"


# ── Unit tests (no real scanners needed) ─────────────────────────────


class TestScannerAvailable:
    def test_python_is_available(self):
        assert _scanner_available("python") is True

    def test_nonexistent_binary(self):
        assert _scanner_available("__no_such_scanner_xyz__") is False


class TestSaveUnifiedFindings:
    def test_writes_json(self, tmp_path: Path):
        from project_analysis.Auto.ingest import parse_findings_from_dict

        data = json.loads((FIXTURES / "semgrep.sarif.json").read_text())
        findings = parse_findings_from_dict(data, repo="org/repo")

        out_path = tmp_path / "unified_findings.json"
        save_unified_findings(findings, out_path)

        assert out_path.is_file()
        loaded = json.loads(out_path.read_text())
        assert len(loaded) == 2
        assert loaded[0]["source"] == "semgrep"
        assert loaded[0]["id"]


class TestRunAllScannersNoScanners:
    """When no scanners are installed, run_all_scanners returns gracefully."""

    @pytest.mark.asyncio
    async def test_returns_empty_when_no_scanners(self, tmp_path: Path):
        repo = tmp_path / "repo"
        repo.mkdir()
        out_dir = tmp_path / "scanner_findings"

        with patch(
            "project_analysis.Auto.scanner_stage._scanner_available",
            return_value=False,
        ):
            result = await run_all_scanners(repo, out_dir)

        assert isinstance(result, ScannerStageResult)
        assert len(result.results) == 5
        assert all(r.error for r in result.results)
        assert result.unified_findings == []
        assert result.engine_findings == []


class TestRunAllScannersWithMockOutput:
    """Simulate a scanner producing output by writing a fixture file."""

    @pytest.mark.asyncio
    async def test_normalises_mock_sarif_output(self, tmp_path: Path):
        repo = tmp_path / "repo"
        repo.mkdir()
        out_dir = tmp_path / "scanner_findings"

        # Pre-write semgrep output so the normaliser finds it
        semgrep_dir = out_dir / "semgrep"
        semgrep_dir.mkdir(parents=True)
        shutil.copy(FIXTURES / "semgrep.sarif.json", semgrep_dir / "results.sarif")

        mock_result = ScannerResult(
            scanner="semgrep",
            output_path=semgrep_dir / "results.sarif",
        )

        # Mock all scanner runners: only semgrep "succeeds"
        async def mock_semgrep(*a, **kw):
            return mock_result

        async def mock_skip(*a, **kw):
            return ScannerResult(scanner="skipped", error="not installed")

        with (
            patch("project_analysis.Auto.scanner_stage.run_semgrep", mock_semgrep),
            patch("project_analysis.Auto.scanner_stage.run_codeql", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_trivy", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_grype", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_osv_scanner", mock_skip),
        ):
            result = await run_all_scanners(repo, out_dir, repo="org/repo")

        assert len(result.unified_findings) == 2
        assert len(result.engine_findings) == 2
        assert result.engine_findings[0]["_source"] == "semgrep"


class TestRunAllScannersIsolation:
    """One scanner failing does not prevent others from running."""

    @pytest.mark.asyncio
    async def test_one_failure_others_continue(self, tmp_path: Path):
        repo = tmp_path / "repo"
        repo.mkdir()
        out_dir = tmp_path / "scanner_findings"

        async def mock_fail(*a, **kw):
            raise RuntimeError("scanner exploded")

        async def mock_skip(*a, **kw):
            return ScannerResult(scanner="skipped", error="not installed")

        with (
            patch("project_analysis.Auto.scanner_stage.run_semgrep", mock_fail),
            patch("project_analysis.Auto.scanner_stage.run_codeql", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_trivy", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_grype", mock_skip),
            patch("project_analysis.Auto.scanner_stage.run_osv_scanner", mock_skip),
        ):
            result = await run_all_scanners(repo, out_dir)

        assert len(result.results) == 5
        failed = [r for r in result.results if "exploded" in r.error]
        assert len(failed) == 1
        skipped = [r for r in result.results if r.error == "not installed"]
        assert len(skipped) == 4


class TestScannerResultDataclass:
    def test_defaults(self):
        r = ScannerResult(scanner="test")
        assert r.output_path is None
        assert r.findings_count == 0
        assert r.error == ""
        assert r.elapsed_seconds == 0.0
