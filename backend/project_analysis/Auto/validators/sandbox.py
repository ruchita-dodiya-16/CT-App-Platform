"""Sandbox abstraction for AutoFix exploit-replay probe execution.

Provides a stable typed interface so probes can execute commands without
depending directly on subprocess, Docker, Dagger, or Firecracker.

Default runner in CI: ``NoopSandboxRunner`` — deterministic, no side effects.
"""

from __future__ import annotations

import abc
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Data contracts
# ---------------------------------------------------------------------------


@dataclass
class SandboxCommand:
    """A command request sent to a SandboxRunner."""

    name: str
    argv: list[str]
    cwd: Path | None = None
    env: dict[str, str] = field(default_factory=dict)
    timeout_seconds: int = 30
    input_text: str | None = None


@dataclass
class SandboxResult:
    """The outcome of a SandboxRunner.run() call."""

    command_name: str
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Runner ABC
# ---------------------------------------------------------------------------


class SandboxRunner(abc.ABC):
    """Abstract base for sandbox execution backends.

    Subclasses must be importable even when their backing system (Dagger,
    Firecracker, etc.) is not installed — stubs satisfy this contract by
    returning ``unsupported`` results rather than raising ImportError.
    """

    name: str = ""

    @abc.abstractmethod
    def run(self, command: SandboxCommand) -> SandboxResult:
        """Execute *command* and return a structured result."""

    @abc.abstractmethod
    def health(self) -> dict[str, Any]:
        """Return a health/status dict for diagnostics."""


# ---------------------------------------------------------------------------
# Noop runner (CI / local tests default)
# ---------------------------------------------------------------------------


class NoopSandboxRunner(SandboxRunner):
    """Default CI runner — never executes anything.

    Returns a synthetic successful ``SandboxResult`` with ``noop=True`` in
    metadata.  Probes that inspect ``metadata["noop"]`` should return
    ``status="skipped"`` rather than interpreting the empty output as a
    clean result.
    """

    name = "noop"

    def run(self, command: SandboxCommand) -> SandboxResult:
        return SandboxResult(
            command_name=command.name,
            exit_code=0,
            stdout="",
            stderr="",
            timed_out=False,
            duration_ms=0,
            metadata={"noop": True},
        )

    def health(self) -> dict[str, Any]:
        return {"runner": "noop", "healthy": True}


# ---------------------------------------------------------------------------
# Local subprocess runner (opt-in only, never the default)
# ---------------------------------------------------------------------------


def _decode_output(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


class LocalSubprocessSandboxRunner(SandboxRunner):
    """Execute commands as local subprocesses.

    WARNING: This runner executes real commands on the host machine.  It must
    only be enabled via ``AUTOFIX_SANDBOX_RUNNER=local``; it is never the
    default.  Use ``NoopSandboxRunner`` for all CI and unit-test contexts.
    """

    name = "local"

    def run(self, command: SandboxCommand) -> SandboxResult:
        import os as _os

        start = time.monotonic()
        merged_env: dict[str, str] | None = {**_os.environ, **command.env} if command.env else None
        try:
            proc = subprocess.run(
                command.argv,
                cwd=str(command.cwd) if command.cwd else None,
                env=merged_env,
                input=command.input_text,
                capture_output=True,
                text=True,
                timeout=command.timeout_seconds,
            )
            duration_ms = int((time.monotonic() - start) * 1000)
            return SandboxResult(
                command_name=command.name,
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                timed_out=False,
                duration_ms=duration_ms,
                metadata={"runner": "local"},
            )
        except subprocess.TimeoutExpired as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            return SandboxResult(
                command_name=command.name,
                exit_code=None,
                stdout=_decode_output(exc.stdout),
                stderr=_decode_output(exc.stderr),
                timed_out=True,
                duration_ms=duration_ms,
                metadata={"runner": "local", "timeout": command.timeout_seconds},
            )
        except FileNotFoundError as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            return SandboxResult(
                command_name=command.name,
                exit_code=None,
                stdout="",
                stderr=f"Command not found: {exc}",
                timed_out=False,
                duration_ms=duration_ms,
                metadata={"runner": "local", "error": "file_not_found", "detail": str(exc)},
            )
        except PermissionError as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            return SandboxResult(
                command_name=command.name,
                exit_code=None,
                stdout="",
                stderr=f"Permission denied: {exc}",
                timed_out=False,
                duration_ms=duration_ms,
                metadata={"runner": "local", "error": "permission_denied", "detail": str(exc)},
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            return SandboxResult(
                command_name=command.name,
                exit_code=None,
                stdout="",
                stderr=str(exc),
                timed_out=False,
                duration_ms=duration_ms,
                metadata={"runner": "local", "error": type(exc).__name__, "detail": str(exc)},
            )

    def health(self) -> dict[str, Any]:
        return {"runner": "local", "healthy": True}


# ---------------------------------------------------------------------------
# Stubs for Dagger and Firecracker (importable without their SDKs)
# ---------------------------------------------------------------------------


class DaggerSandboxStub(SandboxRunner):
    """Stub for a future Dagger-backed sandbox.

    This class is importable even when the ``dagger`` SDK is not installed.
    Activate for staging via ``AUTOFIX_SANDBOX_RUNNER=dagger_stub``.
    Returns ``unsupported`` results until a real Dagger implementation is
    wired in (planned for a later milestone).
    """

    name = "dagger_stub"

    def run(self, command: SandboxCommand) -> SandboxResult:
        return SandboxResult(
            command_name=command.name,
            exit_code=None,
            stdout="",
            stderr="DaggerSandboxStub: not configured for production use",
            timed_out=False,
            duration_ms=0,
            metadata={"runner": "dagger_stub", "unsupported": True},
        )

    def health(self) -> dict[str, Any]:
        return {"runner": "dagger_stub", "healthy": False, "reason": "stub_only"}


class FirecrackerSandboxStub(SandboxRunner):
    """Stub for a future Firecracker microVM sandbox.

    Importable without the Firecracker binary or its Python bindings.
    Activate via ``AUTOFIX_SANDBOX_RUNNER=firecracker_stub``.
    """

    name = "firecracker_stub"

    def run(self, command: SandboxCommand) -> SandboxResult:
        return SandboxResult(
            command_name=command.name,
            exit_code=None,
            stdout="",
            stderr="FirecrackerSandboxStub: not configured for production use",
            timed_out=False,
            duration_ms=0,
            metadata={"runner": "firecracker_stub", "unsupported": True},
        )

    def health(self) -> dict[str, Any]:
        return {"runner": "firecracker_stub", "healthy": False, "reason": "stub_only"}


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

_RUNNER_REGISTRY: dict[str, type[SandboxRunner]] = {
    "noop": NoopSandboxRunner,
    "local": LocalSubprocessSandboxRunner,
    "dagger_stub": DaggerSandboxStub,
    "firecracker_stub": FirecrackerSandboxStub,
}


def get_sandbox_runner(name: str) -> SandboxRunner:
    """Return a new SandboxRunner instance for *name*.

    Raises ``ValueError`` for unknown names.  Call sites should catch this
    and fall back to ``NoopSandboxRunner`` if appropriate.
    """
    cls = _RUNNER_REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"Unknown sandbox runner name: {name!r}. Allowed: {sorted(_RUNNER_REGISTRY)}")
    return cls()
