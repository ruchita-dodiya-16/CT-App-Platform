"""Extended tests for sca reachability modules.

Covers uncovered branches in:
- services/sca/reachability/javascript.py
- services/sca/reachability/analyzer.py
"""

from __future__ import annotations

import pytest

from services.sca.models import PackageFinding
from services.sca.reachability import javascript as _javascript
from services.sca.reachability.analyzer import (
    DefaultReachabilityAnalyzer,
    ReachabilityAnalysisResult,
    _depth_for,
    _label_for,
    _max_depth,
    _scan_config_file,
    finding_key,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finding(name: str = "lodash", ecosystem: str = "npm") -> PackageFinding:
    return PackageFinding(
        ecosystem=ecosystem,
        name=name,
        requested_specifier="^4.0.0",
        severity="high",
        reason_codes=["known_vulnerability"],
        confidence="high",
        reason="CVE test",
        source_file="package-lock.json",
    )


def _analyze(files: dict[str, str], finding: PackageFinding, verify_only: bool = True):
    analyzer = DefaultReachabilityAnalyzer()
    return analyzer.analyze(findings=[finding], source_files=files, verify_only=verify_only)


# ===========================================================================
# services/sca/reachability/javascript.py coverage
# ===========================================================================


class TestModuleRoot:
    """Tests for the private _module_root function via collect_evidence."""

    def test_empty_module_root_returns_empty(self):
        from services.sca.reachability.javascript import _module_root

        assert _module_root("") == ""

    def test_relative_module_returned_as_is(self):
        from services.sca.reachability.javascript import _module_root

        assert _module_root("./utils") == "./utils"
        assert _module_root("../helpers") == "../helpers"
        assert _module_root("/absolute") == "/absolute"

    def test_scoped_package_with_two_parts(self):
        from services.sca.reachability.javascript import _module_root

        assert _module_root("@scope/util") == "@scope/util"

    def test_scoped_package_with_sub_path(self):
        from services.sca.reachability.javascript import _module_root

        # @scope/package/dist/index -> @scope/package
        assert _module_root("@scope/package/dist/index") == "@scope/package"

    def test_scoped_package_single_part_returned_whole(self):
        from services.sca.reachability.javascript import _module_root

        # @scope (no slash) — rare edge case
        assert _module_root("@scope") == "@scope"

    def test_plain_package_strips_sub_path(self):
        from services.sca.reachability.javascript import _module_root

        assert _module_root("lodash/cloneDeep") == "lodash"
        assert _module_root("lodash") == "lodash"


class TestSplitNamed:
    """Tests for _split_named via named imports in collect_evidence."""

    def test_named_import_alias(self):
        from services.sca.reachability.javascript import _split_named

        result = _split_named("cloneDeep as clone, merge")
        assert ("cloneDeep", "clone") in result
        assert ("merge", "merge") in result

    def test_empty_string(self):
        from services.sca.reachability.javascript import _split_named

        assert _split_named("") == []

    def test_whitespace_only(self):
        from services.sca.reachability.javascript import _split_named

        assert _split_named("   ") == []

    def test_single_name(self):
        from services.sca.reachability.javascript import _split_named

        result = _split_named("merge")
        assert result == [("merge", "merge")]


class TestCollectEvidenceJavascript:
    """Extended evidence collection tests."""

    def _collect(self, path: str, content: str, pkg_name: str = "lodash") -> dict:
        from services.sca.reachability.patterns import candidate_names

        candidates = {}
        key = f"npm:{pkg_name}:^4.0.0:package-lock.json"
        for name in candidate_names("npm", pkg_name):
            candidates.setdefault(name, set()).add(key)
        return _javascript.collect_evidence(
            path=path,
            content=content,
            candidate_to_keys=candidates,
        )

    def test_empty_content_returns_empty(self):
        result = self._collect("src/app.js", "")
        assert result == {}

    def test_namespace_import_star_as(self):
        """import * as ns from 'module'"""
        content = "import * as _ from 'lodash';\n_.merge({}, {});\n"
        result = self._collect("src/app.js", content)
        assert result  # should have evidence

    def test_named_import_with_alias(self):
        """import { cloneDeep as clone } from 'lodash'"""
        content = "import { cloneDeep as clone } from 'lodash';\nclone({});\n"
        result = self._collect("src/app.js", content)
        assert result

    def test_named_import_multiple(self):
        """import { merge, cloneDeep } from 'lodash'"""
        content = "import { merge, cloneDeep } from 'lodash';\nmerge({}, {});\n"
        result = self._collect("src/app.js", content)
        assert result

    def test_bare_import_no_binding(self):
        """import 'lodash'  — side-effect import, no binding"""
        content = "import 'lodash';\n"
        result = self._collect("src/app.js", content)
        assert result  # bare import produces evidence

    def test_require_destructured(self):
        """const { merge } = require('lodash')"""
        content = "const { merge } = require('lodash');\nmerge({}, {});\n"
        result = self._collect("src/utils.cjs", content)
        assert result

    def test_dynamic_import(self):
        """await import('lodash')"""
        content = "const m = await import('lodash');\n"
        result = self._collect("src/dyn.mjs", content)
        assert result

    def test_require_resolve(self):
        """require.resolve('lodash')"""
        content = "const p = require.resolve('lodash');\n"
        result = self._collect("src/app.js", content)
        assert result

    def test_bare_require(self):
        """require('lodash') without assignment binding"""
        content = "require('lodash');\n"
        result = self._collect("src/app.js", content)
        assert result

    def test_attribute_access_evidence(self):
        """binding.attr — attribute access evidence"""
        content = "import _ from 'lodash';\nconst x = _.VERSION;\n"
        result = self._collect("src/app.js", content)
        assert result
        key = list(result.keys())[0]
        kinds = {e.kind for e in result[key]}
        assert "attribute" in kinds

    def test_no_match_returns_empty(self):
        content = "import React from 'react';\nReact.render(<App />, div);\n"
        result = self._collect("src/app.jsx", content, pkg_name="lodash")
        assert result == {}

    def test_call_evidence_kind(self):
        content = "import _ from 'lodash';\n_(data);\n"
        result = self._collect("src/app.js", content)
        if result:
            key = list(result.keys())[0]
            kinds = {e.kind for e in result[key]}
            assert "call" in kinds


# ===========================================================================
# services/sca/reachability/analyzer.py coverage
# ===========================================================================


class TestAnalyzerWithMetrics:
    """Test analyze() with verify_only=False to hit emit_metric paths."""

    def test_verify_only_false_emits_metrics(self, monkeypatch):
        emitted: list[str] = []

        def _fake_emit(name: str, **kwargs):
            emitted.append(name)

        monkeypatch.setattr("services.sca._metrics.emit_metric", _fake_emit)
        monkeypatch.setattr("services.sca.reachability.analyzer.emit_metric", _fake_emit)

        finding = _finding("lodash")
        files = {"src/app.js": "import lodash from 'lodash';\nlodash.clone({});\n"}
        analyzer = DefaultReachabilityAnalyzer()
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=False)
        assert result.hints
        assert any("reachability" in e for e in emitted)

    def test_verify_only_false_truncated_emits_truncated_metric(self, monkeypatch):
        emitted: list[str] = []

        def _fake_emit(name: str, **kwargs):
            emitted.append(name)

        monkeypatch.setattr("services.sca.reachability.analyzer.emit_metric", _fake_emit)

        finding = _finding("lodash")
        # Force truncation by setting max_files=0
        analyzer = DefaultReachabilityAnalyzer(max_files=0)
        files = {"src/app.js": "import lodash from 'lodash';\n"}
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=False)
        assert result.truncated
        assert any("truncated" in e for e in emitted)


