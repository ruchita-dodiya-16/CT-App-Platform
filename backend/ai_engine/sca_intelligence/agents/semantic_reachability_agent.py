# SCA v2.5 - Spec §8.4 Semantic reachability assist (dormant by default).
"""Layer D: emits ``SemanticReachabilityHint`` when a Tier-1 reachability signal exists.

The gate predicate is permanently ``False`` until upstream Tier-1 reachability
analysis lands. The agent keeps the schema seam alive without invoking any LLM.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from ai_engine.sca_intelligence.flags import SEMANTIC_REACHABILITY_ENV, layer_enabled
from services.sca.models import PackageFinding, SemanticReachabilityHint, VerifyDependenciesResult

logger = logging.getLogger("sca_ai.semantic_reachability")

FileExcerpt = dict[str, str]


def reachability_signal_available(result: VerifyDependenciesResult) -> bool:
    return False


async def assess(
    *,
    finding: PackageFinding,
    result: VerifyDependenciesResult,
    file_excerpts: list[FileExcerpt] | None = None,
    org_id: int,
    model: str | None = None,
    db: Session | None = None,
    redis_client: Any | None = None,
) -> SemanticReachabilityHint | None:
    if not layer_enabled(SEMANTIC_REACHABILITY_ENV):
        return None
    if finding.severity not in {"high", "critical"}:
        return None
    if not reachability_signal_available(result):
        return None
    return None
