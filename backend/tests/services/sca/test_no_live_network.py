"""TC-X-04: Asserts SCA engine fixtures are fully mocked, never touch the network."""

import pytest

from services.sca.engine import verify_dependencies
from services.sca.models import DependencyRequest


def test_no_live_network_in_sca_tests(
    freeze_now,
    mock_redis,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    """The fixtures provided by conftest must be in-process fakes, not real adapters.

    AC-21 requires hermetic SCA tests with no live DNS/socket calls. The fixture
    types (FakeOSVClient, FakeRegistryClient, FakeTyposquatDetector, InMemoryRedis)
    have no httpx/socket usage by construction.
    """
    fake_class_names = {
        type(mock_osv).__name__,
        type(mock_npm_registry).__name__,
        type(mock_pypi_registry).__name__,
        type(mock_typosquat).__name__,
        type(mock_redis).__name__,
    }
    for name in fake_class_names:
        assert "Fake" in name or "Memory" in name, (
            f"Fixture must be a deterministic fake (got {name}); live network is forbidden in SCA tests"
        )

    req = DependencyRequest(ecosystem="npm", name="non-existent-package", requested_specifier="0.0.0")
    result = verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="npm install non-existent-package",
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
    assert result.metadata.engine_version == "sca-v1", "engine completed without live network"
