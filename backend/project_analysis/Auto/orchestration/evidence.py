"""Context Graph evidence stub — no graph reads or writes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from project_analysis.Auto.orchestration.models import EvidenceSummary as OrchestrationEvidenceSummary


class EvidenceProvider:
    """Single call site for future Context Graph evidence."""

    async def get_evidence(
        self,
        finding: dict[str, Any],
        source_file: Path | None,
    ) -> OrchestrationEvidenceSummary:
        return OrchestrationEvidenceSummary(
            unavailable_reason="context_graph_not_configured",
        )


def to_policy_evidence(
    orch_evidence: OrchestrationEvidenceSummary | None,
) -> Any:
    """Map orchestration evidence into policy ``EvidenceSummary`` for tiering/scoring.

      When the provider returns only a stub (``unavailable_reason`` set and no
    real signals), returns the default policy stub so behavior matches pre-integration
      callers.  When real fields are populated, ``source`` is set to ``context_graph``.
    """
    from project_analysis.Auto.policy.contracts import EvidenceSummary as PolicyEvidenceSummary

    if orch_evidence is None:
        return PolicyEvidenceSummary()

    has_real = bool(
        orch_evidence.tests_covering
        or orch_evidence.owners
        or orch_evidence.recent_incidents
        or orch_evidence.dependencies
        or orch_evidence.is_hot_path
    )
    if orch_evidence.unavailable_reason and not has_real:
        return PolicyEvidenceSummary()

    return PolicyEvidenceSummary(
        has_tests=bool(orch_evidence.tests_covering),
        has_owner=bool(orch_evidence.owners),
        is_hot_path=orch_evidence.is_hot_path,
        recent_incidents=bool(orch_evidence.recent_incidents),
        dependencies=tuple(orch_evidence.dependencies),
        partial=orch_evidence.partial,
        source="context_graph" if has_real else "stub",
    )
