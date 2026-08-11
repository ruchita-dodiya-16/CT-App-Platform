import logging
from datetime import datetime, timezone

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest
from services.sca.osv_client import OSVAdvisory
from services.sca.registry_clients import PackageRegistryMetadata
from services.sca.typosquat import TyposquatMatch


def _pypi_metadata(name: str, versions: list[str] | None = None, *, sparse: bool = False) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=(versions or ["1.0.0"])[-1],
        versions=versions or ["1.0.0"],
        release_dates={},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=None if sparse else 3,
        repository_url=None if sparse else f"https://github.com/example/{name}",
        homepage_url=None if sparse else f"https://example.com/{name}",
        license=None if sparse else "MIT",
        source="pypi_registry",
        from_cache=False,
    )


def _npm_metadata(name: str, versions: list[str] | None = None, *, sparse: bool = False) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=(versions or ["1.0.0"])[-1],
        versions=versions or ["1.0.0"],
        release_dates={},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=None if sparse else 3,
        repository_url=None if sparse else f"https://github.com/example/{name}",
        homepage_url=None,
        license=None if sparse else "MIT",
        source="npm_registry",
        from_cache=False,
    )


def _new_sparse_pypi_metadata(name: str) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version="0.1.0",
        versions=["0.1.0"],
        release_dates={"0.1.0": datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc)},
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=1,
        repository_url=None,
        homepage_url=None,
        license="unknown",
        source="pypi_registry",
        from_cache=False,
    )


def _mature_pypi_metadata_with_recent_latest(name: str, latest_version: str) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=latest_version,
        versions=["0.1.0", latest_version],
        release_dates={
            "0.1.0": datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            latest_version: datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc),
        },
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=1,
        repository_url=None,
        homepage_url=None,
        license="unknown",
        source="pypi_registry",
        from_cache=False,
    )


def _mature_npm_metadata_with_recent_latest(name: str, latest_version: str) -> PackageRegistryMetadata:
    return PackageRegistryMetadata(
        exists=True,
        latest_version=latest_version,
        versions=["1.0.0", latest_version],
        release_dates={
            "1.0.0": datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            latest_version: datetime(2026, 4, 15, 12, 0, 0, tzinfo=timezone.utc),
        },
        yanked_versions=set(),
        deprecated=False,
        deprecated_reason=None,
        replacement_name=None,
        maintainer_count=1,
        repository_url=None,
        homepage_url=None,
        license="unknown",
        source="npm_registry",
        from_cache=False,
        created_at=datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
    )


def _high_advisory(package: str, fixed_version: str) -> OSVAdvisory:
    return OSVAdvisory(
        id=f"GHSA-{package}",
        severity="high",
        summary="Historical advisory.",
        fixed_versions=[fixed_version],
        affected_ranges=[f"ECOSYSTEM:introduced:0,fixed:{fixed_version}"],
        url=f"https://osv.dev/vulnerability/GHSA-{package}",
        is_malicious=False,
        reason_code="known_vulnerability",
    )


