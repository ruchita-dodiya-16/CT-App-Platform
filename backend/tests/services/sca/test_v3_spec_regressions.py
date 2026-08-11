"""Adversarial regressions for SCA v3 spec guarantees.

These tests intentionally target spec-level contracts that were not exercised
by the original v3 suite: prebuilt dependency graphs, alias parsing for CVE
extraction, and reachability-aware safer-version ordering.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.sca.engine import verify_dependencies
from services.sca.exploitability import DefaultExploitabilityClient
from services.sca.models import DependencyGraphMetadata, DependencyRequest, StaticReachabilityHint
from services.sca.osv_client import OSVAdvisory
from services.sca.reachability.analyzer import ReachabilityAnalysisResult, finding_key
from services.sca.registry_clients import PackageRegistryMetadata
from services.sca.transitive import DependencyGraph, PackageNode


def _meta(name: str, versions: list[str]) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=versions[-1],
        versions=versions,
        release_dates={},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=3,
        repository_url=f"https://github.com/example/{name}",
        homepage_url=None,
        license="MIT",
        source="pypi_registry",
        from_cache=False,
    )


def _npm_meta(name: str, versions: list[str]) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=versions[-1],
        versions=versions,
        release_dates={},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=3,
        repository_url=f"https://github.com/example/{name}",
        homepage_url=None,
        license="MIT",
        source="npm_registry",
        from_cache=False,
    )


def _critical(name: str, fixed: str) -> OSVAdvisory:
    return OSVAdvisory(
        id=f"GHSA-{name}",
        severity="critical",
        summary="x",
        fixed_versions=[fixed],
        affected_ranges=[f"ECOSYSTEM:introduced:0,fixed:{fixed}"],
        url=f"https://osv.dev/vulnerability/GHSA-{name}",
        is_malicious=False,
        reason_code="known_vulnerability",
        aliases=[],
    )


class _NoNetworkSession:
    def get(self, *args, **kwargs):  # pragma: no cover - must never run in verify_only mode
        raise AssertionError("verify_only=True must not perform EPSS HTTP fetches")

    def close(self):
        return None


class _StaticReachabilityAnalyzer:
    def analyze(self, *, findings, source_files, verify_only=False):
        del source_files, verify_only
        hints: dict[str, StaticReachabilityHint] = {}
        for finding in findings:
            if finding.name == "zzz":
                hints[finding_key(finding)] = StaticReachabilityHint(
                    label="likely_used",
                    confidence="high",
                    evidence=[],
                    analysis_depth="imports_and_calls",
                    explanation="import plus call evidence",
                )
            else:
                hints[finding_key(finding)] = StaticReachabilityHint(
                    label="possibly_used",
                    confidence="medium",
                    evidence=[],
                    analysis_depth="imports",
                    explanation="import-only evidence",
                )
        return ReachabilityAnalysisResult(
            hints=hints,
            files_scanned=1,
            bytes_scanned=1,
            truncated=False,
            parser_warnings=[],
        )


def test_dependency_graph_input_expands_analysis_surface(
    monkeypatch,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """Spec §1.1/§3.6: injected graphs must expand analysis beyond direct packages."""

    monkeypatch.setenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", "true")

    graph = DependencyGraph(
        ecosystem="npm",
        metadata=DependencyGraphMetadata(
            source_files=["package-lock.json"],
            lockfile_kind="package-lock",
            node_count=2,
            edge_count=1,
            truncated=False,
            parser_warnings=[],
        ),
    )
    express = PackageNode(ecosystem="npm", name="express", version="4.18.0", dependency_group="runtime")
    badpkg = PackageNode(ecosystem="npm", name="badpkg", version="1.0.0", dependency_group="transitive")
    graph.nodes[("express", "4.18.0")] = express
    graph.nodes[("badpkg", "1.0.0")] = badpkg
    graph.edges[("express", "4.18.0")] = {("badpkg", "1.0.0")}
    graph.roots.add(("express", "4.18.0"))

    mock_npm_registry.set_metadata("express", _npm_meta("express", ["4.18.0"]))
    mock_npm_registry.set_metadata("badpkg", _npm_meta("badpkg", ["1.0.0", "2.0.0"]))
    mock_osv.set_advisories("npm", "express", "4.18.0", [])
    mock_osv.set_advisories("npm", "badpkg", "1.0.0", [_critical("badpkg", "2.0.0")])

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="npm",
        packages=[
            DependencyRequest(
                ecosystem="npm",
                name="express",
                requested_specifier="^4.0.0",
                resolved_version="4.18.0",
            )
        ],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        dependency_graph=graph,
    )

    blocked_names = {finding.name for finding in res.blocked_packages}
    assert "badpkg" in blocked_names, (
        "When callers provide a resolved dependency_graph, the engine must still scan "
        "transitive nodes for advisories and include them in verdict computation."
    )


def test_embedded_cve_alias_is_still_enriched_from_kev_snapshot(tmp_path: Path):
    """Spec §4.3/§4.9: CVEs must be extracted from alias text, not only exact tokens."""

    kev_path = tmp_path / "kev.json"
    kev_path.write_text(
        json.dumps(
            {
                "vulnerabilities": [
                    {
                        "cveID": "CVE-2024-1111",
                        "vendorProject": "vendor",
                        "product": "product",
                        "dateAdded": "2026-01-01",
                        "dueDate": "2026-02-01",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    client = DefaultExploitabilityClient(
        http_session=_NoNetworkSession(),
        kev_snapshot_path=str(kev_path),
    )

    result = client.lookup(
        advisory_id="GHSA-demo",
        aliases=["Vendor bulletin references CVE-2024-1111 in affected builds."],
        redis_client=None,
        verify_only=True,
    )

    assert result.signal.level == "known_exploited", (
        "KEV enrichment should work when a CVE appears inside a longer alias string, "
        "because the spec requires regex extraction rather than whole-string matching."
    )


def test_safer_versions_secondary_sort_prefers_likely_used_findings(
    monkeypatch,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """Spec §5.8: likely-used findings should rank ahead of weaker static evidence."""

    monkeypatch.setenv("MCP_SECURITY_SCA_REACHABILITY_ENABLED", "true")
    monkeypatch.delenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", raising=False)
    monkeypatch.delenv("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED", raising=False)

    mock_pypi_registry.set_metadata("aaa", _meta("aaa", ["1.0.0", "1.1.0"]))
    mock_pypi_registry.set_metadata("zzz", _meta("zzz", ["1.0.0", "1.1.0"]))
    mock_osv.set_advisories("pypi", "aaa", "1.0.0", [_critical("aaa", "1.1.0")])
    mock_osv.set_advisories("pypi", "zzz", "1.0.0", [_critical("zzz", "1.1.0")])

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install aaa==1.0.0 zzz==1.0.0",
        package_manager="pip",
        packages=[
            DependencyRequest(ecosystem="pypi", name="aaa", requested_specifier="==1.0.0"),
            DependencyRequest(ecosystem="pypi", name="zzz", requested_specifier="==1.0.0"),
        ],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"app.py": "print('bounded source map')\n"},
        reachability_analyzer=_StaticReachabilityAnalyzer(),
    )

    safer_names = [item.name for item in res.safer_versions]
    assert safer_names.index("zzz") < safer_names.index("aaa"), (
        "Reachability is specified as a secondary deterministic ranking signal for "
        "safer versions, so likely_used findings should sort ahead of import-only ones."
    )
