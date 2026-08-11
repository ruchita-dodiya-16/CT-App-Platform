# SCA v2.5 - Spec §8.2 Remediator agent.
"""Layer B: LLM proposes candidates; engine re-verifies via ``verify_dependencies(verify_only=True)``."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ai_engine.sca_intelligence._metrics import emit_metric
from ai_engine.sca_intelligence.agents import (
    _acquire_db,
    _close_db,
    _json,
    _scrub_and_validate,
    fence_untrusted_user_payload,
)
from ai_engine.sca_intelligence.agents._common import (
    AgentCallContext,
    execute_pre_envelope_pipeline,
    record_success,
    resolve_model_id,
)
from ai_engine.sca_intelligence.cost_governor import CostGovernor
from ai_engine.sca_intelligence.envelope import EnvelopeRejection, LLMAugmentation
from ai_engine.sca_intelligence.flags import REMEDIATE_ENV
from ai_engine.sca_intelligence.prompts import REMEDIATOR_PROMPT_VERSION
from ai_engine.sca_intelligence.sdk_runner import run_sca_ai_agent_async
from services.sca.engine import verify_dependencies
from services.sca.models import (
    DependencyRequest,
    PackageFinding,
    RemediationCandidate,
    VerifyDependenciesResult,
)

logger = logging.getLogger("sca_ai.remediator")


class _CandidateProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    augmentation: LLMAugmentation


class _ProposalList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[_CandidateProposal] = Field(default_factory=list)


def _mutated_packages(finding: PackageFinding, proposed_change: dict[str, Any]) -> list[DependencyRequest]:
    if proposed_change.get("remove_package"):
        return []
    version = proposed_change.get("target_version") or finding.resolved_version or finding.requested_specifier
    name = proposed_change.get("alternative_name") or finding.name
    return [
        DependencyRequest(
            ecosystem=finding.ecosystem if finding.ecosystem in {"npm", "pypi"} else "unknown",
            name=str(name),
            requested_specifier=str(version) if version else finding.requested_specifier,
            resolved_version=str(version) if version else finding.resolved_version,
            source_file=finding.source_file,
        )
    ]


def _verify_candidate(
    *,
    finding: PackageFinding,
    proposal: _CandidateProposal,
    package_manager: str,
    org_id: int,
    user_id: int | None,
) -> VerifyDependenciesResult:
    return verify_dependencies(
        org_id=org_id,
        user_id=user_id,
        source="mcp",
        install_command=None,
        package_manager=package_manager,
        packages=_mutated_packages(finding, proposal.proposed_change),
        project_context=None,
        verify_only=True,
    )


def _accept_proposal(proposal: _CandidateProposal, result: VerifyDependenciesResult) -> LLMAugmentation | None:
    """Run envelope provenance + scrubber on a single proposal's augmentation.

    Emits the matching ``sca_ai_envelope_rejected_total`` metric on rejection and
    returns ``None`` so the caller can simply skip the proposal.
    """
    try:
        accepted = _scrub_and_validate(proposal.augmentation, result)
    except EnvelopeRejection:
        emit_metric("sca_ai_envelope_rejected_total", labels={"reason": "provenance"})
        return None
    if accepted is None:
        emit_metric("sca_ai_envelope_rejected_total", labels={"reason": "scrubber"})
        return None
    return accepted


async def remediate(
    *,
    finding: PackageFinding,
    result: VerifyDependenciesResult,
    package_manager: str,
    org_id: int,
    user_id: int | None = None,
    max_candidates: int = 5,
    model: str | None = None,
    db: Session | None = None,
    redis_client: Any | None = None,
) -> list[RemediationCandidate]:
    max_candidates = min(max_candidates, CostGovernor.per_finding_cap("remediator"))
    input_text = _json({"finding": finding.model_dump(mode="json"), "max_candidates": max_candidates})
    db_session, close_db = _acquire_db(db)
    try:
        ctx = AgentCallContext(
            agent_key="remediator",
            prompt_version=REMEDIATOR_PROMPT_VERSION,
            org_id=org_id,
            run_id=None,
            model_id=resolve_model_id(model),
            input_text=input_text,
        )
        proposals, raw = await execute_pre_envelope_pipeline(
            ctx,
            flag_env=REMEDIATE_ENV,
            target_type=_ProposalList,
            result=result,
            user_content=fence_untrusted_user_payload(input_text),
            model=model,
            db=db_session,
            redis_client=redis_client,
            sdk_callable=run_sca_ai_agent_async,
        )
        if proposals is None:
            return []

        survivors: list[RemediationCandidate] = []
        last_provenance: dict = {}
        for proposal in proposals.candidates[:max_candidates]:
            if proposal.kind == "suppression":
                continue
            accepted = _accept_proposal(proposal, result)
            if accepted is None:
                continue
            verification = _verify_candidate(
                finding=finding,
                proposal=proposal,
                package_manager=package_manager,
                org_id=org_id,
                user_id=user_id,
            )
            outcome = "survived" if verification.verdict in {"allow", "warn"} else "rejected"
            emit_metric("sca_ai_remediation_candidates_verified_total", labels={"outcome": outcome})
            if outcome == "survived":
                survivors.append(
                    RemediationCandidate(
                        kind=proposal.kind,
                        proposed_change=proposal.proposed_change,
                        verification=verification,
                        augmentation=accepted,
                    )
                )
                last_provenance = accepted.provenance.model_dump(mode="json")
        record_success(
            ctx,
            db=db_session,
            output_text=raw,
            provenance=last_provenance,
            redaction_applied=False,
        )
        return survivors
    finally:
        _close_db(db_session, close_db)
