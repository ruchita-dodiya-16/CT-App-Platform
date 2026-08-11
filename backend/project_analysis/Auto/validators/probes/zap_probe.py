"""ZAPProbe — web-route / auth-bypass exploit-replay probe.

Uses OWASP ZAP CLI to quick-scan a target URL/route for auth-related
vulnerabilities.  No real ZAP binary is required in CI — the
``NoopSandboxRunner`` causes this probe to return ``status="skipped"``
without executing anything.

Applicability heuristics
-------------------------
Only applies when BOTH conditions are met:
1. A ``route_hint`` or ``entrypoint_hint`` is present in ``ProbeContext``.
2. The finding archetype or title suggests an auth/access-control class.

Returns ``status="skipped"`` immediately when no target URL/route hint is
available, rather than failing with an error.
"""

from __future__ import annotations

import json
import time
from typing import Any

from project_analysis.Auto.validators.probes.base import ExploitProbe, ProbeContext, ProbeResult
from project_analysis.Auto.validators.sandbox import SandboxCommand, SandboxRunner

_APPLIES_ARCHETYPES: frozenset[str] = frozenset(
    {
        "authorization_invariant_violation",
        "missing_authorization",
        "authentication_bypass",
        "auth_bypass",
        "broken_access_control",
    }
)
_APPLIES_TITLE_KEYWORDS: tuple[str, ...] = (
    "missing auth",
    "broken access",
    "authorization",
    "authentication",
    "auth bypass",
    "unauthenticated",
    "access control",
)


class ZAPProbe(ExploitProbe):
    """Probe that uses OWASP ZAP to verify auth/route issues were fixed."""

    @property
    def name(self) -> str:
        return "zap"

    def applies(self, context: ProbeContext) -> bool:
        # Requires a target URL hint; without it the scan has no target
        if not (context.route_hint or context.entrypoint_hint):
            return False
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
        target_url = context.route_hint or context.entrypoint_hint
        if not target_url:
            return ProbeResult(
                probe_name=self.name,
                status="skipped",
                severity=None,
                detail=(
                    "ZAPProbe: no route_hint or entrypoint_hint provided in ProbeContext; "
                    "unable to determine scan target"
                ),
                evidence={},
                duration_ms=0,
            )

        cmd = SandboxCommand(
            name="zap_scan",
            argv=[
                "zap-cli",
                "quick-scan",
                "--self-contained",
                "--start-options",
                "-config api.disablekey=true",
                target_url,
                "--format",
                "json",
            ],
            cwd=context.repo_root,
            timeout_seconds=60,
        )

        try:
            result = sandbox.run(cmd)
        except Exception as exc:
            return ProbeResult(
                probe_name=self.name,
                status="error",
                severity=None,
                detail=f"ZAPProbe: sandbox raised an exception: {exc}",
                evidence={"exception": type(exc).__name__, "detail": str(exc)},
                duration_ms=int((time.monotonic() - start) * 1000),
            )

        duration_ms = result.duration_ms if result.duration_ms > 0 else int((time.monotonic() - start) * 1000)

        if result.timed_out:
            return ProbeResult(
                probe_name=self.name,
                status="error",
                severity=None,
                detail="ZAPProbe: execution timed out",
                evidence={"timed_out": True, "timeout_seconds": cmd.timeout_seconds},
                duration_ms=duration_ms,
            )

        if result.metadata.get("noop"):
            return ProbeResult(
                probe_name=self.name,
                status="skipped",
                severity=None,
                detail="ZAPProbe: noop sandbox active — no real scan performed",
                evidence={"noop": True},
                duration_ms=duration_ms,
            )

        if result.metadata.get("unsupported"):
            return ProbeResult(
                probe_name=self.name,
                status="unsupported",
                severity=None,
                detail="ZAPProbe: sandbox stub not configured for production use",
                evidence=dict(result.metadata),
                duration_ms=duration_ms,
            )

        if result.exit_code not in (None, 0) and not result.stdout.strip():
            return ProbeResult(
                probe_name=self.name,
                status="unsupported",
                severity=None,
                detail=(f"ZAPProbe: binary may be missing or failed (exit={result.exit_code}): {result.stderr[:200]}"),
                evidence={"exit_code": result.exit_code, "stderr": result.stderr[:500]},
                duration_ms=duration_ms,
            )

        return _parse_zap_output(
            stdout=result.stdout,
            stderr=result.stderr,
            duration_ms=duration_ms,
            probe_name=self.name,
        )


def _parse_zap_output(stdout: str, stderr: str, duration_ms: int, probe_name: str) -> ProbeResult:
    """Parse ZAP CLI JSON output into a ProbeResult."""
    if not stdout.strip():
        return ProbeResult(
            probe_name=probe_name,
            status="passed",
            severity=None,
            detail="ZAPProbe: no issues detected",
            evidence={},
            duration_ms=duration_ms,
        )

    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return ProbeResult(
            probe_name=probe_name,
            status="error",
            severity=None,
            detail="ZAPProbe: malformed JSON output from ZAP CLI",
            evidence={"raw_stdout_sample": stdout[:500]},
            duration_ms=duration_ms,
        )

    alerts: list[Any] = data.get("alerts", []) if isinstance(data, dict) else []

    high_alerts = [a for a in alerts if str(a.get("risk", "")).lower() in {"high", "critical"}]
    if high_alerts:
        return ProbeResult(
            probe_name=probe_name,
            status="failed",
            severity="high",
            detail=f"ZAPProbe: {len(high_alerts)} high/critical alert(s) detected",
            evidence={"alerts_count": len(high_alerts), "sample": high_alerts[:2]},
            duration_ms=duration_ms,
        )

    if alerts:
        return ProbeResult(
            probe_name=probe_name,
            status="failed",
            severity="medium",
            detail=f"ZAPProbe: {len(alerts)} alert(s) detected",
            evidence={"alerts_count": len(alerts), "sample": alerts[:2]},
            duration_ms=duration_ms,
        )

    return ProbeResult(
        probe_name=probe_name,
        status="passed",
        severity=None,
        detail="ZAPProbe: no issues detected",
        evidence={},
        duration_ms=duration_ms,
    )
