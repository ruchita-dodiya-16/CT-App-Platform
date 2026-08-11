"""pytest configuration for the AutoFix eval harness tests.

Provides shared fixtures:
- ``eval_cases``   — the full golden corpus (10 cases).
- ``eval_config``  — default offline ``EvalRunConfig``.
- ``cases_by_id``  — case lookup dict for assertion helpers.

Also clears the policy loader cache before each test to ensure
deterministic evaluation (same pattern as other Auto tests).
"""

from __future__ import annotations

import pytest

from .harness.contracts import EvalRunConfig
from .harness.corpus import load_eval_cases


@pytest.fixture(autouse=True)
def _clear_policy_cache() -> None:
    """Clear the policy loader cache before each eval test."""
    try:
        from project_analysis.Auto.policy.loader import clear_cache  # noqa: PLC0415

        clear_cache()
    except Exception:  # noqa: BLE001
        pass


@pytest.fixture(scope="session")
def eval_cases():
    """Return the full golden corpus as a list of EvalCase objects."""
    return load_eval_cases()


@pytest.fixture(scope="session")
def cases_by_id(eval_cases):
    """Return a dict mapping case_id → EvalCase."""
    return {c.case_id: c for c in eval_cases}


@pytest.fixture
def eval_config():
    """Return the default offline EvalRunConfig for most tests."""
    return EvalRunConfig(
        enable_llm=False,
        use_fake_llm=True,
        enable_apply=False,
        enable_watchdog=False,
    )
