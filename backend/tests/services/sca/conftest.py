from __future__ import annotations

from datetime import datetime, timezone

import pytest

from services.sca.osv_client import OSVAdvisorySet
from services.sca.registry_clients import PackageRegistryMetadata


@pytest.fixture
def freeze_now(monkeypatch):
    fixed = datetime(2026, 4, 20, 12, 0, 0, tzinfo=timezone.utc)

    def _frozen_now():
        return fixed

    monkeypatch.setattr("services.sca.engine._utcnow", _frozen_now)
    return _frozen_now


class InMemoryRedis:
    def __init__(self):
        self.values: dict[str, str] = {}
        self.expiry: dict[str, int] = {}

    def get(self, key: str):
        return self.values.get(key)

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if nx and key in self.values:
            return False
        self.values[key] = value
        if ex is not None:
            self.expiry[key] = ex
        return True

    def setex(self, key: str, time: int, value: str):
        self.values[key] = value
        self.expiry[key] = time
        return True


@pytest.fixture
def mock_redis():
    return InMemoryRedis()


class FakeOSVClient:
    def __init__(self):
        self.advisories: dict[tuple[str, str, str | None], list] = {}
        self.calls: list[dict] = []

    def set_advisories(self, ecosystem: str, name: str, version: str | None, advisories: list):
        self.advisories[(ecosystem, name, version)] = advisories

    def query(self, *, ecosystem: str, name: str, version: str | None):
        self.calls.append({"ecosystem": ecosystem, "name": name, "version": version})
        return OSVAdvisorySet(
            advisories=self.advisories.get((ecosystem, name, version), []),
            from_cache=False,
        )


@pytest.fixture
def mock_osv():
    return FakeOSVClient()


class FakeRegistryClient:
    def __init__(self, source: str):
        self.source = source
        self.metadata: dict[str, PackageRegistryMetadata | None] = {}
        self.calls: list[str] = []

    def set_metadata(self, name: str, metadata: PackageRegistryMetadata | None):
        self.metadata[name] = metadata

    def get_package_metadata(self, name: str):
        self.calls.append(name)
        return self.metadata.get(name)


@pytest.fixture
def mock_npm_registry():
    return FakeRegistryClient("npm_registry")


@pytest.fixture
def mock_pypi_registry():
    return FakeRegistryClient("pypi_registry")


class FakeTyposquatDetector:
    def __init__(self):
        self.matches: dict[tuple[str, str], object | None] = {}
        self.calls: list[dict] = []

    def set_match(self, ecosystem: str, name: str, match):
        self.matches[(ecosystem, name)] = match

    def detect(self, *, ecosystem: str, name: str):
        self.calls.append({"ecosystem": ecosystem, "name": name})
        return self.matches.get((ecosystem, name))


@pytest.fixture
def mock_typosquat():
    return FakeTyposquatDetector()


@pytest.fixture
def popular_packages_fixture():
    return {
        "npm": ["lodash", "react", "express", "axios", "typescript"],
        "pypi": ["requests", "numpy", "pandas", "django", "fastapi"],
    }
