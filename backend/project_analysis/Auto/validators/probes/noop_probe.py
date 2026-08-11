"""NoopProbe — the default CI probe.

Always returns ``status="skipped"`` without executing any real check.  It is
the default probe in ``AUTOFIX_VALIDATOR_PROBES=noop`` and ensures that the
probe pipeline is exercised end-to-end (including result serialization) in
unit tests and CI without requiring external tooling.
"""

from __future__ import annotations

from project_analysis.Auto.validators.probes.base import ExploitProbe, ProbeContext, ProbeResult
from project_analysis.Auto.validators.sandbox import SandboxRunner


class NoopProbe(ExploitProbe):
    """Always-applicable probe that returns a deterministic skipped result."""

    @property
    def name(self) -> str:
        return "noop"

    def applies(self, context: ProbeContext) -> bool:
        return True

    def run(self, context: ProbeContext, sandbox: SandboxRunner) -> ProbeResult:
        return ProbeResult(
            probe_name=self.name,
            status="skipped",
            severity=None,
            detail="NoopProbe: no real probe configured; use AUTOFIX_VALIDATOR_PROBES to enable probes",
            evidence={"noop": True},
            duration_ms=0,
        )
