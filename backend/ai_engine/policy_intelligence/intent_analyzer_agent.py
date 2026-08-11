"""
IntentAnalyzerAgent runner (Phase 4).
"""

from __future__ import annotations

import logging

from policy_intelligence.agent_json import run_json_agent
from policy_intelligence.rules_schema import IntentOutput

logger = logging.getLogger(__name__)


def run_intent_analyzer_agent(
    user_prompt: str,
    *,
    cwd: str | None = None,
    model: str | None = None,
) -> IntentOutput:
    data = run_json_agent(
        agent_key="intent_analyzer",
        user_message=f"user_prompt:\n{user_prompt}",
        cwd=cwd,
        model=model,
    )
    return IntentOutput(
        intent=str(data.get("intent") or "").strip(),
        entities=[str(x) for x in (data.get("entities") or []) if str(x).strip()],
        risk_areas=[str(x) for x in (data.get("risk_areas") or []) if str(x).strip()],
    )