def test_engine_allows_mature_pypi_packages_with_sparse_metadata(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """Mature popular PyPI packages should not warn on sparse metadata alone."""
    for name, version in {"fastapi": "0.115.6", "uvicorn": "0.32.1"}.items():
        mock_pypi_registry.set_metadata(name, _pypi_metadata(name, [version], sparse=True))
        mock_osv.set_advisories("pypi", name, version, [])

    packages = [
        DependencyRequest(ecosystem="pypi", name="fastapi", requested_specifier="==0.115.6"),
        DependencyRequest(ecosystem="pypi", name="uvicorn", requested_specifier="==0.32.1"),
    ]
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install fastapi==0.115.6 uvicorn==0.32.1",
        package_manager="pip",
        packages=packages,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow", "popular PyPI packages with no vuln must be allowed"
    assert res.risky_packages == [], "sparse metadata alone must not create warnings"


def test_engine_allows_trusted_npm_packages_with_sparse_metadata(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """Trusted npm packages and @types namespace should not warn on sparse metadata."""
    for name, version in {"typescript": "5.7.2", "@types/node": "22.10.2"}.items():
        mock_npm_registry.set_metadata(name, _npm_metadata(name, [version], sparse=True))
        mock_osv.set_advisories("npm", name, version, [])

    packages = [
        DependencyRequest(ecosystem="npm", name="typescript", requested_specifier="5.7.2"),
        DependencyRequest(ecosystem="npm", name="@types/node", requested_specifier="22.10.2"),
    ]
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install typescript@5.7.2 @types/node@22.10.2",
        package_manager="npm",
        packages=packages,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow", "trusted npm packages with sparse metadata must be allowed"
    assert res.risky_packages == [], "metadata incompleteness alone must not warn"


def test_engine_warns_for_new_sparse_package_with_multiple_weak_signals(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """New sparse packages with corroborating weak signals should warn."""
    mock_pypi_registry.set_metadata("new-sparse-pkg", _new_sparse_pypi_metadata("new-sparse-pkg"))
    mock_osv.set_advisories("pypi", "new-sparse-pkg", "0.1.0", [])

    req = DependencyRequest(ecosystem="pypi", name="new-sparse-pkg", requested_specifier="==0.1.0")
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install new-sparse-pkg==0.1.0",
        package_manager="pip",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "warn", "new sparse package should warn"
    assert res.risky_packages[0].confidence == "high"
    assert "new_package" in res.risky_packages[0].reason_codes
    assert "limited_maintainer_signal" in res.risky_packages[0].reason_codes
    assert "license_metadata_incomplete" in res.risky_packages[0].reason_codes


@pytest.mark.parametrize(
    ("ecosystem", "name", "requested_specifier", "metadata"),
    [
        ("pypi", "pydantic", ">=2", _mature_pypi_metadata_with_recent_latest("pydantic", "2.11.3")),
        ("pypi", "pytest", ">=8", _mature_pypi_metadata_with_recent_latest("pytest", "8.3.5")),
        ("npm", "zod", "^3", _mature_npm_metadata_with_recent_latest("zod", "3.24.3")),
    ],
)
def test_engine_allows_popular_mature_packages_with_recent_latest_release(
    freeze_now,
    caplog,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
    ecosystem,
    name,
    requested_specifier,
    metadata,
):
    """Regression: mature popular packages must not be classified as new packages."""
    caplog.set_level(logging.INFO, logger="services.sca.engine")
    if ecosystem == "npm":
        mock_npm_registry.set_metadata(name, metadata)
    else:
        mock_pypi_registry.set_metadata(name, metadata)
    mock_osv.set_advisories(ecosystem, name, None, [])

    req = DependencyRequest(ecosystem=ecosystem, name=name, requested_specifier=requested_specifier)
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command=f"install {name}",
        package_manager="npm" if ecosystem == "npm" else "pip",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow"
    assert res.risky_packages == []
    assert f"package={name} is_popular_package=True" in caplog.text


def test_engine_blocks_express_typosquat(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """High-confidence typosquats remain block decisions."""
    mock_npm_registry.set_metadata("exprss", _npm_metadata("exprss", ["1.0.0"]))
    mock_osv.set_advisories("npm", "exprss", "1.0.0", [])
    mock_typosquat.set_match("npm", "exprss", TyposquatMatch(target_name="express", similarity=0.95))

    req = DependencyRequest(ecosystem="npm", name="exprss", requested_specifier="1.0.0")
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install exprss@1.0.0",
        package_manager="npm",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "block", "typosquat must block"
    assert res.blocked_packages[0].reason_codes == ["possible_typosquat"]
    assert res.blocked_packages[0].confidence == "high"


def test_engine_blocks_real_vulnerable_exact_version(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """Exact vulnerable versions remain block decisions."""
    versions = ["0.60.0", "0.65.2", "0.115.6"]
    mock_pypi_registry.set_metadata("fastapi", _pypi_metadata("fastapi", versions))
    mock_osv.set_advisories("pypi", "fastapi", "0.60.0", [_high_advisory("fastapi", "0.65.2")])

    req = DependencyRequest(ecosystem="pypi", name="fastapi", requested_specifier="==0.60.0")
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install fastapi==0.60.0",
        package_manager="pip",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "block", "real vulnerable exact version must block"
    assert res.blocked_packages[0].reason_codes == ["known_vulnerability"]
    assert res.blocked_packages[0].confidence == "high"


@pytest.mark.parametrize(
    ("name", "requested_specifier", "fixed_version", "versions"),
    [
        ("fastapi", ">=0.109.0", "0.65.2", ["0.60.0", "0.65.2", "0.109.0", "0.115.6"]),
        ("uvicorn", ">=0.27.0", "0.11.7", ["0.10.0", "0.11.7", "0.27.0", "0.34.0"]),
        ("httpx", ">=0.26.0", "0.23.0", ["0.22.0", "0.23.0", "0.26.0", "0.28.0"]),
        ("fastapi", ">=0.109.0,<1.0", "0.65.2", ["0.60.0", "0.65.2", "0.109.0", "0.115.6"]),
    ],
)
def test_engine_historical_advisory_below_requested_range_allows(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
    name,
    requested_specifier,
    fixed_version,
    versions,
):
    """Regression: historical advisories below the requested range must not block."""
    mock_pypi_registry.set_metadata(name, _pypi_metadata(name, versions))
    mock_osv.set_advisories("pypi", name, None, [_high_advisory(name, fixed_version)])

    req = DependencyRequest(
        ecosystem="pypi",
        name=name,
        requested_specifier=requested_specifier,
        dependency_group="runtime",
        source_file="pyproject.toml",
    )

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command='pip install -e ".[dev]"',
        package_manager="pip",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow", "non-intersecting historical advisory must not block"
    assert res.blocked_packages == [], "safe package must not appear in blocked_packages"
    assert res.risky_packages == [], "mature package must not be warned by default"
    assert res.safer_versions == [], "safe requested ranges must not receive downgrade recommendations"


@pytest.mark.parametrize(
    "requested_specifier",
    ["<0.65.2", ">=0.60,<0.65.2"],
)
def test_engine_requested_range_intersecting_vulnerable_range_blocks(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
    requested_specifier,
):
    """Regression: requested ranges intersecting an OSV affected interval must block."""
    versions = ["0.60.0", "0.64.0", "0.65.2", "0.109.0"]
    mock_pypi_registry.set_metadata("fastapi", _pypi_metadata("fastapi", versions))
    mock_osv.set_advisories("pypi", "fastapi", None, [_high_advisory("fastapi", "0.65.2")])

    req = DependencyRequest(
        ecosystem="pypi",
        name="fastapi",
        requested_specifier=requested_specifier,
        dependency_group="runtime",
        source_file="pyproject.toml",
    )

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command='pip install -e ".[dev]"',
        package_manager="pip",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "block", "intersecting vulnerable range must block"
    assert [pkg.name for pkg in res.blocked_packages] == ["fastapi"]
    assert res.risky_packages == [], "blocked package must not also appear in risky_packages"
    assert res.safer_versions[0].recommended_specifier == "0.65.2"


def test_engine_allow_when_no_advisories_no_typosquat(
    freeze_now, mock_redis, mock_osv, mock_npm_registry, mock_pypi_registry, mock_typosquat
):
    """TC-HP-01: Engine allows clean package and uses sources properly."""
    # Setup mocks for a clean run
    from services.sca.osv_client import OSVAdvisorySet
    from services.sca.registry_clients import PackageRegistryMetadata

    mock_npm_registry.set_metadata(
        "lodash",
        PackageRegistryMetadata(
            exists=True,
            latest_version="4.17.21",
            versions=["4.17.21"],
            release_dates={},
            yanked_versions=set(),
            deprecated=False,
            deprecated_reason=None,
            replacement_name=None,
            maintainer_count=10,
            repository_url="https://...",
            homepage_url="https://...",
            license="MIT",
            source="npm_registry",
            from_cache=False,
        ),
    )
    mock_osv.set_advisories("npm", "lodash", "4.17.21", [])

    req = DependencyRequest(ecosystem="npm", name="lodash", requested_specifier="4.17.21", dependency_group="runtime")

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install",
        package_manager="npm",
        packages=[req],
        project_context=None,
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert res.verdict == "allow"
    assert len(res.blocked_packages) == 0
    assert len(res.risky_packages) == 0
    assert set(res.metadata.data_sources).issuperset({"osv", "npm_registry"})


def test_engine_unsupported_ecosystem_returns_warn(
    freeze_now, mock_redis, mock_osv, mock_npm_registry, mock_pypi_registry, mock_typosquat
):
    """TC-EDGE-06"""
    req = DependencyRequest(ecosystem="unknown", name="foo", requested_specifier="1.0.0", dependency_group="runtime")
    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install",
        package_manager="unknown",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )
    assert res.verdict == "warn"
    assert len(res.risky_packages) == 1
    assert res.risky_packages[0].reason_codes == ["unsupported_ecosystem"]


def test_engine_deterministic_byte_identical_dump_for_same_input(
    freeze_now, mock_redis, mock_osv, mock_npm_registry, mock_pypi_registry, mock_typosquat
):
    """TC-EDGE-10"""
    from services.sca.registry_clients import PackageRegistryMetadata

    mock_npm_registry.set_metadata(
        "lodash",
        PackageRegistryMetadata(
            exists=True,
            latest_version="4.17.21",
            versions=["4.17.21"],
            release_dates={},
            yanked_versions=set(),
            deprecated=False,
            deprecated_reason=None,
            replacement_name=None,
            maintainer_count=10,
            repository_url="https://...",
            homepage_url="https://...",
            license="MIT",
            source="npm_registry",
            from_cache=False,
        ),
    )
    mock_osv.set_advisories("npm", "lodash", "4.17.21", [])

    req = DependencyRequest(ecosystem="npm", name="lodash", requested_specifier="4.17.21")
    kwargs = dict(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm i lodash",
        package_manager="npm",
        packages=[req],
        now=freeze_now,
        redis_client=mock_redis,
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    res1 = verify_dependencies(**kwargs)
    res2 = verify_dependencies(**kwargs)

    assert res1.model_dump_json() == res2.model_dump_json(), (
        "engine output must be byte-identical for identical inputs (determinism contract)"
    )


def test_engine_partial_when_osv_fails_but_registry_succeeds(
    freeze_now, mock_redis, mock_npm_registry, mock_pypi_registry, mock_typosquat
):
    """TC-FAIL-01"""
    from services.sca.errors import SCAOSVSourceError
    from services.sca.registry_clients import PackageRegistryMetadata

    class FailingOSV:
        def query(self, **kwargs):
            raise SCAOSVSourceError("OSV dead")

    mock_npm_registry.set_metadata(
        "lodash",
        PackageRegistryMetadata(
            exists=True,
            latest_version="4.17.21",
            versions=["4.17.21"],
            release_dates={},
            yanked_versions=set(),
            deprecated=False,
            deprecated_reason=None,
            replacement_name=None,
            maintainer_count=10,
            repository_url="https://...",
            homepage_url="https://...",
            license="MIT",
            source="npm_registry",
            from_cache=False,
        ),
    )

    req = DependencyRequest(ecosystem="npm", name="lodash", requested_specifier="4.17.21")

    res = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install",
        package_manager="npm",
        packages=[req],
        project_context=None,
        now=freeze_now,
        redis_client=mock_redis,
        osv=FailingOSV(),
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
    )

    assert "npm_registry" in res.metadata.data_sources, "registry source must remain"
    assert "osv" not in res.metadata.data_sources, "osv source must be omitted"
    assert any(
        f.get("source") == "osv" and f.get("error_class") == "SCAOSVSourceError"
        for f in getattr(res, "_source_failures", [])
    ), "engine must record source failure metadata for OSV"
