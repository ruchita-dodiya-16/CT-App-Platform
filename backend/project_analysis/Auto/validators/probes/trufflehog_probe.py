"""TruffleHogProbe — hardcoded-secret exploit-replay probe.

Runs ``trufflehog filesystem <file> --json --no-update`` via the configured
``SandboxRunner``.  No real TruffleHog binary is required in CI — the
``NoopSandboxRunner`` will cause this probe to return ``status="skipped"``
without executing anything.

Applicability heuristics
-------------------------
Applies when the finding archetype or title suggests a hardcoded-credential
class of finding.  Conservative: returns ``unsupported`` when the required
file path is absent rather than failing with an error.
"""

from __future__ import annotations

import json
import time
from typing import Any

from project_analysis.Auto.validators.probes.base import ExploitProbe, ProbeContext, ProbeResult
from project_analysis.Auto.validators.sandbox import SandboxCommand, SandboxRunner

_APPLIES_ARCHETYPES: frozenset[str] = frozenset(
    {
        "runtime_exposure_mismatch",
        "hardcoded_credentials",
        "secret_exposure",
        "credential_exposure",
    }
)
_APPLIES_TITLE_KEYWORDS: tuple[str, ...] = (
    "hardcoded",
    "secret",
    "api_key",
    "api key",
    "credential",
    "password",
    "token",
    "private key",
)


class TruffleHogProbe(ExploitProbe):
    """Probe that uses TruffleHog to verify hardcoded secrets were removed."""

    @property
    def name(self) -> str:
        return "trufflehog"

    def applies(self, context: ProbeContext) -> bool:
        finding = context.finding
        if not isinstance(finding, dict):
            return False
        archetype = str(finding.get("archetype") or "").lower()
        if archetype in _APPLIES_ARCHETYPES:
            return True
        title = str(finding.get("title") or "").lower()
        return any(kw in title for kw in _APPLIES_TITLE_KEYWORDS)

    def run(self, context: ProbeContext, sandbox: SandboxRunner) -> ProbeResult:
        start = time.monotonic()
        target = context.patched_file or context.source_file
        if target is None:
            return ProbeResult(
                probe_name=self.name,
                status="unsupported",
                severity=None,
                detail="TruffleHogProbe: no source_file or patched_file in ProbeContext",
                evidence={},
                duration_ms=0,
            )

        cmd = SandboxCommand(
            name="trufflehog",
            argv=["trufflehog", "filesystem", str(target), "--json", "--no-update"],
            cwd=context.repo_root,
            timeout_seconds=30,
        )

        try:
            result = sandbox.run(cmd)
        except Exception as exc:
            return ProbeResult(
                probe_name=self.name,
                status="error",
                severity=None,
                detail=f"TruffleHogProbe: sandbox raised an exception: {exc}",
                evidence={"exception": type(exc).__name__, "detail": str(exc)},
                duration_ms=int((time.monotonic() - start) * 1000),
            )

        duration_ms = result.duration_ms if result.duration_ms > 0 else int((time.monotonic() - start) * 1000)

        if result.timed_out:
            return ProbeResult(
                probe_name=self.name,
                status="error",
                severity=None,
                detail="TruffleHogProbe: execution timed out",
                evidence={"timed_out": True, "timeout_seconds": cmd.timeout_seconds},
                duration_ms=duration_ms,
            )

        # Noop sandbox: no real execution happened
        if result.metadata.get("noop"):
            return ProbeResult(
                probe_name=self.name,
                status="skipped",
                severity=None,
                detail="TruffleHogProbe: noop sandbox active — no real scan performed",
                evidence={"noop": True},
                duration_ms=duration_ms,
            )

        # Stub sandbox: not configured for production
        if result.metadata.get("unsupported"):
            return ProbeResult(
                probe_name=self.name,
                status="unsupported",
                severity=None,
                detail="TruffleHogProbe: sandbox stub not configured for production use",
                evidence=dict(result.metadata),
                duration_ms=duration_ms,
            )

        # Non-zero exit with no stdout likely means binary is missing or failed to start
        if result.exit_code not in (None, 0) and not result.stdout.strip():
            return ProbeResult(
                probe_name=self.name,
                status="unsupported",
                severity=None,
                detail=(
                    f"TruffleHogProbe: binary may be missing or failed (exit={result.exit_code}): {result.stderr[:200]}"
                ),
                evidence={"exit_code": result.exit_code, "stderr": result.stderr[:500]},
                duration_ms=duration_ms,
            )

        return _parse_trufflehog_output(
            stdout=result.stdout,
            stderr=result.stderr,
            duration_ms=duration_ms,
            probe_name=self.name,
        )


def _parse_trufflehog_output(stdout: str, stderr: str, duration_ms: int, probe_name: str) -> ProbeResult:
    """Parse TruffleHog JSON-lines output into a ProbeResult."""
    if not stdout.strip():
        return ProbeResult(
            probe_name=probe_name,
            status="passed",
            severity=None,
            detail="TruffleHogProbe: no secrets detected in patched file",
            evidence={},
            duration_ms=duration_ms,
        )

    findings: list[Any] = []
    non_json_lines: list[str] = []
    for line in stdout.strip().splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            findings.append(json.loads(stripped))
        except json.JSONDecodeError:
            non_json_lines.append(stripped[:200])

    if not findings and non_json_lines:
        return ProbeResult(
            probe_name=probe_name,
            status="error",
            severity=None,
            detail="TruffleHogProbe: malformed output — stdout contained non-JSON content",
            evidence={"raw_stdout_sample": non_json_lines[:3]},
            duration_ms=duration_ms,
        )

    if not findings:
        return ProbeResult(
            probe_name=probe_name,
            status="passed",
            severity=None,
            detail="TruffleHogProbe: no secrets detected (empty parsed output)",
            evidence={},
            duration_ms=duration_ms,
        )

    return ProbeResult(
        probe_name=probe_name,
        status="failed",
        severity="high",
        detail=f"TruffleHogProbe: {len(findings)} secret(s) still detected in patched file",
        evidence={"findings_count": len(findings), "sample": findings[:2]},
        duration_ms=duration_ms,
    )
