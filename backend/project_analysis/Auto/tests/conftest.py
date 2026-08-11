"""Shared pytest configuration for the AutoFix E2E test suite.

Provides:
- autouse fixture to clear policy/LLM caches between tests
- autouse fixture to reset AutoFix env to a safe offline baseline
- Marker documentation for e2e, no_network, slow, security
"""

from __future__ import annotations

import os
import pytest


# ---------------------------------------------------------------------------
# Marker declarations (prevents --strict-markers from rejecting e2e/no_network)
# ---------------------------------------------------------------------------

def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "e2e: End-to-end AutoFix flow tests (offline fakes)")
    config.addinivalue_line("markers", "no_network: Tests that must not perform network I/O")
    config.addinivalue_line("markers", "security: Security and adversarial input tests")


# ---------------------------------------------------------------------------
# Autouse: safe offline env defaults
# ---------------------------------------------------------------------------

_OFFLINE_ENV_DEFAULTS: dict[str, str] = {
    "AUTOFIX_LLM_ENABLED": "0",
    "AUTOFIX_EXPLOIT_REPLAY_ENABLED": "0",
    "AUTOFIX_ENABLE_WATCHDOG": "0",
    "AUTOFIX_DRY_RUN": "0",  # individual tests override as needed
    "AUTOFIX_ENABLE_EVIDENCE": "0",
}


@pytest.fixture(autouse=True)
def _safe_offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure all AutoFix tests run in a network-free, deterministic environment."""
    for key, value in _OFFLINE_ENV_DEFAULTS.items():
        monkeypatch.setenv(key, value)


# ---------------------------------------------------------------------------
# Autouse: policy / config cache reset
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _clear_policy_cache() -> None:
    """Clear the policy loader's module-level cache before each test."""
    try:
        from project_analysis.Auto.policy.loader import _CACHE  # type: ignore[attr-defined]
        _CACHE.clear()
    except (ImportError, AttributeError):
        pass
    try:
        from project_analysis.Auto.policy import loader as _loader
        if hasattr(_loader, "_POLICY_CACHE"):
            _loader._POLICY_CACHE.clear()  # type: ignore[attr-defined]
        if hasattr(_loader, "_policy_cache"):
            _loader._policy_cache.clear()  # type: ignore[attr-defined]
    except ImportError:
        pass


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def e2e_verified_findings() -> list[dict]:
    """Return a minimal, schema-valid list of two verified findings."""
    from project_analysis.Auto.tests.e2e_helpers import load_validated_threat_model
    model = load_validated_threat_model()
    return model.get("findings") or []


@pytest.fixture()
def fake_github_client():
    """Return a fresh FakeGitHubClient for each test."""
    from project_analysis.Auto.tests.e2e_fakes.fake_github import FakeGitHubClient
    return FakeGitHubClient()


@pytest.fixture()
def capturing_plugin():
    """Return a fresh CapturingChatPlugin for each test."""
    from project_analysis.Auto.tests.e2e_fakes.fake_slack import CapturingChatPlugin
    return CapturingChatPlugin()
