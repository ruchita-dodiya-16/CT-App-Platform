"""Shared pytest fixtures for the Brain test suite.

Two modes:
  * default: unit tests use pure-Python stubs, no infra
  * `--integration`: spins up testcontainers for Neo4j + Redpanda + Redis
    OR re-uses an already-running `docker compose -f docker-compose.brain.yml`
    stack when env var BRAIN_USE_RUNNING_STACK=1 is set.

Add `pytest -m integration` (or `-m e2e`/`-m security`) to filter.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest


@pytest.fixture(scope="session")
def brain_api_url() -> str:
    return os.environ.get("BRAIN_API_URL", "http://localhost:8000").rstrip("/")


@pytest.fixture(scope="session")
def brain_assembler_url() -> str:
    return os.environ.get("BRAIN_ASSEMBLER_URL", "http://localhost:8001").rstrip("/")


@pytest.fixture
def org_a_jwt() -> str:
    return os.environ.get("BRAIN_TEST_ORG_A_JWT", "test-jwt-org-a")


@pytest.fixture
def org_b_jwt() -> str:
    return os.environ.get("BRAIN_TEST_ORG_B_JWT", "test-jwt-org-b")


@pytest.fixture
async def http_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        yield client


@pytest.fixture
def fixture_atom_pr_open() -> dict[str, Any]:
    from brain.tests.fixtures.atoms_factory import sample_pr_open

    return sample_pr_open()


@pytest.fixture
def fixture_secure_intent_event() -> dict[str, Any]:
    from brain.tests.fixtures.atoms_factory import sample_secure_intent

    return sample_secure_intent()
