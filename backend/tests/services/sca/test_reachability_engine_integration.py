"""Spec §9.4 — engine attaches static_reachability after verdict."""

from __future__ import annotations

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest
from services.sca.osv_client import OSVAdvisory
from services.sca.registry_clients import PackageRegistryMetadata


@pytest.fixture
def reach_on(monkeypatch):
    monkeypatch.setenv("MCP_SECURITY_SCA_REACHABILITY_ENABLED", "true")
    monkeypatch.delenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", raising=False)
    monkeypatch.delenv("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED", raising=False)


def _meta() -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version="2.31.0",
        versions=["2.20.0", "2.31.0"],
        release_dates={},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=3,
        repository_url="https://github.com/example/requests",
        homepage_url=None,
        license="MIT",
        source="pypi_registry",
        from_cache=False,
    )


def _adv() -> OSVAdvisory:
    return OSVAdvisory(
        id="GHSA-requests",
        severity="high",
        summary="x",
        fixed_versions=["2.31.0"],
        affected_ranges=["ECOSYSTEM:introduced:0,fixed:2.31.0"],
        url="https://osv.dev/vulnerability/GHSA-requests",
        is_malicious=False,
        reason_code="known_vulnerability",
        aliases=[],
    )


def test_engine_attaches_hint_and_appends_data_source(
    reach_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("requests", _meta())
    mock_osv.set_advisories("pypi", "requests", "2.20.0", [_adv()])

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="pip",
        packages=[DependencyRequest(ecosystem="pypi", name="requests", requested_specifier="==2.20.0")],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"app.py": "import requests\nrequests.get('x')\n"},
    )
    finding = res.blocked_packages[0]
    assert finding.static_reachability is not None
    assert finding.static_reachability.label == "likely_used"
    assert "static_reachability" in res.metadata.data_sources
    assert "reachability" in res.metadata.engine_capabilities


def test_evidence_capped_and_sorted(
    reach_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("requests", _meta())
    mock_osv.set_advisories("pypi", "requests", "2.20.0", [_adv()])

    body = "import requests\n" + "requests.get('x')\n" * 50
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="pip",
        packages=[DependencyRequest(ecosystem="pypi", name="requests", requested_specifier="==2.20.0")],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"a.py": body},
    )
    hint = res.blocked_packages[0].static_reachability
    assert hint is not None
    assert len(hint.evidence) <= 20, "evidence cap not enforced by engine path"
    sorted_keys = [(e.file, e.line, e.kind, e.symbol or "") for e in hint.evidence]
    assert sorted_keys == sorted(sorted_keys), "evidence must be sorted deterministically"