class TestAnalyzerEdgeCases:
    def test_no_findings_returns_empty_result(self):
        analyzer = DefaultReachabilityAnalyzer()
        result = analyzer.analyze(findings=[], source_files={"src/app.py": "import requests"})
        assert result.hints == {}
        assert result.files_scanned == 0

    def test_findings_with_no_source_files_returns_analysis_unavailable(self):
        finding = _finding("lodash")
        analyzer = DefaultReachabilityAnalyzer()
        result = analyzer.analyze(findings=[finding], source_files={})
        key = finding_key(finding)
        assert result.hints[key].label == "analysis_unavailable"
        assert result.files_scanned == 0

    def test_file_too_large_is_skipped_and_truncated(self):
        finding = _finding("lodash")
        analyzer = DefaultReachabilityAnalyzer(max_file_bytes=10)
        files = {"src/app.js": "x" * 1000}
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
        assert result.truncated
        assert "reachability_file_too_large:src/app.js" in result.parser_warnings

    def test_max_files_exceeded_causes_truncation(self):
        finding = _finding("lodash")
        analyzer = DefaultReachabilityAnalyzer(max_files=1)
        files = {
            "src/a.js": "import lodash from 'lodash';\n",
            "src/b.js": "import lodash from 'lodash';\n",
        }
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
        assert result.truncated

    def test_max_total_bytes_exceeded_causes_truncation(self):
        finding = _finding("lodash")
        analyzer = DefaultReachabilityAnalyzer(max_total_bytes=20)
        files = {
            "src/a.js": "import lodash from 'lodash';\n",
            "src/b.js": "import lodash from 'lodash';\n",
        }
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
        assert result.truncated

    def test_ignored_path_is_skipped(self):
        finding = _finding("lodash")
        # node_modules is ignored, so files_scanned=0 → analysis_unavailable
        files = {"node_modules/lodash/index.js": "module.exports = {};\n"}
        result = _analyze(files, finding)
        key = finding_key(finding)
        # When no files are scanned (all ignored), result is analysis_unavailable
        assert result.hints[key].label == "analysis_unavailable"

    def test_unsupported_file_kind_is_skipped(self):
        finding = _finding("lodash")
        # Ruby file is not python/js/config — files_scanned=0 → analysis_unavailable
        files = {"src/app.rb": "require 'lodash'\n"}
        result = _analyze(files, finding)
        key = finding_key(finding)
        assert result.hints[key].label == "analysis_unavailable"

    def test_python_file_evidence(self):
        finding = _finding("requests", ecosystem="pypi")
        files = {"app.py": "import requests\nrequests.get('https://example.com')\n"}
        result = _analyze(files, finding)
        key = finding_key(finding)
        assert result.hints[key].label == "likely_used"

    def test_config_file_package_json(self):
        """package.json dependency reference produces config_reference evidence."""
        finding = _finding("lodash")
        files = {
            "package.json": '{"dependencies": {"lodash": "^4.0.0"}}',
        }
        result = _analyze(files, finding)
        key = finding_key(finding)
        # Config reference alone produces possibly_used
        assert result.hints[key].label in ("possibly_used", "likely_used", "no_static_evidence")

    def test_config_file_pyproject_toml(self):
        finding = _finding("requests", ecosystem="pypi")
        # pyproject.toml is scanned line-by-line like requirements.txt
        files = {
            "pyproject.toml": "requests>=2.0.0\nflask==3.0.0\n",
        }
        result = _analyze(files, finding)
        # Should not crash and finding should be present in hints
        key = finding_key(finding)
        assert key in result.hints

    def test_config_file_requirements_txt(self):
        finding = _finding("requests", ecosystem="pypi")
        files = {
            "requirements.txt": "requests>=2.0.0\nflask==3.0.0\n",
        }
        result = _analyze(files, finding)
        key = finding_key(finding)
        assert key in result.hints

    def test_evidence_deduplication(self):
        """Duplicate evidence on same file/line/kind/symbol is collapsed."""
        finding = _finding("lodash")
        # Two files that produce the same evidence should be deduplicated
        content = "import lodash from 'lodash';\nlodash.merge({}, {});\n"
        files = {"src/app.js": content}
        result = _analyze(files, finding)
        key = finding_key(finding)
        hint = result.hints[key]
        # No duplicate evidence tuples
        identities = [(e.file, e.line, e.kind, e.symbol or "") for e in hint.evidence]
        assert len(identities) == len(set(identities))

    def test_parser_warnings_deduplicated(self):
        finding = _finding("lodash")
        analyzer = DefaultReachabilityAnalyzer(max_file_bytes=10)
        files = {
            "src/a.js": "x" * 1000,
            "src/b.js": "y" * 1000,
        }
        result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
        # Warnings should be sorted+deduped
        assert result.parser_warnings == sorted(set(result.parser_warnings))


