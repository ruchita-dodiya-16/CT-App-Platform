"""Tests for the OSV-Scanner JSON parser."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.parsers.osv_parser import OsvParser

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def parser() -> OsvParser:
    return OsvParser()


def _load() -> dict:
    return json.loads((FIXTURES / "osv.json").read_text())


class TestOsvParser:
    def test_parses_two_vulnerabilities(self, parser: OsvParser):
        findings = parser.parse(_load(), repo="myorg/api")
        assert len(findings) == 2

    def test_source_and_format(self, parser: OsvParser):
        findings = parser.parse(_load())
        assert all(f.source == "osv" for f in findings)
        assert all(f.source_format == "osv" for f in findings)

    def test_ghsa_id_preserved(self, parser: OsvParser):
        findings = parser.parse(_load())
        ghsa_finding = next(f for f in findings if f.ghsa_id)
        assert ghsa_finding.ghsa_id == "GHSA-J8R2-6X86-Q33Q"

    def test_cve_from_aliases(self, parser: OsvParser):
        findings = parser.parse(_load())
        requests_finding = next(f for f in findings if f.package_name == "requests")
        assert requests_finding.cve_id == "CVE-2023-32681"

    def test_package_info_preserved(self, parser: OsvParser):
        findings = parser.parse(_load())
        crypto_finding = next(f for f in findings if f.package_name == "cryptography")
        assert crypto_finding.package_version == "38.0.0"
        assert crypto_finding.ecosystem == "PyPI"

    def test_file_path_from_source(self, parser: OsvParser):
        findings = parser.parse(_load())
        assert all(f.file_path == "requirements.txt" for f in findings)

    def test_sca_tags(self, parser: OsvParser):
        findings = parser.parse(_load())
        for f in findings:
            assert "sca" in f.tags
            assert "dependency" in f.tags

    def test_severity_extraction(self, parser: OsvParser):
        findings = parser.parse(_load())
        crypto = next(f for f in findings if f.package_name == "cryptography")
        assert crypto.normalized_severity == "HIGH"


class TestOsvStableId:
    def test_deterministic(self, parser: OsvParser):
        data = _load()
        a = [f.id for f in parser.parse(data, repo="r")]
        b = [f.id for f in parser.parse(data, repo="r")]
        assert a == b


class TestOsvInvalid:
    def test_rejects_non_osv(self, parser: OsvParser):
        with pytest.raises(ParseError):
            parser.parse({"not_results": []})

    def test_can_parse_false_for_bad_data(self, parser: OsvParser):
        assert parser.can_parse({"other": True}) is False
