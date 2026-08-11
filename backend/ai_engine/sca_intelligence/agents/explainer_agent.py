# SCA v2.5 - Spec §8.1 Explainer agent.
"""Layer A: deterministic-finding explainer. Returns an :class:`LLMAugmentation`."""

from __future__ import annotations

import logging
from typing import Any, Literal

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
from ai_engine.sca_intelligence.flags import EXPLAIN_ENV
from ai_engine.sca_intelligence.prompts import EXPLAINER_PROMPT_VERSION
from ai_engine.sca_intelligence.sdk_runner import run_sca_ai_agent_async
from services.sca.models import PackageFinding, VerifyDependenciesResult

logger = logging.getLogger("sca_ai.explainer")


async def explain(
    *,
    finding: PackageFinding,
    result: VerifyDependenciesResult,
    audience: Literal["developer", "executive"],
    org_id: int,
    run_id: str | None = None,
    model: str | None = None,
    db: Session | None = None,
    redis_client: Any | None = None,
) -> LLMAugmentation | None:
    input_text = _json({"finding": finding.model_dump(mode="json"), "audience": audience})
    db_session, close_db = _acquire_db(db)
    try:
        ctx = AgentCallContext(
            agent_key="explainer",
            prompt_version=EXPLAINER_PROMPT_VERSION,
            org_id=org_id,
            run_id=run_id,
            model_id=resolve_model_id(model),
            input_text=input_text,
        )
        return await run_augmented_agent(
            ctx,
            flag_env=EXPLAIN_ENV,
            result=result,
            user_content=fence_untrusted_user_payload(input_text),
            model=model,
            db=db_session,
            redis_client=redis_client,
            sdk_callable=run_sca_ai_agent_async,
        )
    finally:
        _close_db(db_session, close_db)
