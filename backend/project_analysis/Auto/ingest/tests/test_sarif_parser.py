"""Tests for the SARIF parser (Semgrep, CodeQL, Trivy, Grype)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.parsers.sarif_parser import SarifParser

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def parser() -> SarifParser:
    return SarifParser()


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


# ── Semgrep ──────────────────────────────────────────────────────────


class TestSemgrepSarif:
    def test_parses_two_findings(self, parser: SarifParser):
        data = _load("semgrep.sarif.json")
        findings = parser.parse(data, repo="myorg/api")
        assert len(findings) == 2

    def test_source_detection(self, parser: SarifParser):
        findings = parser.parse(_load("semgrep.sarif.json"))
        assert all(f.source == "semgrep" for f in findings)
        assert all(f.source_format == "sarif" for f in findings)

    def test_rule_id_preserved(self, parser: SarifParser):
        findings = parser.parse(_load("semgrep.sarif.json"))
        rule_ids = {f.rule_id for f in findings}
        assert "python.lang.security.audit.hardcoded-password" in rule_ids
        assert "python.flask.security.xss.direct-use-of-jinja2" in rule_ids

    def test_location_preserved(self, parser: SarifParser):
        findings = parser.parse(_load("semgrep.sarif.json"))
        f = next(f for f in findings if "hardcoded-password" in f.rule_id)
        assert f.file_path == "backend/config.py"
        assert f.start_line == 15
        assert f.end_line == 15
        assert f.start_column == 5
        assert f.end_column == 42

    def test_severity_mapping(self, parser: SarifParser):
        findings = parser.parse(_load("semgrep.sarif.json"))
        hardcoded = next(f for f in findings if "hardcoded-password" in f.rule_id)
        assert hardcoded.normalized_severity == "HIGH"

    def test_fingerprint_preserved(self, parser: SarifParser):
        findings = parser.parse(_load("semgrep.sarif.json"))
        f = next(f for f in findings if "hardcoded-password" in f.rule_id)
        assert f.fingerprint == "abc123def456"


# ── CodeQL ───────────────────────────────────────────────────────────


class TestCodeqlSarif:
    def test_parses_one_finding(self, parser: SarifParser):
        findings = parser.parse(_load("codeql.sarif.json"))
        assert len(findings) == 1

    def test_source_detected_as_codeql(self, parser: SarifParser):
        findings = parser.parse(_load("codeql.sarif.json"))
        assert findings[0].source == "codeql"

    def test_rule_and_location(self, parser: SarifParser):
        f = parser.parse(_load("codeql.sarif.json"))[0]
        assert f.rule_id == "py/sql-injection"
        assert f.file_path == "backend/api/users.py"
        assert f.start_line == 88

    def test_critical_severity(self, parser: SarifParser):
        f = parser.parse(_load("codeql.sarif.json"))[0]
        assert f.normalized_severity == "CRITICAL"


# ── Trivy ────────────────────────────────────────────────────────────


class TestTrivySarif:
    def test_parses_two_findings(self, parser: SarifParser):
        findings = parser.parse(_load("trivy.sarif.json"))
        assert len(findings) == 2

    def test_cve_tag_extraction(self, parser: SarifParser):
        findings = parser.parse(_load("trivy.sarif.json"))
        cve_finding = next(f for f in findings if f.rule_id == "CVE-2023-44487")
        assert cve_finding.cve_id == "CVE-2023-44487"
        assert "CVE-2023-44487" in cve_finding.tags


# ── Grype ────────────────────────────────────────────────────────────


class TestGrypeSarif:
    def test_parses_one_finding(self, parser: SarifParser):
        findings = parser.parse(_load("grype.sarif.json"))
        assert len(findings) == 1
        assert findings[0].source == "grype"
        assert findings[0].rule_id == "CVE-2023-50164"


# ── Stable ID ────────────────────────────────────────────────────────


class TestStableId:
    def test_ids_are_deterministic(self, parser: SarifParser):
        data = _load("semgrep.sarif.json")
        ids_first = [f.id for f in parser.parse(data, repo="r", commit_sha="abc")]
        ids_second = [f.id for f in parser.parse(data, repo="r", commit_sha="abc")]
        assert ids_first == ids_second

    def test_different_repo_produces_different_ids(self, parser: SarifParser):
        data = _load("semgrep.sarif.json")
        ids_a = [f.id for f in parser.parse(data, repo="a")]
        ids_b = [f.id for f in parser.parse(data, repo="b")]
        assert ids_a != ids_b


# ── Invalid input ────────────────────────────────────────────────────


class TestInvalidSarif:
    def test_rejects_invalid_sarif(self, parser: SarifParser):
        data = _load("invalid_sarif.json")
        with pytest.raises(ParseError) as exc_info:
            parser.parse(data)
        assert "Not a valid SARIF" in str(exc_info.value)

    def test_can_parse_returns_false(self, parser: SarifParser):
        assert parser.can_parse({"version": "1.0", "not_runs": []}) is False

    def test_empty_results_returns_empty_list(self, parser: SarifParser):
        data = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "X"}}, "results": []}]}
        assert parser.parse(data) == []
