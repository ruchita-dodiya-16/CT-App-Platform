# SCA v2.5 - Spec §8.3 PR comment agent.
"""Layer C: builds the AI summary block appended to deterministic PR comments."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session

from ai_engine.sca_intelligence.agents import (
    _acquire_db,
    _close_db,
    _json,
    fence_untrusted_user_payload,
)
from ai_engine.sca_intelligence.agents._common import (
    AgentCallContext,
    resolve_model_id,
    run_augmented_agent,
)
from ai_engine.sca_intelligence.envelope import LLMAugmentation
from ai_engine.sca_intelligence.flags import PR_COMMENT_ENV
from ai_engine.sca_intelligence.prompts import PR_COMMENT_PROMPT_VERSION
from ai_engine.sca_intelligence.sdk_runner import run_sca_ai_agent_async
from services.sca.models import VerifyDependenciesResult

logger = logging.getLogger("sca_ai.pr_comment")


def _candidate_lines(result: VerifyDependenciesResult) -> list[str]:
    return [
        f"- {candidate.kind}: {candidate.proposed_change} - engine re-verified: {candidate.verification.verdict}"
        for finding in result.blocked_packages + result.risky_packages
        for candidate in finding.remediation_candidates
    ]


def _format_block(accepted: LLMAugmentation, result: VerifyDependenciesResult) -> str:
    lines = ["---", "", "> AI-generated explanation. Verdict above is authoritative.", "", accepted.text]
    candidates = _candidate_lines(result)
    if candidates:
        lines.extend(["", "### Engine-verified suggested fixes", "", *candidates])
    return "\n".join(lines)


async def build_ai_summary_block(
    *,
    result: VerifyDependenciesResult,
    org_id: int,
    model: str | None = None,
    db: Session | None = None,
    redis_client: Any | None = None,
) -> str | None:
    input_text = _json(result.model_dump(mode="json"))
    db_session, close_db = _acquire_db(db)
    try:
        ctx = AgentCallContext(
            agent_key="pr_comment",
            prompt_version=PR_COMMENT_PROMPT_VERSION,
            org_id=org_id,
            run_id=None,
            model_id=resolve_model_id(model),
            input_text=input_text,
        )

        def _finalize(accepted: LLMAugmentation) -> tuple[str, str]:
            block = _format_block(accepted, result)
            return block, block

        return await run_augmented_agent(
            ctx,
            flag_env=PR_COMMENT_ENV,
            result=result,
            user_content=fence_untrusted_user_payload(input_text),
            model=model,
            db=db_session,
            redis_client=redis_client,
            sdk_callable=run_sca_ai_agent_async,
            finalize=_finalize,
        )
    finally:
        _close_db(db_session, close_db)


def build_ai_summary_block_sync(
    *,
    result: VerifyDependenciesResult,
    org_id: int,
    model: str | None = None,
) -> str | None:
    return asyncio.run(build_ai_summary_block(result=result, org_id=org_id, model=model))
