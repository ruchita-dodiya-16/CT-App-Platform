"""Tests for validators/probes/noop_probe.py — NoopProbe."""

from __future__ import annotations

from pathlib import Path

from project_analysis.Auto.validators.probes.base import ProbeContext, ProbeResult
from project_analysis.Auto.validators.probes.noop_probe import NoopProbe
from project_analysis.Auto.validators.sandbox import NoopSandboxRunner


def _ctx(repo_root: Path | None = None) -> ProbeContext:
    return ProbeContext(repo_root=repo_root or Path.cwd())


def test_noop_probe_name() -> None:
    assert NoopProbe().name == "noop"


def test_noop_probe_applies_returns_true() -> None:
    probe = NoopProbe()
    assert probe.applies(_ctx()) is True


def test_noop_probe_applies_to_any_context() -> None:
    probe = NoopProbe()
    ctx_with_finding = ProbeContext(
        repo_root=Path.cwd(),
        finding={"archetype": "anything"},
    )
    assert probe.applies(ctx_with_finding) is True


def test_noop_probe_run_returns_probe_result() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert isinstance(result, ProbeResult)


def test_noop_probe_run_status_is_skipped() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert result.status == "skipped"


def test_noop_probe_run_severity_is_none() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert result.severity is None


def test_noop_probe_run_duration_ms_is_zero() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert result.duration_ms == 0


def test_noop_probe_run_is_deterministic() -> None:
    probe = NoopProbe()
    r1 = probe.run(_ctx(), NoopSandboxRunner())
    r2 = probe.run(_ctx(), NoopSandboxRunner())
    assert r1.status == r2.status
    assert r1.detail == r2.detail
    assert r1.evidence == r2.evidence


def test_noop_probe_evidence_contains_noop_true() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert result.evidence.get("noop") is True


def test_noop_probe_to_dict_has_all_keys() -> None:
    probe = NoopProbe()
    d = probe.run(_ctx(), NoopSandboxRunner()).to_dict()
    for key in ("probe_name", "status", "severity", "detail", "evidence", "duration_ms"):
        assert key in d, f"missing key: {key}"


def test_noop_probe_no_subprocess_called() -> None:
    """NoopProbe must never invoke subprocess — verify by running it without monkeypatching."""
    import subprocess as _subprocess

    original_run = _subprocess.run
    called = []
    _subprocess.run = lambda *a, **kw: called.append(a) or None  # type: ignore[assignment]
    try:
        NoopProbe().run(_ctx(), NoopSandboxRunner())
    finally:
        _subprocess.run = original_run  # type: ignore[assignment]
    assert not called, "NoopProbe should not call subprocess.run"


def test_noop_probe_probe_name_in_result() -> None:
    probe = NoopProbe()
    result = probe.run(_ctx(), NoopSandboxRunner())
    assert result.probe_name == "noop"
