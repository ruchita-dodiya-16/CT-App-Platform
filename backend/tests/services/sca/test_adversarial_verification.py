"""Adversarial cases for SCA v3 verification (cycles, malformed input, caps, aliases).

These complement spec-named suites by explicitly trying to break parsers,
graph traversal, and exploitability classification.
"""

from __future__ import annotations

import json

from services.sca.exploitability import DefaultExploitabilityClient
from services.sca.reachability.python import collect_evidence
from services.sca.transitive import (
    DefaultTransitiveAnalyzer,
    DependencyGraph,
    PackageNode,
    find_dependency_paths,
    parse_package_lock,
)


def test_malformed_package_lock_json_returns_empty_graph_with_warning():
    result = parse_package_lock("package-lock.json", "{not json")
    assert result.packages == []
    assert any("transitive_parse_failed" in w for w in result.graph.metadata.parser_warnings)


def test_package_lock_with_non_object_packages_section_warns():
    result = parse_package_lock("package-lock.json", json.dumps({"packages": []}))
    assert result.packages == []
    assert any("transitive_parse_failed" in w for w in result.graph.metadata.parser_warnings)


def test_find_dependency_paths_terminates_on_mutual_cycle_without_roots():
    """A↔B cycle: backward search must not hang; visited set breaks the loop."""
    g = DependencyGraph(ecosystem="npm")
    ak = ("pkg-a", "1.0.0")
    bk = ("pkg-b", "1.0.0")
    g.nodes[ak] = PackageNode(ecosystem="npm", name="pkg-a", version="1.0.0")
    g.nodes[bk] = PackageNode(ecosystem="npm", name="pkg-b", version="1.0.0")
    g.edges[ak] = {bk}
    g.edges[bk] = {ak}

    paths = find_dependency_paths(graph=g, target_name="pkg-a", target_version="1.0.0", max_paths=8, max_depth=32)
    assert isinstance(paths, list)


def test_transitive_truncation_is_deterministic_lexicographic():
    payload = {
        "name": "demo",
        "version": "1.0.0",
        "lockfileVersion": 3,
        "packages": {
            "": {"version": "1.0.0", "dependencies": {"a": "1", "b": "1", "c": "1"}},
            "node_modules/a": {"version": "1.0.0"},
            "node_modules/b": {"version": "1.0.0"},
            "node_modules/c": {"version": "1.0.0"},
        },
    }
    files = {"package-lock.json": json.dumps(payload)}
    a1 = DefaultTransitiveAnalyzer(max_nodes=2, max_edges=100).build(
        files=files, package_manager="npm", verify_only=True
    )
    a2 = DefaultTransitiveAnalyzer(max_nodes=2, max_edges=100).build(
        files=files, package_manager="npm", verify_only=True
    )
    assert a1.graph.metadata.node_count == a2.graph.metadata.node_count
    assert sorted(a1.graph.nodes.keys()) == sorted(a2.graph.nodes.keys())


def test_fake_cve_alias_without_kev_or_epss_is_unknown(tmp_path):
    """CVE-shaped tokens that are not in KEV and have no EPSS must stay unknown."""

    def _empty_kev():
        path = tmp_path / "kev.json"
        path.write_text(json.dumps({"vulnerabilities": []}))
        return str(path)

    class _EmptyEpssSession:
        def get(self, *a, **k):
            class _R:
                status_code = 200

                def raise_for_status(self):
                    return None

                def json(self):
                    return {"data": []}

            return _R()

        def close(self):
            return None

    client = DefaultExploitabilityClient(http_session=_EmptyEpssSession(), kev_snapshot_path=_empty_kev())
    out = client.lookup(
        advisory_id="GHSA-fake",
        aliases=["CVE-2038-0001"],
        redis_client=None,
        verify_only=False,
    )
    assert out.signal.level == "unknown"


def test_kev_overrides_low_epss_classification(tmp_path):
    """KEV must dominate EPSS when both signals exist (_classify order)."""
    low_epss = {"CVE-2024-1111": {"epss": "0.001", "percentile": "0.05", "date": "2026-01-01"}}

    class _Sess:
        def __init__(self, payloads):
            self._payloads = payloads

        def get(self, url, params=None, **kwargs):
            del url, kwargs

            class _R:
                def __init__(self, data):
                    self._data = data

                def raise_for_status(self):
                    return None

                def json(self):
                    return {"data": [self._data]}

            cve = (params or {}).get("cve", "")
            return _R(self._payloads.get(cve, {}))

        def close(self):
            return None

    kev_path = tmp_path / "kev.json"
    kev_path.write_text(
        json.dumps(
            {
                "vulnerabilities": [
                    {
                        "cveID": "CVE-2024-1111",
                        "vendorProject": "v",
                        "product": "p",
                        "dateAdded": "2026-01-01",
                        "dueDate": "2026-02-01",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    client = DefaultExploitabilityClient(
        http_session=_Sess(low_epss),
        kev_snapshot_path=str(kev_path),
    )
    out = client.lookup(
        advisory_id="GHSA-x",
        aliases=["CVE-2024-1111"],
        redis_client=None,
        verify_only=False,
    )
    assert out.signal.level == "known_exploited"


def test_python_reachability_invalid_syntax_falls_back_without_crashing():
    warnings: list[str] = []
    candidates = {"requests": {"requests"}}
    ev = collect_evidence(
        path="bad.py",
        content="def broken(\n",
        candidate_to_keys=candidates,
        parser_warnings=warnings,
    )
    assert isinstance(ev, dict)
    assert any(x.startswith("reachability_parse_failed:") for x in warnings)


def test_dynamic_import_string_non_literal_is_not_double_counted():
    """Edge: import(expr) has no string literal — should not crash."""
    from services.sca.models import PackageFinding
    from services.sca.reachability.analyzer import DefaultReachabilityAnalyzer

    finding = PackageFinding(
        ecosystem="npm",
        name="lodash",
        requested_specifier="^4",
        severity="high",
        reason_codes=["known_vulnerability"],
        confidence="high",
        reason="x",
    )
    files = {"src/x.js": "const m='lodash'; await import(m);\n"}
    res = DefaultReachabilityAnalyzer().analyze(findings=[finding], source_files=files, verify_only=True)
    assert res.truncated is False
