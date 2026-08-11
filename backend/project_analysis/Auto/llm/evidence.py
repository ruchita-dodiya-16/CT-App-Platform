"""EvidenceSummary factory helpers.

This module provides stub constructors for EvidenceSummary.
In the future, these will be populated from a Context Graph / KG layer.
No KG imports ever appear here — injection is always from outside.

EvidenceSummary is imported from policy.contracts (canonical location) via
the llm.contracts re-export so all existing import paths remain valid.
"""

from __future__ import annotations

from typing import Any

# Import via llm.contracts re-export so callers that already use
# ``from project_analysis.Auto.llm.contracts import EvidenceSummary``
# continue to work.
from project_analysis.Auto.llm.contracts import EvidenceSummary


def stub_evidence() -> EvidenceSummary:
    """Return an empty stub EvidenceSummary (no KG data available)."""
    return EvidenceSummary()


def from_finding(finding: dict[str, Any]) -> EvidenceSummary:
    """Build a partial EvidenceSummary from finding metadata alone.

    This is the production path until Context Graph integration is complete.
    All fields remain conservative defaults; only route/entrypoint hints are
    extracted from finding locations when available.
    """
    locations = finding.get("locations") or []
    route_hint: str | None = None
    entrypoint_hint: str | None = None

    if locations:
        first = locations[0] if isinstance(locations[0], dict) else {}
        route_hint = str(first.get("role", "") or "").strip() or None
        file_hint = str(first.get("file", "") or "").strip()
        if file_hint:
            entrypoint_hint = file_hint

    return EvidenceSummary(
        route_hint=route_hint,
        entrypoint_hint=entrypoint_hint,
        partial=True,
        source="finding_metadata",
    )


def inject(
    has_tests: bool = False,
    has_owner: bool = False,
    is_hot_path: bool = False,
    recent_incidents: bool = False,
    dependencies: tuple[str, ...] = (),
    route_hint: str | None = None,
    entrypoint_hint: str | None = None,
    prior_autofix_attempts: int = 0,
    partial: bool = True,
    source: str = "injected",
    unhealthy_sources: tuple[str, ...] = (),
    metadata: dict[str, Any] | None = None,
) -> EvidenceSummary:
    """Construct an EvidenceSummary with explicit field values.

    Intended for tests and future KG integration layer that will call this
    after resolving evidence from the graph.

    ``unhealthy_sources`` is a tuple of source identifiers that are considered
    unhealthy or untrusted (new in D2-T4 policy v2).
    """
    return EvidenceSummary(
        has_tests=has_tests,
        has_owner=has_owner,
        is_hot_path=is_hot_path,
        recent_incidents=recent_incidents,
        dependencies=tuple(dependencies),
        route_hint=route_hint,
        entrypoint_hint=entrypoint_hint,
        prior_autofix_attempts=prior_autofix_attempts,
        partial=partial,
        source=source,
        unhealthy_sources=tuple(unhealthy_sources),
        metadata=metadata or {},
    )
