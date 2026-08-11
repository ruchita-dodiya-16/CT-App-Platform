"""Spec §9.1 — verify_only=True must produce no side effects.

Asserts:
* ``verify_dependencies(..., verify_only=True, source_files=...)`` returns
  the same deterministic fields as ``verify_only=False``.
* ``services.sca._metrics.emit_metric`` is not called when
  ``verify_only=True``.
* In-memory Redis fake receives no ``set`` calls from the EPSS client in
  verify-only mode.
"""

from __future__ import annotations

import pytest

import services.sca._metrics as _metrics_module
import services.sca.engine as engine_module
from services.sca.engine import verify_dependencies
from services.sca.exploitability import DefaultExploitabilityClient
from services.sca.models import DependencyRequest


@pytest.fixture
def v3_flags(monkeypatch):
    monkeypatch.setenv("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", "true")
    monkeypatch.setenv("MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED", "true")
    monkeypatch.setenv("MCP_SECURITY_SCA_REACHABILITY_ENABLED", "true")


class _RecordingRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.set_calls: list[tuple[str, str]] = []

    def get(self, key: str):
        return self.values.get(key)

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        del nx, ex
        self.set_calls.append((key, value))
        self.values[key] = value
        return True


def _packages():
    return [DependencyRequest(ecosystem="pypi", name="leftpad", requested_specifier="==1.0.0")]


def _source_files():
    return {"app.py": "import leftpad\nleftpad.run()\n"}


def _strip_metadata_for_compare(result):
    payload = result.model_dump()
    payload["metadata"].pop("checked_at", None)
    return payload


def test_emit_metric_not_called_in_verify_only(
    monkeypatch,
    v3_flags,
    freeze_now,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("leftpad", None)
    calls: list[tuple[str, float, dict]] = []

    def _recording_emit(name: str, value: float = 1.0, labels=None):
        calls.append((name, value, dict(labels or {})))

    monkeypatch.setattr(_metrics_module, "emit_metric", _recording_emit)
    monkeypatch.setattr(engine_module, "emit_metric", _recording_emit)

    verify_dependencies(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install leftpad==1.0.0",
        package_manager="pip",
        packages=_packages(),
        now=freeze_now,
        redis_client=_RecordingRedis(),
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        verify_only=True,
        source_files=_source_files(),
    )

    assert calls == [], f"verify_only=True must not emit metrics; got {calls!r}"


def test_verify_only_redis_receives_no_set_from_epss(monkeypatch):
    """Verify-only EPSS lookup must never write to Redis on cache miss."""
    redis = _RecordingRedis()

    class _NoNetSession:
        def get(self, *args, **kwargs):  # pragma: no cover - must not be called
            raise AssertionError("verify_only=True must not perform HTTP fetch")

        def close(self):
            return None

    client = DefaultExploitabilityClient(http_session=_NoNetSession())
    result = client.lookup(
        advisory_id="GHSA-x",
        aliases=["CVE-2024-99999"],
        redis_client=redis,
        verify_only=True,
    )

    assert redis.set_calls == [], f"verify_only=True must not write Redis cache entries; got {redis.set_calls!r}"
    assert result.signal.level == "unknown", "no network + no cache => level=unknown"


def test_verify_only_returns_same_deterministic_fields_as_normal(
    v3_flags,
    freeze_now,
    mock_osv,
    mock_npm_registry,
    mock_pypi_registry,
    mock_typosquat,
):
    mock_pypi_registry.set_metadata("leftpad", None)
    common = dict(
        org_id=1,
        user_id=None,
        source="mcp",
        install_command="pip install leftpad==1.0.0",
        package_manager="pip",
        packages=_packages(),
        now=freeze_now,
        redis_client=_RecordingRedis(),
        osv=mock_osv,
        npm=mock_npm_registry,
        pypi=mock_pypi_registry,
        typosquat=mock_typosquat,
        source_files=_source_files(),
    )

    a = verify_dependencies(verify_only=True, **common)
    b = verify_dependencies(verify_only=False, **common)

    assert _strip_metadata_for_compare(a) == _strip_metadata_for_compare(b), (
        "verify_only must not change the deterministic result shape"
    )
