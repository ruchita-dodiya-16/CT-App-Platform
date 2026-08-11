r"""Base types for AutoFix exploit-replay probes.

A probe is a focused, single-purpose security check that inspects a patched
file or route and determines whether a particular exploit class is still
viable after the fix has been applied.

Probes are executed via a ``SandboxRunner`` so they never call subprocess or
network APIs directly.  This keeps the abstraction layer clean and testable.

Graph / Context-Graph integration note
---------------------------------------
``ProbeContext.evidence_summary`` is typed as ``Any`` intentionally.  The
field is a receptacle for an injected, structured evidence object (e.g.\ from
a future Context Graph / KG layer) without introducing a hard import
dependency on that subsystem.  Pass ``None`` when no evidence is available.
Do NOT import KG/Context Graph modules from inside probes.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from project_analysis.Auto.validators.sandbox import SandboxRunner


# ---------------------------------------------------------------------------
# ProbeContext
# ---------------------------------------------------------------------------


@dataclass
class ProbeContext:
    """All information a probe may need to assess a finding."""

    repo_root: Path
    source_file: Path | None = None
    patched_file: Path | None = None
    finding: Any | None = None
    exploit_context: Any | None = None
    route_hint: str | None = None
    entrypoint_hint: str | None = None
    # Injected typed object from future Context Graph — do NOT fetch inside probes.
    evidence_summary: Any | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# ProbeResult
# ---------------------------------------------------------------------------


@dataclass
class ProbeResult:
    """Structured outcome of a single probe execution.

    Designed to carry enough information for the D2-T3 LLM repair loop:
    ``probe_name``, ``status``, ``severity``, ``detail``, ``evidence``,
    and ``duration_ms`` are all preserved in ``ValidationResults.exploit_probe_results``.
    """

    probe_name: str
    status: Literal["passed", "failed", "skipped", "unsupported", "error"]
    severity: Literal["info", "low", "medium", "high", "critical"] | None
    detail: str
    evidence: dict[str, Any]
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "probe_name": self.probe_name,
            "status": self.status,
            "severity": self.severity,
            "detail": self.detail,
            "evidence": self.evidence,
            "duration_ms": self.duration_ms,
        }


# ---------------------------------------------------------------------------
# ExploitProbe ABC
# ---------------------------------------------------------------------------


class ExploitProbe(abc.ABC):
    """Abstract base for all exploit-replay probe implementations.

    Implementors must be importable even when backing tools (TruffleHog, ZAP,
    etc.) are not installed.  If a tool is absent the probe should return
    ``ProbeResult(status="unsupported")`` rather than raising an ImportError
    or CalledProcessError.

    Every ``run()`` implementation must guard its body with try/except and
    return a ``ProbeResult(status="error")`` for any unexpected exception so
    that the pipeline never receives an unhandled exception from a probe.
    """

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Stable lowercase identifier for this probe (e.g. ``"trufflehog"``)."""

    @abc.abstractmethod
    def applies(self, context: ProbeContext) -> bool:
        """Return True when this probe is relevant for the given context.

        Conservative: return False if uncertain.  The probe registry will
        record a ``skipped`` result for non-applicable probes.
        """

    @abc.abstractmethod
    def run(self, context: ProbeContext, sandbox: "SandboxRunner") -> ProbeResult:
        """Execute the probe and return a structured result.

        Must never raise.  Wrap the entire body in try/except if needed.
        """
