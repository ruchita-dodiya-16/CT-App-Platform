"""Spec §9.4 — static reachability never alters verdict."""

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


@pytest.mark.parametrize(
    ("source_files", "expected_label"),
    [
        ({"app.py": "import requests\nrequests.get('x')\n"}, "likely_used"),
        ({"app.py": "import requests\n"}, "possibly_used"),
        ({"app.py": "import os\n"}, "no_static_evidence"),
    ],
)
def test_verdict_blocked_membership_invariant_under_evidence_strength(
    reach_on,
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
    source_files,
    expected_label,
):
    mock_pypi_registry.set_metadata("requests", _meta())
    mock_osv.set_advisories("pypi", "requests", "2.20.0", [_adv()])

    common = dict(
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
    )
    res = verify_dependencies(source_files=source_files, **common)

    assert res.verdict == "block", "advisory severity drives verdict, not reachability"
    blocked_names = [p.name for p in res.blocked_packages]
    assert blocked_names == ["requests"], "membership must remain identical regardless of label"
    assert res.blocked_packages[0].reason_codes == ["known_vulnerability"]
    assert res.blocked_packages[0].severity == "high"
    assert res.blocked_packages[0].static_reachability is not None
    assert res.blocked_packages[0].static_reachability.label == expected_label