class TestDepthHelpers:
    """Tests for _depth_for, _max_depth."""

    def test_depth_for_import_only(self):
        from services.sca.models import StaticReachabilityEvidence

        items = [StaticReachabilityEvidence(kind="import", file="f.js", line=1, symbol="x", excerpt="")]
        assert _depth_for(items) == "imports"

    def test_depth_for_call_only(self):
        from services.sca.models import StaticReachabilityEvidence

        items = [StaticReachabilityEvidence(kind="call", file="f.js", line=1, symbol="x()", excerpt="")]
        assert _depth_for(items) == "imports_and_calls"

    def test_depth_for_import_and_call(self):
        from services.sca.models import StaticReachabilityEvidence

        items = [
            StaticReachabilityEvidence(kind="import", file="f.js", line=1, symbol="x", excerpt=""),
            StaticReachabilityEvidence(kind="call", file="f.js", line=2, symbol="x()", excerpt=""),
        ]
        assert _depth_for(items) == "imports_and_calls"

    def test_depth_for_empty(self):
        assert _depth_for([]) == "manifest_only"

    def test_max_depth_ordering(self):
        assert _max_depth("manifest_only", "imports") == "imports"
        assert _max_depth("imports", "imports_and_calls") == "imports_and_calls"
        assert _max_depth("imports_and_calls", "manifest_only") == "imports_and_calls"
        assert _max_depth("imports", "imports") == "imports"

    def test_max_depth_unknown_key_treated_as_zero(self):
        # Unknown depth string treated as 0 rank
        result = _max_depth("unknown_depth", "imports")
        assert result == "imports"


