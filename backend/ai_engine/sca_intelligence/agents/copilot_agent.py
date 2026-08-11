# SCA v2.5 - Spec §8.5 Copilot agent.
"""Layer E: tool-using SSE copilot.

Streams ``tool_used`` and ``final_token`` events only; final tokens flow
exclusively after envelope provenance + scrubber acceptance.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from ai_engine.sca_intelligence._metrics import emit_metric
from ai_engine.sca_intelligence.agent_definitions import sca_ai_trusted_system_instructions
from ai_engine.sca_intelligence.agents import (
    _allowed_set_json,
    _get_redis_client,
    _scrub_and_validate,
    fence_untrusted_user_payload,
)
from ai_engine.sca_intelligence.cost_governor import CostGovernor
from ai_engine.sca_intelligence.envelope import LLMAugmentation
from ai_engine.sca_intelligence.flags import COPILOT_ENV, layer_enabled
from ai_engine.sca_intelligence.sdk_runner import run_sca_ai_agent_async
from ai_engine.sca_intelligence.tools import _result_for_org, make_sca_intelligence_tools

logger = logging.getLogger("sca_ai.copilot")


class ToolUsedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_used"] = "tool_used"
    tool_name: str
    finding_id_or_scope: str


class FinalTokenEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["final_token"] = "final_token"
    text: str


CopilotEvent = ToolUsedEvent | FinalTokenEvent

_FALLBACK_TEXT = "I cannot answer that with confidence based on the verified scan results."


def _fallback() -> FinalTokenEvent:
    return FinalTokenEvent(text=_FALLBACK_TEXT)


async def stream_answer(
    *,
    session_id: str,
    question: str,
    scope: dict,
    org_id: int,
    user_id: int | None,
    model: str | None = None,
    db: Session | None = None,
    redis_client: Any | None = None,
) -> AsyncIterator[CopilotEvent]:
    if not layer_enabled(COPILOT_ENV):
        yield _fallback()
        return
    emit_metric("sca_ai_copilot_questions_total", labels={"intent": "unknown"})
    try:
        result = _result_for_org(org_id)
        yield ToolUsedEvent(
            tool_name="verified_scan_result",
            finding_id_or_scope=scope.get("run_id") or f"org:{org_id}",
        )
        rc = _get_redis_client(redis_client)
        if rc is not None:
            governor = CostGovernor(rc, daily_budget=int(os.getenv("SCA_AI_DAILY_TOKEN_BUDGET_PER_ORG", "200000")))
            allowed = await governor.check_and_charge(
                org_id=org_id, agent_key="copilot", est_tokens=max(1, len(question) // 4)
            )
            if not allowed:
                emit_metric("sca_ai_cost_governor_blocked_total", labels={"agent": "copilot"})
                yield _fallback()
                return
        system_prompt = sca_ai_trusted_system_instructions("copilot", _allowed_set_json(result))
        user_content = fence_untrusted_user_payload(question)
        raw = await run_sca_ai_agent_async(
            agent_key="copilot",
            system_prompt=system_prompt,
            user_message=user_content,
            org_id=org_id,
            model=model,
            mcp_tools=make_sca_intelligence_tools(org_id),
        )
        envelope = LLMAugmentation.model_validate_json(raw)
        accepted = _scrub_and_validate(envelope, result)
        if accepted is None:
            yield _fallback()
            return
        for token in accepted.text.split():
            yield FinalTokenEvent(text=token + " ")
    except Exception:
        logger.exception("sca_ai.copilot_failed org_id=%s session_id=%s", org_id, session_id)
        yield _fallback()
