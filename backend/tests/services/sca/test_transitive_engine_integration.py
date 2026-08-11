"""Spec §9.2 — engine + transitive analysis end-to-end."""

from __future__ import annotations

import json

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest
from services.sca.osv_client import OSVAdvisory
from services.sca.registry_clients import PackageRegistryMetadata


@pytest.fixture
def transitive_on(monkeypatch):
    monkeypatch.setenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", "true")
    monkeypatch.delenv("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED", raising=False)
    monkeypatch.delenv("MCP_SECURITY_SCA_REACHABILITY_ENABLED", raising=False)


def _pkg_lock_with_vulnerable_transitive() -> str:
    payload = {
        "name": "demo",
        "version": "1.0.0",
        "lockfileVersion": 3,
        "requires": True,
        "packages": {
            "": {
                "name": "demo",
                "version": "1.0.0",
                "dependencies": {"express": "^4.0.0"},
            },
            "node_modules/express": {
                "version": "4.18.0",
                "dependencies": {"badpkg": "^1.0.0"},
            },
            "node_modules/badpkg": {"version": "1.0.0"},
        },
    }
    return json.dumps(payload)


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


def test_transitive_critical_advisory_blocks_through_lockfile(
    transitive_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_npm_registry.set_metadata("express", _meta("express", ["4.18.0"]))
    mock_npm_registry.set_metadata("badpkg", _meta("badpkg", ["1.0.0", "2.0.0"]))
    mock_osv.set_advisories("npm", "express", "4.18.0", [])
    mock_osv.set_advisories("npm", "badpkg", "1.0.0", [_critical("badpkg", "2.0.0")])

    direct = [DependencyRequest(ecosystem="npm", name="express", requested_specifier="^4.0.0")]
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="npm",
        packages=direct,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"package-lock.json": _pkg_lock_with_vulnerable_transitive()},
    )

    blocked_names = {p.name for p in res.blocked_packages}
    assert "badpkg" in blocked_names, (
        "transitive critical advisory must produce a blocked finding when lockfile expands the package surface"
    )
    assert res.verdict == "block"
    bad = next(p for p in res.blocked_packages if p.name == "badpkg")
    assert bad.relationship == "transitive", "badpkg must be tagged as transitive"
    assert bad.dependency_paths, "dependency_paths must be populated for transitive vuln"
    assert bad.introduced_by, "introduced_by must list the introducing root package"
    assert any(intro.startswith("npm:express@") for intro in bad.introduced_by), (
        f"introduced_by must reference the express root, got {bad.introduced_by!r}"
    )
    assert "transitive" in res.metadata.engine_capabilities
    assert res.metadata.engine_version == "sca-v3.0"
    assert "package_lock" in res.metadata.data_sources


def test_direct_finding_marked_as_direct(
    transitive_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_npm_registry.set_metadata("express", _meta("express", ["4.18.0", "5.0.0"]))
    mock_osv.set_advisories(
        "npm",
        "express",
        "4.18.0",
        [_critical("express", "5.0.0")],
    )
    mock_npm_registry.set_metadata("badpkg", _meta("badpkg", ["1.0.0"]))
    mock_osv.set_advisories("npm", "badpkg", "1.0.0", [])

    direct = [DependencyRequest(ecosystem="npm", name="express", requested_specifier="^4.0.0")]
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="npm",
        packages=direct,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"package-lock.json": _pkg_lock_with_vulnerable_transitive()},
    )
    express = next(p for p in res.blocked_packages if p.name == "express")
    assert express.relationship == "direct"


def test_parser_failure_leaves_direct_only_behavior_unchanged(
    transitive_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_npm_registry.set_metadata("express", _meta("express", ["4.18.0"]))
    mock_osv.set_advisories("npm", "express", "4.18.0", [])

    direct = [DependencyRequest(ecosystem="npm", name="express", requested_specifier="^4.0.0")]
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="pr",
        install_command=None,
        package_manager="npm",
        packages=direct,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files={"package-lock.json": "{not json"},
    )
    assert res.verdict == "allow", "broken lockfile must not break the engine"
    assert res.blocked_packages == []
