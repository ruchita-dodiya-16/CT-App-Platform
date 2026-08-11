"""Tests for validators/probes/zap_probe.py — ZAPProbe.

All tests use a fake/mock SandboxRunner — no real ZAP binary is ever executed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from project_analysis.Auto.validators.probes.base import ProbeContext
from project_analysis.Auto.validators.probes.zap_probe import ZAPProbe
from project_analysis.Auto.validators.sandbox import (
    DaggerSandboxStub,
    NoopSandboxRunner,
    SandboxCommand,
    SandboxResult,
    SandboxRunner,
)

# ---------------------------------------------------------------------------
# Fake sandbox helper
# ---------------------------------------------------------------------------


class FakeSandbox(SandboxRunner):
    name = "fake"

    def __init__(self, result: SandboxResult) -> None:
        self._result = result

    def run(self, command: SandboxCommand) -> SandboxResult:
        return self._result

    def health(self) -> dict[str, Any]:
        return {"runner": "fake", "healthy": True}


def _result(
    stdout: str = "",
    stderr: str = "",
    exit_code: int | None = 0,
    timed_out: bool = False,
    metadata: dict[str, Any] | None = None,
) -> SandboxResult:
    return SandboxResult(
        command_name="zap_scan",
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        duration_ms=15,
        metadata=metadata or {},
    )


def _auth_finding() -> dict:
    return {
        "archetype": "authorization_invariant_violation",
        "title": "Missing Authentication on Admin Route",
    }


def _unrelated_finding() -> dict:
    return {"archetype": "sql_injection", "title": "SQL Injection in search"}


def _ctx(
    finding: dict | None = None,
    route_hint: str | None = None,
    entrypoint_hint: str | None = None,
) -> ProbeContext:
    return ProbeContext(
        repo_root=Path.cwd(),
        finding=finding or _auth_finding(),
        route_hint=route_hint,
        entrypoint_hint=entrypoint_hint,
    )


# ---------------------------------------------------------------------------
# applies()
# ---------------------------------------------------------------------------


def test_applies_with_route_hint_and_auth_finding() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    assert probe.applies(ctx) is True


def test_applies_with_entrypoint_hint() -> None:
    probe = ZAPProbe()
    ctx = _ctx(entrypoint_hint="http://localhost:3000/api/v1")
    assert probe.applies(ctx) is True


def test_applies_to_missing_authorization_archetype() -> None:
    probe = ZAPProbe()
    ctx = _ctx(
        finding={"archetype": "missing_authorization"},
        route_hint="http://localhost/api",
    )
    assert probe.applies(ctx) is True


def test_applies_to_auth_keyword_in_title() -> None:
    probe = ZAPProbe()
    ctx = _ctx(
        finding={"title": "Missing Auth Check", "archetype": "other"},
        route_hint="http://localhost/api",
    )
    assert probe.applies(ctx) is True


def test_does_not_apply_without_route_hint() -> None:
    probe = ZAPProbe()
    # Auth finding but no route hint
    ctx = _ctx(finding=_auth_finding(), route_hint=None, entrypoint_hint=None)
    assert probe.applies(ctx) is False


def test_does_not_apply_to_unrelated_finding_with_route() -> None:
    probe = ZAPProbe()
    ctx = _ctx(finding=_unrelated_finding(), route_hint="http://localhost/api")
    assert probe.applies(ctx) is False


def test_does_not_apply_when_finding_is_none() -> None:
    probe = ZAPProbe()
    ctx = ProbeContext(repo_root=Path.cwd(), finding=None, route_hint="http://localhost")
    assert probe.applies(ctx) is False


# ---------------------------------------------------------------------------
# run() — missing route/target
# ---------------------------------------------------------------------------


def test_run_missing_route_returns_skipped() -> None:
    probe = ZAPProbe()
    ctx = ProbeContext(repo_root=Path.cwd(), finding=_auth_finding())
    result = probe.run(ctx, NoopSandboxRunner())
    assert result.status == "skipped"
    assert "route_hint" in result.detail or "entrypoint" in result.detail


# ---------------------------------------------------------------------------
# run() — noop sandbox
# ---------------------------------------------------------------------------


def test_noop_sandbox_returns_skipped() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    result = probe.run(ctx, NoopSandboxRunner())
    assert result.status == "skipped"
    assert result.evidence.get("noop") is True


# ---------------------------------------------------------------------------
# run() — stub sandbox
# ---------------------------------------------------------------------------


def test_dagger_stub_returns_unsupported() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    result = probe.run(ctx, DaggerSandboxStub())
    assert result.status == "unsupported"


# ---------------------------------------------------------------------------
# run() — mocked sandbox: auth bypass alerts → failed
# ---------------------------------------------------------------------------


def test_auth_bypass_alert_maps_to_failed() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    alerts = [{"risk": "High", "name": "Authentication bypass", "description": "No auth required"}]
    payload = json.dumps({"alerts": alerts})
    sandbox = FakeSandbox(_result(stdout=payload))
    result = probe.run(ctx, sandbox)
    assert result.status == "failed"
    assert result.severity == "high"
    assert result.evidence.get("alerts_count", 0) >= 1


def test_medium_alert_maps_to_failed() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/api")
    alerts = [{"risk": "Medium", "name": "X-Frame-Options missing"}]
    payload = json.dumps({"alerts": alerts})
    sandbox = FakeSandbox(_result(stdout=payload))
    result = probe.run(ctx, sandbox)
    assert result.status == "failed"
    assert result.severity == "medium"


# ---------------------------------------------------------------------------
# run() — mocked sandbox: no alerts → passed
# ---------------------------------------------------------------------------


def test_no_alert_maps_to_passed() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    payload = json.dumps({"alerts": []})
    sandbox = FakeSandbox(_result(stdout=payload))
    result = probe.run(ctx, sandbox)
    assert result.status == "passed"


def test_empty_stdout_maps_to_passed() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    sandbox = FakeSandbox(_result(stdout=""))
    result = probe.run(ctx, sandbox)
    assert result.status == "passed"


# ---------------------------------------------------------------------------
# run() — mocked sandbox: malformed output → error
# ---------------------------------------------------------------------------


def test_malformed_json_output_maps_to_error() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    sandbox = FakeSandbox(_result(stdout="not valid json {{{{"))
    result = probe.run(ctx, sandbox)
    assert result.status == "error"
    assert "malformed" in result.detail.lower() or "json" in result.detail.lower()


# ---------------------------------------------------------------------------
# run() — timeout → error
# ---------------------------------------------------------------------------


def test_timeout_maps_to_error() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    sandbox = FakeSandbox(_result(timed_out=True, exit_code=None))
    result = probe.run(ctx, sandbox)
    assert result.status == "error"
    assert result.evidence.get("timed_out") is True


# ---------------------------------------------------------------------------
# run() — missing binary / non-zero exit with no stdout
# ---------------------------------------------------------------------------


def test_missing_binary_returns_unsupported() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    sandbox = FakeSandbox(_result(stdout="", stderr="zap-cli: command not found", exit_code=127))
    result = probe.run(ctx, sandbox)
    assert result.status == "unsupported"


# ---------------------------------------------------------------------------
# run() — sandbox exception
# ---------------------------------------------------------------------------


class ExplodingSandbox(SandboxRunner):
    name = "exploding"

    def run(self, command: SandboxCommand) -> SandboxResult:
        raise OSError("connection refused")

    def health(self) -> dict[str, Any]:
        return {}


def test_sandbox_exception_becomes_error_result() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    result = probe.run(ctx, ExplodingSandbox())
    assert result.status == "error"
    assert "sandbox" in result.detail.lower() or "connection" in result.detail.lower()


# ---------------------------------------------------------------------------
# to_dict serialization
# ---------------------------------------------------------------------------


def test_to_dict_has_required_d2t3_fields() -> None:
    probe = ZAPProbe()
    ctx = _ctx(route_hint="http://localhost:3000/admin")
    d = probe.run(ctx, NoopSandboxRunner()).to_dict()
    for key in ("probe_name", "status", "severity", "detail", "evidence", "duration_ms"):
        assert key in d, f"missing key for D2-T3: {key}"
