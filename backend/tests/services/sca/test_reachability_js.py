"""Spec §9.4 — JavaScript / TypeScript static reachability."""

from __future__ import annotations

from services.sca.models import PackageFinding
from services.sca.reachability.analyzer import (
    DefaultReachabilityAnalyzer,
    finding_key,
)


def _finding(name: str = "lodash") -> PackageFinding:
    return PackageFinding(
        ecosystem="npm",
        name=name,
        requested_specifier="^4.0.0",
        severity="high",
        reason_codes=["known_vulnerability"],
        confidence="high",
        reason="x",
        source_file="package-lock.json",
    )


def _analyze(files: dict[str, str], finding: PackageFinding):
    analyzer = DefaultReachabilityAnalyzer()
    result = analyzer.analyze(findings=[finding], source_files=files, verify_only=True)
    return result.hints[finding_key(finding)]


def test_detects_import_default_and_call():
    finding = _finding("lodash")
    files = {
        "src/app.js": "import lodash from 'lodash';\nlodash.cloneDeep({a: 1});\n",
    }
    hint = _analyze(files, finding)
    assert hint.label == "likely_used", "import + call must produce likely_used"
    assert hint.confidence == "high"
    kinds = {item.kind for item in hint.evidence}
    assert "import" in kinds and "call" in kinds


def test_detects_require_and_attribute():
    finding = _finding("lodash")
    files = {
        "src/app.cjs": "const _ = require('lodash');\nconst out = _.utils;\n",
    }
    hint = _analyze(files, finding)
    assert hint.label == "likely_used", "require + attribute access => likely_used"
    kinds = {item.kind for item in hint.evidence}
    assert "require" in kinds


def test_detects_dynamic_import_and_require_resolve():
    finding = _finding("lodash")
    files = {
        "src/dyn.mjs": "await import('lodash');\nrequire.resolve('lodash');\n",
    }
    hint = _analyze(files, finding)
    assert hint.label == "possibly_used", "dynamic import / require.resolve without binding usage => possibly_used"


def test_import_only_produces_possibly_used():
    finding = _finding("lodash")
    files = {"src/onlyimport.ts": "import 'lodash';\n"}
    hint = _analyze(files, finding)
    assert hint.label == "possibly_used"
    assert hint.confidence == "medium"


def test_node_modules_files_are_ignored():
    finding = _finding("lodash")
    files = {
        "node_modules/lodash/index.js": "module.exports = {};\n",
        "src/app.js": "// no usage here\n",
    }
    hint = _analyze(files, finding)
    assert hint.label == "no_static_evidence"


def test_min_js_files_are_ignored():
    finding = _finding("lodash")
    files = {"public/bundle.min.js": "import lodash from 'lodash';lodash();", "src/x.js": ""}
    hint = _analyze(files, finding)
    assert hint.label == "no_static_evidence", "minified files must be skipped"


def test_scoped_package_resolution():
    finding = _finding("@scope/util")
    files = {
        "src/app.ts": "import util from '@scope/util';\nutil.run();\n",
    }
    hint = _analyze(files, finding)
    assert hint.label == "likely_used"


def test_evidence_capped_at_20_per_finding():
    finding = _finding("lodash")
    body = "import lodash from 'lodash';\n" + "lodash.x();\n" * 50
    hint = _analyze({"src/big.js": body}, finding)
    assert len(hint.evidence) <= 20, "evidence must be capped at 20 per finding"
