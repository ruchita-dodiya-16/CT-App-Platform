"""Tests for the top-level normalizer API and to_engine_finding()."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_analysis.Auto.ingest.errors import IngestError, ParseError
from project_analysis.Auto.ingest.normalizer import (
    parse_findings,
    parse_findings_from_dict,
    to_engine_finding,
)

FIXTURES = Path(__file__).parent / "fixtures"


# ── Auto-detection ───────────────────────────────────────────────────


class TestAutoDetection:
    def test_detects_sarif(self):
        data = json.loads((FIXTURES / "semgrep.sarif.json").read_text())
        findings = parse_findings_from_dict(data)
        assert all(f.source_format == "sarif" for f in findings)

    def test_detects_osv(self):
        data = json.loads((FIXTURES / "osv.json").read_text())
        findings = parse_findings_from_dict(data)
        assert all(f.source_format == "osv" for f in findings)

    def test_detects_threat_model(self):
        data = json.loads((FIXTURES / "threat_model.json").read_text())
        findings = parse_findings_from_dict(data)
        assert all(f.source_format == "threat_model" for f in findings)

    def test_unknown_format_raises(self):
        with pytest.raises(IngestError, match="Cannot detect"):
            parse_findings_from_dict({"random": "data"})

    def test_bad_source_hint_raises(self):
        with pytest.raises(IngestError, match="Unknown source_hint"):
            parse_findings_from_dict({"x": 1}, source_hint="nope")


# ── File-based parsing ───────────────────────────────────────────────


class TestParseFindings:
    def test_sarif_file(self):
        findings = parse_findings(FIXTURES / "semgrep.sarif.json")
        assert len(findings) == 2

    def test_osv_file(self):
        findings = parse_findings(FIXTURES / "osv.json")
        assert len(findings) == 2

    def test_threat_model_file(self):
        findings = parse_findings(FIXTURES / "threat_model.json")
        assert len(findings) == 2

    def test_nonexistent_file(self):
        with pytest.raises(IngestError, match="File not found"):
            parse_findings(FIXTURES / "no_such_file.json")

    def test_invalid_json_file(self, tmp_path: Path):
        bad_file = tmp_path / "bad.json"
        bad_file.write_text("{broken")
        with pytest.raises(ParseError, match="Invalid JSON"):
            parse_findings(bad_file)

    def test_non_object_json(self, tmp_path: Path):
        arr = tmp_path / "arr.json"
        arr.write_text("[1,2,3]")
        with pytest.raises(ParseError, match="Expected a JSON object"):
            parse_findings(arr)


# ── to_engine_finding() ─────────────────────────────────────────────


class TestToEngineFinding:
    def test_sarif_roundtrip(self):
        data = json.loads((FIXTURES / "semgrep.sarif.json").read_text())
        findings = parse_findings_from_dict(data, repo="org/repo")
        for f in findings:
            eng = to_engine_finding(f)
            assert "id" in eng
            assert "title" in eng
            assert "severity" in eng
            assert eng["_source"] == "semgrep"
            assert eng["_source_format"] == "sarif"

    def test_threat_model_passthrough(self):
        data = json.loads((FIXTURES / "threat_model.json").read_text())
        findings = parse_findings_from_dict(data)
        for f in findings:
            eng = to_engine_finding(f)
            assert eng.get("title") or eng.get("id")
            assert "locations" in eng or "fix" in eng

    def test_osv_produces_location(self):
        data = json.loads((FIXTURES / "osv.json").read_text())
        findings = parse_findings_from_dict(data, repo="org/repo")
        for f in findings:
            eng = to_engine_finding(f)
            assert eng["_package_name"]
            assert eng["_source_format"] == "osv"

    def test_engine_dict_has_description(self):
        data = json.loads((FIXTURES / "codeql.sarif.json").read_text())
        findings = parse_findings_from_dict(data)
        eng = to_engine_finding(findings[0])
        assert eng["threat_description"]


# ── Stable ID across all formats ────────────────────────────────────


class TestCrossFormatStableIds:
    @pytest.mark.parametrize(
        "fixture",
        [
            "semgrep.sarif.json",
            "codeql.sarif.json",
            "trivy.sarif.json",
            "grype.sarif.json",
            "osv.json",
            "threat_model.json",
        ],
    )
    def test_ids_stable_across_runs(self, fixture: str):
        data = json.loads((FIXTURES / fixture).read_text())
        a = [f.id for f in parse_findings_from_dict(data, repo="r", commit_sha="c")]
        b = [f.id for f in parse_findings_from_dict(data, repo="r", commit_sha="c")]
        assert a == b
        assert all(len(sid) == 64 for sid in a)
