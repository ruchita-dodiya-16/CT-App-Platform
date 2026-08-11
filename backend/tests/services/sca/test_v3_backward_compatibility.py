"""Spec §9.1 — with all v3 flags off, output equals pre-v3 behavior.

Asserts:
* ``verdict``, ``summary``, ``blocked_packages``, ``risky_packages``,
  ``safer_versions``, ``safer_alternatives``, and ``reasons`` keep their
  pre-v3 shape.
* New v3 fields default to safe empty/None/unknown values.
* ``metadata.engine_version`` stays ``sca-v1`` when no v3 modules attach
  anything.
"""

from __future__ import annotations

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest
from services.sca.osv_client import OSVAdvisory
from services.sca.registry_clients import PackageRegistryMetadata


@pytest.fixture(autouse=True)
def _all_v3_flags_off(monkeypatch):
    monkeypatch.delenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", raising=False)
    monkeypatch.delenv("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED", raising=False)
    monkeypatch.delenv("MCP_SECURITY_SCA_REACHABILITY_ENABLED", raising=False)


def _pypi(name: str, versions: list[str]) -> PackageRegistryMetadata:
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
        homepage_url=f"https://example.com/{name}",
        license="MIT",
        source="pypi_registry",
        from_cache=False,
    )


def test_clean_run_has_no_v3_fields_attached(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("requests", _pypi("requests", ["2.31.0"]))
    mock_osv.set_advisories("pypi", "requests", "2.31.0", [])

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install requests==2.31.0",
        package_manager="pip",
        packages=[DependencyRequest(ecosystem="pypi", name="requests", requested_specifier="==2.31.0")],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow"
    assert res.summary == "Allowed all requested packages."
    assert res.blocked_packages == []
    assert res.risky_packages == []
    assert res.safer_versions == []
    assert res.safer_alternatives == []
    assert res.reasons == []
    assert res.metadata.engine_version == "sca-v1", "no v3 fields => engine remains sca-v1"
    assert res.metadata.graph is None, "graph metadata must be absent when transitive disabled"


def test_existing_blocking_advisory_keeps_v25_shape(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("requests", _pypi("requests", ["2.20.0", "2.31.0"]))
    mock_osv.set_advisories(
        "pypi",
        "requests",
        "2.20.0",
        [
            OSVAdvisory(
                id="GHSA-requests",
                severity="high",
                summary="x",
                fixed_versions=["2.31.0"],
                affected_ranges=["ECOSYSTEM:introduced:0,fixed:2.31.0"],
                url="https://osv.dev/vulnerability/GHSA-requests",
                is_malicious=False,
                reason_code="known_vulnerability",
                aliases=["CVE-2024-12345"],
            )
        ],
    )
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install requests==2.20.0",
        package_manager="pip",
        packages=[DependencyRequest(ecosystem="pypi", name="requests", requested_specifier="==2.20.0")],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )
    assert res.verdict == "block"
    assert len(res.blocked_packages) == 1
    finding = res.blocked_packages[0]
    assert finding.relationship == "unknown", "no graph => relationship must default to unknown"
    assert finding.dependency_paths == []
    assert finding.introduced_by == []
    assert finding.graph_context is None
    assert finding.exploitability is None, "exploitability disabled => no signal attached"
    assert finding.static_reachability is None, "reachability disabled => no hint attached"
    assert res.metadata.engine_version == "sca-v1", "engine_version must remain sca-v1 when v3 attaches nothing"
