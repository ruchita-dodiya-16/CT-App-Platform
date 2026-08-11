"""Production-readiness tests for T1 Unified Finding Ingest + SARIF/OSV normalizer.

Covers edge cases and contract assertions NOT covered by the per-parser unit tests:
model immutability, severity mapping exhaustiveness, error formatting, parser
resilience to degenerate payloads, format auto-detection, and the engine adapter.
"""

from __future__ import annotations

import dataclasses

import pytest

from project_analysis.Auto.ingest.errors import IngestError, ParseError
from project_analysis.Auto.ingest.models import (
    SEVERITY_ORDER,
    UnifiedFinding,
    normalize_severity,
)
from project_analysis.Auto.ingest.normalizer import (
    _detect_format,
    to_engine_finding,
)
from project_analysis.Auto.ingest.parsers.osv_parser import OsvParser
from project_analysis.Auto.ingest.parsers.sarif_parser import SarifParser
from project_analysis.Auto.ingest.parsers.threat_model_parser import ThreatModelParser

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _minimal_finding(**overrides) -> UnifiedFinding:
    """Build a UnifiedFinding with sensible defaults for required fields."""
    defaults = dict(
        id="abc123",
        source="test",
        source_format="sarif",
        title="Test Finding",
        description="desc",
        severity="high",
        normalized_severity="HIGH",
    )
    defaults.update(overrides)
    return UnifiedFinding(**defaults)


def _minimal_sarif(*, results=None, rules=None, tool_name="semgrep") -> dict:
    run: dict = {
        "tool": {"driver": {"name": tool_name}},
        "results": results if results is not None else [],
    }
    if rules is not None:
        run["tool"]["driver"]["rules"] = rules
    return {"version": "2.1.0", "$schema": "...", "runs": [run]}


def _minimal_osv(*, results=None) -> dict:
    return {"results": results if results is not None else []}


def _minimal_threat_model(*, findings=None) -> dict:
    return {"findings": findings if findings is not None else []}


# ===================================================================
# 1. UnifiedFinding model tests
# ===================================================================


class TestUnifiedFindingModel:
    def test_frozen_immutability(self):
        f = _minimal_finding()
        with pytest.raises(dataclasses.FrozenInstanceError):
            f.title = "mutated"  # type: ignore[misc]

    def test_default_rule_id(self):
        f = _minimal_finding()
        assert f.rule_id == ""

    def test_default_cve_id(self):
        f = _minimal_finding()
        assert f.cve_id == ""

    def test_default_file_path(self):
        f = _minimal_finding()
        assert f.file_path == ""

    def test_default_start_line_is_none(self):
        f = _minimal_finding()
        assert f.start_line is None

    def test_default_tags_is_empty_tuple(self):
        f = _minimal_finding()
        assert f.tags == ()
        assert isinstance(f.tags, tuple)

    def test_default_raw_is_empty_dict(self):
        f = _minimal_finding()
        assert f.raw == {}
        assert isinstance(f.raw, dict)

    def test_tags_stored_as_tuple(self):
        f = _minimal_finding(tags=("a", "b"))
        assert isinstance(f.tags, tuple)


# ===================================================================
# 2. normalize_severity() edge cases
# ===================================================================


class TestNormalizeSeverity:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("critical", "CRITICAL"),
            ("high", "HIGH"),
            ("medium", "MEDIUM"),
            ("moderate", "MEDIUM"),
            ("low", "LOW"),
            ("info", "INFO"),
            ("informational", "INFO"),
            ("note", "INFO"),
            ("warning", "MEDIUM"),
            ("error", "HIGH"),
            ("none", "INFO"),
        ],
    )
    def test_all_mapped_values(self, raw: str, expected: str):
        assert normalize_severity(raw) == expected

    def test_unknown_string_returns_info(self):
        assert normalize_severity("banana") == "INFO"

    def test_empty_string_returns_info(self):
        assert normalize_severity("") == "INFO"

    @pytest.mark.parametrize("variant", ["HIGH", "High", "hIgH", "hiGH"])
    def test_mixed_case(self, variant: str):
        assert normalize_severity(variant) == "HIGH"

    def test_whitespace_padded(self):
        assert normalize_severity("  high  ") == "HIGH"

    def test_severity_order_tuple_length(self):
        assert len(SEVERITY_ORDER) == 5
        assert SEVERITY_ORDER[0] == "CRITICAL"


