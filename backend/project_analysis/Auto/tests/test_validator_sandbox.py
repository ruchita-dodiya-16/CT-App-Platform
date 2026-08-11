"""Tests for validators/sandbox.py — SandboxRunner implementations."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.validators.sandbox import (
    DaggerSandboxStub,
    FirecrackerSandboxStub,
    LocalSubprocessSandboxRunner,
    NoopSandboxRunner,
    SandboxCommand,
    SandboxResult,
    SandboxRunner,
    get_sandbox_runner,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _cmd(name: str = "test", argv: list[str] | None = None) -> SandboxCommand:
    return SandboxCommand(
        name=name,
        argv=argv or ["echo", "hello"],
        timeout_seconds=5,
    )


# ---------------------------------------------------------------------------
# NoopSandboxRunner
# ---------------------------------------------------------------------------


def test_noop_runner_returns_structured_result() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd())
    assert isinstance(result, SandboxResult)


def test_noop_runner_exit_code_zero() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd())
    assert result.exit_code == 0


def test_noop_runner_stdout_stderr_empty() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd())
    assert result.stdout == ""
    assert result.stderr == ""


def test_noop_runner_not_timed_out() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd())
    assert result.timed_out is False


def test_noop_runner_metadata_shows_noop_true() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd())
    assert result.metadata.get("noop") is True


def test_noop_runner_is_deterministic() -> None:
    runner = NoopSandboxRunner()
    r1 = runner.run(_cmd("a"))
    r2 = runner.run(_cmd("a"))
    assert r1.exit_code == r2.exit_code
    assert r1.stdout == r2.stdout
    assert r1.stderr == r2.stderr
    assert r1.timed_out == r2.timed_out


def test_noop_runner_command_name_preserved() -> None:
    runner = NoopSandboxRunner()
    result = runner.run(_cmd("my_command"))
    assert result.command_name == "my_command"


def test_noop_runner_health() -> None:
    runner = NoopSandboxRunner()
    h = runner.health()
    assert h["runner"] == "noop"
    assert h["healthy"] is True


def test_noop_runner_is_not_local_runner() -> None:
    noop = NoopSandboxRunner()
    local = LocalSubprocessSandboxRunner()
    assert type(noop) is not type(local)
    assert noop.name == "noop"
    assert local.name == "local"


# ---------------------------------------------------------------------------
# get_sandbox_runner factory
# ---------------------------------------------------------------------------


def test_get_sandbox_runner_noop() -> None:
    runner = get_sandbox_runner("noop")
    assert isinstance(runner, NoopSandboxRunner)


def test_get_sandbox_runner_local() -> None:
    runner = get_sandbox_runner("local")
    assert isinstance(runner, LocalSubprocessSandboxRunner)


def test_get_sandbox_runner_dagger_stub() -> None:
    runner = get_sandbox_runner("dagger_stub")
    assert isinstance(runner, DaggerSandboxStub)


def test_get_sandbox_runner_firecracker_stub() -> None:
    runner = get_sandbox_runner("firecracker_stub")
    assert isinstance(runner, FirecrackerSandboxStub)


def test_get_sandbox_runner_unknown_raises() -> None:
    with pytest.raises(ValueError, match="Unknown sandbox runner"):
        get_sandbox_runner("unknown_xyz")


# ---------------------------------------------------------------------------
# LocalSubprocessSandboxRunner — monkeypatched (no real execution)
# ---------------------------------------------------------------------------


def _make_completed_process(stdout: str, stderr: str, returncode: int) -> MagicMock:
    mock = MagicMock(spec=subprocess.CompletedProcess)
    mock.stdout = stdout
    mock.stderr = stderr
    mock.returncode = returncode
    return mock


def test_local_runner_captures_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_result = _make_completed_process("hello output", "", 0)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: mock_result)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.stdout == "hello output"
    assert result.exit_code == 0
    assert result.timed_out is False


def test_local_runner_captures_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_result = _make_completed_process("", "some error", 1)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: mock_result)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.stderr == "some error"
    assert result.exit_code == 1


def test_local_runner_timeout_produces_timed_out_true(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd=["echo"], timeout=5, output=None, stderr=None)

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.timed_out is True
    assert result.exit_code is None


def test_local_runner_timeout_preserves_partial_output(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd=["echo"], timeout=5, output=b"partial", stderr=b"err")

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.timed_out is True
    assert "partial" in result.stdout


def test_local_runner_file_not_found_returns_structured_result(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("no such file: trufflehog")

    monkeypatch.setattr(subprocess, "run", _raise)
    runner = LocalSubprocessSandboxRunner()
    fake_target = tmp_path / "f.py"
    fake_target.write_text("# stub\n", encoding="utf-8")
    result = runner.run(_cmd("trufflehog", ["trufflehog", "filesystem", str(fake_target)]))
    assert result.exit_code is None
    assert result.timed_out is False
    assert "not found" in result.stderr.lower() or "no such file" in result.stderr.lower()


def test_local_runner_permission_error_returns_structured_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise PermissionError("permission denied")

    monkeypatch.setattr(subprocess, "run", _raise)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.exit_code is None
    assert "permission" in result.stderr.lower() or "permission" in result.metadata.get("error", "")


def test_local_runner_generic_exception_returns_structured_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(*args: object, **kwargs: object) -> None:
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(subprocess, "run", _raise)
    runner = LocalSubprocessSandboxRunner()
    result = runner.run(_cmd())
    assert result.exit_code is None
    assert result.timed_out is False
    assert "unexpected failure" in result.stderr or "RuntimeError" in result.metadata.get("error", "")


def test_local_runner_is_not_default() -> None:
    # The default sandbox runner (by name) must be noop, not local
    # Without any env override, should be noop
    import os

    from project_analysis.Auto.validators.config import get_sandbox_runner_name

    original = os.environ.pop("AUTOFIX_SANDBOX_RUNNER", None)
    try:
        name = get_sandbox_runner_name()
        assert name == "noop"
    finally:
        if original is not None:
            os.environ["AUTOFIX_SANDBOX_RUNNER"] = original


def test_local_runner_health() -> None:
    runner = LocalSubprocessSandboxRunner()
    h = runner.health()
    assert h["runner"] == "local"
    assert h["healthy"] is True


# ---------------------------------------------------------------------------
# DaggerSandboxStub
# ---------------------------------------------------------------------------


def test_dagger_stub_imports_without_dagger_installed() -> None:
    # The import itself is the test — DaggerSandboxStub must be importable
    from project_analysis.Auto.validators.sandbox import DaggerSandboxStub as DS

    assert DS is not None


def test_dagger_stub_returns_unsupported_metadata() -> None:
    stub = DaggerSandboxStub()
    result = stub.run(_cmd())
    assert result.metadata.get("unsupported") is True


def test_dagger_stub_exit_code_none() -> None:
    stub = DaggerSandboxStub()
    result = stub.run(_cmd())
    assert result.exit_code is None


def test_dagger_stub_health_not_healthy() -> None:
    stub = DaggerSandboxStub()
    h = stub.health()
    assert h["healthy"] is False
    assert "stub" in h.get("reason", "")


def test_dagger_stub_does_not_raise() -> None:
    stub = DaggerSandboxStub()
    result = stub.run(_cmd("anything", ["anything", "--flag"]))
    assert isinstance(result, SandboxResult)


# ---------------------------------------------------------------------------
# FirecrackerSandboxStub
# ---------------------------------------------------------------------------


def test_firecracker_stub_imports_without_firecracker_installed() -> None:
    from project_analysis.Auto.validators.sandbox import FirecrackerSandboxStub as FS

    assert FS is not None


def test_firecracker_stub_returns_unsupported_metadata() -> None:
    stub = FirecrackerSandboxStub()
    result = stub.run(_cmd())
    assert result.metadata.get("unsupported") is True


def test_firecracker_stub_exit_code_none() -> None:
    stub = FirecrackerSandboxStub()
    result = stub.run(_cmd())
    assert result.exit_code is None


def test_firecracker_stub_health_not_healthy() -> None:
    stub = FirecrackerSandboxStub()
    h = stub.health()
    assert h["healthy"] is False


def test_firecracker_stub_does_not_raise() -> None:
    stub = FirecrackerSandboxStub()
    result = stub.run(_cmd("fc_cmd", ["fc_cmd", "--microvm"]))
    assert isinstance(result, SandboxResult)


# ---------------------------------------------------------------------------
# SandboxRunner ABC
# ---------------------------------------------------------------------------


def test_sandbox_runner_is_abstract() -> None:
    with pytest.raises(TypeError):
        SandboxRunner()  # type: ignore[abstract]


def test_sandbox_runner_subclass_must_implement_run_and_health() -> None:
    class Incomplete(SandboxRunner):
        name = "incomplete"

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


# ---------------------------------------------------------------------------
# Windows / POSIX path handling
# ---------------------------------------------------------------------------


def test_sandbox_command_with_windows_path() -> None:
    cmd = SandboxCommand(
        name="test",
        argv=["trufflehog", r"C:\Users\user\repo\auth.py"],
        cwd=Path(r"C:\Users\user\repo"),
        timeout_seconds=10,
    )
    assert cmd.cwd == Path(r"C:\Users\user\repo")


def test_sandbox_command_with_posix_path() -> None:
    cmd = SandboxCommand(
        name="test",
        argv=["trufflehog", "/home/user/repo/auth.py"],
        cwd=Path("/home/user/repo"),
        timeout_seconds=10,
    )
    # Path equality is platform-independent; str() differs on Windows vs POSIX
    assert cmd.cwd == Path("/home/user/repo")
