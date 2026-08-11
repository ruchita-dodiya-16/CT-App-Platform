"""Tests for the internal threat-model JSON parser."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_analysis.Auto.ingest.errors import ParseError
from project_analysis.Auto.ingest.parsers.threat_model_parser import ThreatModelParser

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def parser() -> ThreatModelParser:
    return ThreatModelParser()


def _load() -> dict:
    return json.loads((FIXTURES / "threat_model.json").read_text())


class TestThreatModelParser:
    def test_parses_two_findings(self, parser: ThreatModelParser):
        findings = parser.parse(_load(), repo="myorg/api")
        assert len(findings) == 2

    def test_source_and_format(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        assert all(f.source == "threat_model" for f in findings)
        assert all(f.source_format == "threat_model" for f in findings)

    def test_title_preserved(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        titles = {f.title for f in findings}
        assert "Hardcoded database credentials in config module" in titles

    def test_location_extracted(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        f = next(f for f in findings if f.rule_id == "tm-001")
        assert f.file_path == "backend/config.py"
        assert f.start_line == 10
        assert f.end_line == 12

    def test_severity_normalization(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        crit = next(f for f in findings if f.rule_id == "tm-002")
        assert crit.normalized_severity == "CRITICAL"

    def test_tags_from_archetype(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        f = next(f for f in findings if f.rule_id == "tm-001")
        assert "hardcoded_secret" in f.tags
        assert "secrets_management" in f.tags

    def test_repo_from_location(self, parser: ThreatModelParser):
        findings = parser.parse(_load())
        f = next(f for f in findings if f.rule_id == "tm-001")
        assert f.repo == "myorg/backend-api"

    def test_wrapped_format(self, parser: ThreatModelParser):
        data = _load()
        wrapped = {"validated_deduplicated_threat_model": data}
        findings = parser.parse(wrapped)
        assert len(findings) == 2


class TestThreatModelStableId:
    def test_deterministic(self, parser: ThreatModelParser):
        data = _load()
        a = [f.id for f in parser.parse(data)]
        b = [f.id for f in parser.parse(data)]
        assert a == b


class TestThreatModelInvalid:
    def test_rejects_missing_findings(self, parser: ThreatModelParser):
        with pytest.raises(ParseError):
            parser.parse({"no_findings": True})
