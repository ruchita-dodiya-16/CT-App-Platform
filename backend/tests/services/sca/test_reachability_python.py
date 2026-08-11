"""Spec §9.4 — Python static reachability via ast + regex fallback."""

from __future__ import annotations

from services.sca.models import PackageFinding
from services.sca.reachability.analyzer import (
    DefaultReachabilityAnalyzer,
    finding_key,
)


def _finding(name: str = "requests") -> PackageFinding:
    return PackageFinding(
        ecosystem="pypi",
        name=name,
        requested_specifier="==2.31.0",
        severity="high",
        reason_codes=["known_vulnerability"],
        confidence="high",
        reason="x",
        source_file="requirements.txt",
    )


def _analyze(files: dict[str, str], finding: PackageFinding):
    analyzer = DefaultReachabilityAnalyzer()
    result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
    return result.hints[finding_key(finding)], result


def test_ast_detects_import_alias_call():
    finding = _finding("requests")
    files = {
        "app.py": "import requests as r\nr.get('http://x')\n",
    }
    hint, _ = _analyze(files, finding)
    assert hint.label == "likely_used"
    kinds = {item.kind for item in hint.evidence}
    assert "import" in kinds and "call" in kinds


def test_ast_detects_from_import_and_attribute():
    finding = _finding("requests")
    files = {"app.py": "from requests import Session\nx = Session\nx.headers\n"}
    hint, _ = _analyze(files, finding)
    assert hint.label == "likely_used"


def test_import_only_produces_possibly_used():
    finding = _finding("requests")
    files = {"app.py": "import requests\n"}
    hint, _ = _analyze(files, finding)
    assert hint.label == "possibly_used"


def test_no_evidence_returns_no_static_evidence():
    finding = _finding("requests")
    files = {"app.py": "import os\nos.getcwd()\n"}
    hint, _ = _analyze(files, finding)
    assert hint.label == "no_static_evidence"


def test_regex_fallback_on_syntax_error():
    finding = _finding("requests")
    files = {"broken.py": "import requests\nthis is not valid python ::\n"}
    hint, result = _analyze(files, finding)
    assert hint.label in {"possibly_used", "likely_used"}, "regex fallback must still record the import-only evidence"
    assert any(warning.startswith("reachability_parse_failed:") for warning in result.parser_warnings)


def test_pypi_name_normalization_dash_underscore():
    """Package named ``my-package`` must match ``import my_package``."""
    finding = _finding("my-package")
    files = {"app.py": "import my_package\nmy_package.run()\n"}
    hint, _ = _analyze(files, finding)
    assert hint.label == "likely_used", "PyPI dash<->underscore variants must match"


def test_no_source_files_yields_analysis_unavailable():
    finding = _finding("requests")
    analyzer = DefaultReachabilityAnalyzer()
    result = analyzer.analyze(findings=[finding], source_files={}, verify_only=True)
    hint = result.hints[finding_key(finding)]
    assert hint.label == "analysis_unavailable"
    assert hint.confidence == "low"
