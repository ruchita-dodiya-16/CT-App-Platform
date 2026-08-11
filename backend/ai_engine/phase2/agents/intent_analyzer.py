"""
Intent extraction — wraps Phase 1's ``IntentAnalyzerAgent`` with error handling.

Returns a safe ``IntentOutput`` even on SDK or parsing failures.
"""

from __future__ import annotations

import logging

from policy_intelligence.rules_schema import IntentOutput

logger = logging.getLogger(__name__)


def extract_intent(
    user_prompt: str,
    *,
    cwd: str | None = None,
    model: str | None = None,
) -> tuple[IntentOutput, list[str]]:
    """Extract intent from a developer prompt.

    Returns ``(IntentOutput, errors)`` where errors is empty on success.
    On failure, returns a minimal IntentOutput with the original prompt as intent.
    """
    errors: list[str] = []
    if not user_prompt or not user_prompt.strip():
        return IntentOutput(intent="", entities=[], risk_areas=[]), []

    try:
        from policy_intelligence.intent_analyzer_agent import run_intent_analyzer_agent

        result = run_intent_analyzer_agent(user_prompt, cwd=cwd, model=model)
        return result, []
    except Exception as exc:
        logger.warning("Intent extraction failed: %s", exc)
        errors.append(f"Intent extraction failed: {exc}")
        return IntentOutput(
            intent=user_prompt[:500],
            entities=[],
            risk_areas=[],
        ), errors
