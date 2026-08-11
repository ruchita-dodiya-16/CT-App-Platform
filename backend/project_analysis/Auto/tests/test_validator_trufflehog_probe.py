"""Tests for validators/probes/trufflehog_probe.py — TruffleHogProbe.

All tests use a fake/mock SandboxRunner — no real TruffleHog binary is ever
executed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from project_analysis.Auto.validators.probes.base import ProbeContext
from project_analysis.Auto.validators.probes.trufflehog_probe import TruffleHogProbe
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
        command_name="trufflehog",
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        duration_ms=10,
        metadata=metadata or {},
    )


def _secret_finding() -> dict:
    return {"archetype": "runtime_exposure_mismatch", "title": "Hardcoded API Key"}


def _unrelated_finding() -> dict:
    return {"archetype": "business_logic_flaw", "title": "Missing rate limit"}


def _ctx(finding: dict | None = None, source_file: Path | None = None) -> ProbeContext:
    return ProbeContext(
        repo_root=Path.cwd(),
        source_file=source_file,
        finding=finding or _secret_finding(),
    )


# ---------------------------------------------------------------------------
# applies()
# ---------------------------------------------------------------------------


def test_applies_to_hardcoded_secret_archetype() -> None:
    probe = TruffleHogProbe()
    assert probe.applies(_ctx({"archetype": "runtime_exposure_mismatch"})) is True


def test_applies_to_hardcoded_credentials_archetype() -> None:
    probe = TruffleHogProbe()
    assert probe.applies(_ctx({"archetype": "hardcoded_credentials"})) is True


def test_applies_to_secret_in_title() -> None:
    probe = TruffleHogProbe()
    assert probe.applies(_ctx({"title": "Hardcoded Secret in Config", "archetype": "other"})) is True


def test_applies_to_api_key_in_title() -> None:
    probe = TruffleHogProbe()
    assert probe.applies(_ctx({"title": "Exposed API Key", "archetype": "other"})) is True


def test_does_not_apply_to_unrelated_finding() -> None:
    probe = TruffleHogProbe()
    assert probe.applies(_ctx(_unrelated_finding())) is False


def test_does_not_apply_when_finding_is_none() -> None:
    probe = TruffleHogProbe()
    ctx = ProbeContext(repo_root=Path.cwd(), finding=None)
    assert probe.applies(ctx) is False


def test_does_not_apply_when_finding_is_not_dict() -> None:
    probe = TruffleHogProbe()
    ctx = ProbeContext(repo_root=Path.cwd(), finding="some string")
    assert probe.applies(ctx) is False


# ---------------------------------------------------------------------------
# run() — no source file
# ---------------------------------------------------------------------------


def test_no_source_file_returns_unsupported() -> None:
    probe = TruffleHogProbe()
    ctx = ProbeContext(repo_root=Path.cwd(), finding=_secret_finding())
    result = probe.run(ctx, NoopSandboxRunner())
    assert result.status == "unsupported"
    assert result.probe_name == "trufflehog"


# ---------------------------------------------------------------------------
# run() — noop sandbox
# ---------------------------------------------------------------------------


def test_noop_sandbox_returns_skipped(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("API_KEY = 'secret'\n")
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, NoopSandboxRunner())
    assert result.status == "skipped"
    assert result.evidence.get("noop") is True


# ---------------------------------------------------------------------------
# run() — stub sandbox
# ---------------------------------------------------------------------------


def test_dagger_stub_returns_unsupported(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("API_KEY = 'secret'\n")
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, DaggerSandboxStub())
    assert result.status == "unsupported"


# ---------------------------------------------------------------------------
# run() — mocked sandbox: detected secret → failed
# ---------------------------------------------------------------------------


def test_detected_secret_maps_to_failed(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("API_KEY = 'sk-live-xxxx'\n")
    finding_json = json.dumps({"DetectorName": "Generic", "Raw": "sk-live-xxxx"})
    sandbox = FakeSandbox(_result(stdout=finding_json + "\n"))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "failed"
    assert result.severity == "high"
    assert result.evidence.get("findings_count", 0) >= 1


def test_multiple_detected_secrets(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("A = 'x'\nB = 'y'\n")
    line1 = json.dumps({"DetectorName": "A", "Raw": "x"})
    line2 = json.dumps({"DetectorName": "B", "Raw": "y"})
    sandbox = FakeSandbox(_result(stdout=line1 + "\n" + line2 + "\n"))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "failed"
    assert result.evidence["findings_count"] == 2


# ---------------------------------------------------------------------------
# run() — mocked sandbox: no secrets → passed
# ---------------------------------------------------------------------------


def test_no_secret_maps_to_passed(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\nAPI_KEY = os.getenv('API_KEY')\n")
    sandbox = FakeSandbox(_result(stdout=""))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "passed"


# ---------------------------------------------------------------------------
# run() — mocked sandbox: malformed output → error
# ---------------------------------------------------------------------------


def test_malformed_output_maps_to_error(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\n")
    sandbox = FakeSandbox(_result(stdout="this is not JSON at all !!!\n"))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "error"
    assert "malformed" in result.detail.lower()


# ---------------------------------------------------------------------------
# run() — mocked sandbox: timeout → error
# ---------------------------------------------------------------------------


def test_timeout_maps_to_error(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\n")
    sandbox = FakeSandbox(_result(timed_out=True, exit_code=None))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "error"
    assert result.evidence.get("timed_out") is True


# ---------------------------------------------------------------------------
# run() — mocked sandbox: missing binary / non-zero exit with no stdout
# ---------------------------------------------------------------------------


def test_missing_binary_returns_unsupported(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\n")
    sandbox = FakeSandbox(_result(stdout="", stderr="trufflehog: command not found", exit_code=127))
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, sandbox)
    assert result.status == "unsupported"
    assert result.evidence.get("exit_code") == 127


# ---------------------------------------------------------------------------
# run() — sandbox raises exception
# ---------------------------------------------------------------------------


class ExplodingSandbox(SandboxRunner):
    name = "exploding"

    def run(self, command: SandboxCommand) -> SandboxResult:
        raise RuntimeError("sandbox exploded")

    def health(self) -> dict[str, Any]:
        return {}


def test_sandbox_exception_becomes_error_result(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\n")
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    result = probe.run(ctx, ExplodingSandbox())
    assert result.status == "error"
    assert "sandbox" in result.detail.lower() or "exploded" in result.detail.lower()


# ---------------------------------------------------------------------------
# to_dict serialization
# ---------------------------------------------------------------------------


def test_to_dict_has_required_d2t3_fields(tmp_path: Path) -> None:
    f = tmp_path / "auth.py"
    f.write_text("import os\n")
    probe = TruffleHogProbe()
    ctx = _ctx(source_file=f)
    d = probe.run(ctx, NoopSandboxRunner()).to_dict()
    for key in ("probe_name", "status", "severity", "detail", "evidence", "duration_ms"):
        assert key in d, f"missing key for D2-T3: {key}"