# ===================================================================
# 3. IngestError / ParseError formatting
# ===================================================================


class TestIngestErrors:
    def test_ingest_error_str_with_path(self):
        err = IngestError(source="sarif", message="bad json", path="output/a.sarif")  # nosec B108
        assert str(err) == "[sarif] output/a.sarif bad json"

    def test_ingest_error_str_without_path(self):
        err = IngestError(source="osv", message="missing key")
        assert str(err) == "[osv] missing key"

    def test_parse_error_with_line_column(self):
        err = ParseError(source="file", message="Invalid JSON", line=10, column=5)
        assert err.line == 10
        assert err.column == 5
        assert isinstance(err, IngestError)

    def test_parse_error_is_exception(self):
        err = ParseError(source="x", message="boom")
        assert isinstance(err, Exception)


# ===================================================================
# 4. SARIF parser edge cases
# ===================================================================


class TestSarifParserEdgeCases:
    def test_empty_results_array(self):
        data = _minimal_sarif(results=[])
        findings = SarifParser().parse(data)
        assert findings == []

    def test_missing_rules_section(self):
        result = {
            "ruleId": "no-eval",
            "message": {"text": "Avoid dangerous function calls"},
            "level": "error",
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": "app.js"},
                        "region": {"startLine": 42},
                    }
                }
            ],
        }
        data = _minimal_sarif(results=[result])
        findings = SarifParser().parse(data)
        assert len(findings) == 1
        assert findings[0].rule_id == "no-eval"

    def test_result_without_physical_location(self):
        result = {
            "ruleId": "global-check",
            "message": {"text": "Global policy violated"},
            "level": "warning",
            "locations": [{}],
        }
        data = _minimal_sarif(results=[result])
        findings = SarifParser().parse(data)
        assert len(findings) == 1
        assert findings[0].file_path == ""
        assert findings[0].start_line is None

    def test_result_with_no_locations_key(self):
        result = {
            "ruleId": "meta-check",
            "message": {"text": "Meta analysis result"},
        }
        data = _minimal_sarif(results=[result])
        findings = SarifParser().parse(data)
        assert len(findings) == 1
        assert findings[0].file_path == ""


# ===================================================================
# 5. OSV parser edge cases
# ===================================================================


class TestOsvParserEdgeCases:
    def test_missing_package_info(self):
        data = _minimal_osv(
            results=[
                {
                    "packages": [
                        {
                            "vulnerabilities": [
                                {
                                    "id": "GHSA-xxxx-yyyy-zzzz",
                                    "summary": "vuln without pkg",
                                }
                            ]
                        }
                    ]
                }
            ]
        )
        findings = OsvParser().parse(data)
        assert len(findings) == 1
        assert findings[0].package_name == ""
        assert findings[0].package_version == ""

    def test_empty_results_array(self):
        data = _minimal_osv(results=[])
        findings = OsvParser().parse(data)
        assert findings == []

    def test_can_parse_false_for_non_osv(self):
        assert OsvParser().can_parse({"version": "2.1.0", "runs": []}) is False

    def test_can_parse_false_for_empty_dict(self):
        assert OsvParser().can_parse({}) is False


# ===================================================================
# 6. Threat model parser edge cases
# ===================================================================