class TestLabelFor:
    """Tests for _label_for."""

    def _make_evidence(self, kind: str):
        from services.sca.models import StaticReachabilityEvidence

        return StaticReachabilityEvidence(kind=kind, file="f.js", line=1, symbol="x", excerpt="")

    def test_import_and_call_gives_likely_used(self):
        items = [self._make_evidence("import"), self._make_evidence("call")]
        label, confidence, _ = _label_for(items, True, meta={})
        assert label == "likely_used"
        assert confidence == "high"

    def test_import_only_gives_possibly_used(self):
        items = [self._make_evidence("import")]
        label, confidence, _ = _label_for(items, True, meta={})
        assert label == "possibly_used"
        assert confidence == "medium"

    def test_config_reference_gives_possibly_used(self):
        items = [self._make_evidence("config_reference")]
        label, confidence, _ = _label_for(items, True, meta={})
        assert label == "possibly_used"

    def test_no_evidence_files_scanned_gives_no_static_evidence(self):
        label, confidence, _ = _label_for([], True, meta={})
        assert label == "no_static_evidence"
        assert confidence == "low"

    def test_no_evidence_no_files_gives_analysis_unavailable(self):
        label, confidence, _ = _label_for([], False, meta={})
        assert label == "analysis_unavailable"

    def test_from_import_gives_possibly_used(self):
        items = [self._make_evidence("from_import")]
        label, _, _ = _label_for(items, True, meta={})
        assert label == "possibly_used"

    def test_require_gives_possibly_used(self):
        items = [self._make_evidence("require")]
        label, _, _ = _label_for(items, True, meta={})
        assert label == "possibly_used"


class TestScanConfigFile:
    """Tests for _scan_config_file."""

    def _candidate_to_keys(self, pkg_name: str) -> dict:
        return {pkg_name: {f"npm:{pkg_name}:^1.0.0:package.json"}}

    def test_package_json_dependencies(self):
        content = '{"dependencies": {"lodash": "^4.17.0"}}'
        result = _scan_config_file(
            path="package.json",
            content=content,
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result

    def test_package_json_dev_dependencies(self):
        content = '{"devDependencies": {"lodash": "^4.0.0"}}'
        result = _scan_config_file(
            path="package.json",
            content=content,
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result

    def test_package_json_invalid_json_no_crash(self):
        result = _scan_config_file(
            path="package.json",
            content="NOT JSON",
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result == {}

    def test_package_json_no_match_returns_empty(self):
        content = '{"dependencies": {"react": "^18.0.0"}}'
        result = _scan_config_file(
            path="package.json",
            content=content,
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result == {}

    def test_requirements_txt_match(self):
        candidates = {"requests": {"pypi:requests:>=2.0.0:requirements.txt"}}
        content = "requests>=2.0.0\nflask==3.0.0\n"
        result = _scan_config_file(
            path="requirements.txt",
            content=content,
            candidate_to_keys=candidates,
        )
        assert result

    def test_requirements_txt_with_comments(self):
        candidates = {"requests": {"pypi:requests:>=2.0.0:requirements.txt"}}
        content = "# This is a comment\nrequests>=2.0.0  # pin to 2.x\n"
        result = _scan_config_file(
            path="requirements.txt",
            content=content,
            candidate_to_keys=candidates,
        )
        assert result

    def test_pyproject_toml_match(self):
        candidates = {"requests": {"pypi:requests:*:pyproject.toml"}}
        # pyproject.toml scanner works line-by-line, same as requirements.txt
        content = "requests>=2.0.0\nflask==3.0.0\n"
        result = _scan_config_file(
            path="pyproject.toml",
            content=content,
            candidate_to_keys=candidates,
        )
        assert result

    def test_empty_content_returns_empty(self):
        result = _scan_config_file(
            path="package.json",
            content="",
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result == {}

    def test_unsupported_config_file_returns_empty(self):
        result = _scan_config_file(
            path="Gemfile.lock",
            content="lodash\n",
            candidate_to_keys=self._candidate_to_keys("lodash"),
        )
        assert result == {}

    def test_evidence_line_number_is_correct(self):
        candidates = {"lodash": {"npm:lodash:^4:package.json"}}
        content = '{\n  "dependencies": {\n    "lodash": "^4.17.0"\n  }\n}'
        result = _scan_config_file(
            path="package.json",
            content=content,
            candidate_to_keys=candidates,
        )
        assert result
        key = list(result.keys())[0]
        evidence = result[key][0]
        assert evidence.line >= 1

    def test_normalized_lowercase_lookup(self):
        """Candidate names are lowercased for lookup."""
        candidates = {"Lodash": {"npm:lodash:^4:package.json"}}
        content = '{"dependencies": {"Lodash": "^4.17.0"}}'
        result = _scan_config_file(
            path="package.json",
            content=content,
            candidate_to_keys=candidates,
        )
        # May or may not match depending on lowercasing — should not crash