class TestThreatModelParserEdgeCases:
    def test_empty_findings_returns_empty(self):
        data = _minimal_threat_model(findings=[])
        findings = ThreatModelParser().parse(data)
        assert findings == []

    def test_malformed_location_field(self):
        data = _minimal_threat_model(
            findings=[
                {
                    "id": "TM-1",
                    "title": "Broken loc",
                    "severity": "high",
                    "threat_description": "desc",
                    "locations": ["not-a-dict"],
                }
            ]
        )
        findings = ThreatModelParser().parse(data)
        assert len(findings) == 1
        assert findings[0].file_path == ""

    def test_location_with_string_lines(self):
        data = _minimal_threat_model(
            findings=[
                {
                    "id": "TM-2",
                    "title": "Range loc",
                    "severity": "low",
                    "locations": [{"file": "x.py", "lines": "10-20"}],
                }
            ]
        )
        findings = ThreatModelParser().parse(data)
        assert findings[0].start_line == 10
        assert findings[0].end_line == 20


# ===================================================================
# 7. to_engine_finding adapter
# ===================================================================


class TestToEngineFinding:
    def _sarif_finding(self, **kw) -> UnifiedFinding:
        defaults = dict(
            id="deadbeef",
            source="semgrep",
            source_format="sarif",
            title="SQL Injection",
            description="User input in query",
            severity="high",
            normalized_severity="HIGH",
            rule_id="sql-injection",
            cve_id="CVE-2024-0001",
            file_path="api/db.py",
            start_line=55,
        )
        defaults.update(kw)
        return _minimal_finding(**defaults)

    def test_cve_preserved(self):
        eng = to_engine_finding(self._sarif_finding())
        assert eng["_cve_id"] == "CVE-2024-0001"

    def test_ghsa_preserved(self):
        f = _minimal_finding(
            source="osv",
            source_format="osv",
            ghsa_id="GHSA-xxxx-yyyy-zzzz",
        )
        eng = to_engine_finding(f)
        assert eng["_ghsa_id"] == "GHSA-xxxx-yyyy-zzzz"

    def test_osv_id_preserved(self):
        f = _minimal_finding(
            source="osv",
            source_format="osv",
            osv_id="PYSEC-2024-42",
        )
        eng = to_engine_finding(f)
        assert eng["_osv_id"] == "PYSEC-2024-42"

    def test_dependency_finding_has_package_info(self):
        f = _minimal_finding(
            source="osv",
            source_format="osv",
            package_name="requests",
            package_version="2.28.0",
        )
        eng = to_engine_finding(f)
        assert eng["_package_name"] == "requests"
        assert eng["_package_version"] == "2.28.0"

    def test_engine_dict_required_keys(self):
        eng = to_engine_finding(self._sarif_finding())
        required = {
            "id",
            "title",
            "severity",
            "threat_description",
            "description",
            "locations",
            "_source",
            "_source_format",
        }
        assert required.issubset(eng.keys())

    def test_source_and_source_format_present(self):
        eng = to_engine_finding(self._sarif_finding())
        assert eng["_source"] == "semgrep"
        assert eng["_source_format"] == "sarif"

    def test_threat_model_passthrough_preserves_raw(self):
        raw = {
            "id": "TM-1",
            "title": "XSS",
            "severity": "HIGH",
            "threat_description": "Reflected XSS",
        }
        f = _minimal_finding(
            source="threat_model",
            source_format="threat_model",
            rule_id="TM-1",
            raw=raw,
        )
        eng = to_engine_finding(f)
        assert eng["id"] == "TM-1"
        assert eng["title"] == "XSS"


# ===================================================================
# 8. _detect_format
# ===================================================================


class TestDetectFormat:
    def test_sarif_detected(self):
        data = {"version": "2.1.0", "runs": []}
        assert _detect_format(data) == "sarif"

    def test_osv_detected(self):
        data = {"results": [{"packages": [{"vulnerabilities": []}]}]}
        assert _detect_format(data) == "osv"

    def test_threat_model_detected(self):
        data = {"findings": [{"id": "1", "title": "x"}]}
        assert _detect_format(data) == "threat_model"

    def test_unknown_format_returns_none(self):
        assert _detect_format({"random_key": 123}) is None

    def test_sarif_takes_precedence_over_osv(self):
        data = {"version": "2.1.0", "runs": [], "results": []}
        assert _detect_format(data) == "sarif"
