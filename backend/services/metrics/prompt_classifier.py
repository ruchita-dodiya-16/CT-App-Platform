"""
Prompt intent classification and complexity scoring — AI agentic hybrid.

Architecture:
  Hot path  (every trace, <2ms):  deterministic keyword classifier + structural
                                  complexity scorer.  Returns immediately so the
                                  hook response is never blocked.

  Warm path (async, per trace):   LLM-backed PromptIntentClassifierAgent called
                                  via Celery.  Updates the AgentTrace row with
                                  AI-refined intent, complexity, and work_type.

The policy engine calls ``classify_intent()`` + ``score_complexity()`` in-line,
then dispatches ``classify_intent_with_ai()`` via the Celery task in
``tasks/metrics_intelligence_tasks.py``.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

_logger = logging.getLogger(__name__)

# ── Deterministic Layer (hot path, <2ms) ──────────────────────────────

INTENT_PATTERNS: dict[str, list[str]] = {
    "code_generation": [
        # "add" and "write" alone are too generic — require them with coding nouns
        r"\b(?:create|build|implement|generate|scaffold)\b",
        r"\bnew\s+(?:function|class|component|module|endpoint|route|api|service|handler)\b",
        r"\b(?:write|add)\s+(?:a\s+)?(?:function|class|component|module|endpoint|feature|service)\b",
    ],
    "debugging": [
        r"\b(?:bug|error|debug|broken|failing|traceback|crash|stacktrace)\b",
        # match both standalone 'exception' and compound Java/Python names like NullPointerException
        r"(?:Exception|Error|Traceback|TypeError|ValueError|KeyError|AttributeError)\b",
        r"\b(?:not\s+working|doesn'?t\s+work|wrong\s+(?:output|result|behavior))\b",
        r"\bfix\s+(?:the\s+)?(?:bug|error|crash|issue|problem|exception|\w+Exception)\b",
        r"\bfix\b",
    ],
    "refactoring": [
        r"\b(?:refactor|clean\s*up|rename|extract|restructure|simplify|reorganize)\b",
        r"\b(?:consolidate|dedup(?:licate)?|dry\s+up|abstract(?:ion)?)\b",
    ],
    "testing": [
        r"\btests?\b",
        r"\b(?:spec|assert(?:ion)?s?|mock(?:ing)?|coverage|unit\s*test|integration\s*test)\b",
        r"\b(?:pytest|jest|vitest|mocha|describe|it\s*\(|expect\s*\()\b",
        r"\bwrite\s+(?:unit\s+)?tests?\b",
    ],
    "documentation": [
        r"\b(?:docstring|docstrings?|readme|jsdoc|typedoc)\b",
        r"\b(?:document(?:ation|ing)?|add\s+(?:comments?|docs?)|update\s+(?:the\s+)?readme)\b",
        r"\bexplain\s+(?:how|what|why|this|the)\b",
    ],
    "architecture": [
        r"\b(?:architect(?:ure)?|system\s+design|api\s+design|database\s+schema)\b",
        r"\b(?:design\s+(?:the|a|our)|migrate\s+(?:the|from|to))\b",
        r"\b(?:microservices?|monolith|event.driven|domain.driven|cqrs|saga)\b",
    ],
    "devops": [
        r"\b(?:deploy(?:ment)?|ci(?:/cd)?|cd\b|pipeline|terraform|helm|kubernetes|k8s)\b",
        r"\b(?:github\s*actions?|gitlab\s*ci|jenkins|dockerfile|docker.compose)\b",
        r"\b(?:infra(?:structure)?|provisioning|container(?:ize)?)\b",
    ],
    "security": [
        r"\b(?:securit(?:y|ies)|vulnerabilit(?:y|ies)|exploit|penetration|pentest)\b",
        r"\b(?:csrf|xss|sql\s*injection|rbac|oauth|jwt|ssl|tls|encrypt|sanitize)\b",
        r"\b(?:auth(?:entication|orization)|permission|privilege|secret|credential)\b",
    ],
}

_FILE_INTENT_HINTS: dict[str, str] = {
    ".test.": "testing",
    ".spec.": "testing",
    "_test.": "testing",
    "test_": "testing",
    "Dockerfile": "devops",
    ".dockerfile": "devops",
    ".yml": "devops",
    ".yaml": "devops",
    "Makefile": "devops",
    ".md": "documentation",
    ".rst": "documentation",
    ".tf": "devops",
}

_TOOL_INTENT_HINTS: dict[str, str] = {
    "Shell": "devops",
    "Bash": "devops",
}

_COMPLEXITY_THRESHOLDS = {
    "architectural": {"min_tokens": 50000, "min_attachments": 5, "min_prompt_len": 2000},
    "complex": {"min_tokens": 10000, "min_attachments": 3, "min_prompt_len": 500},
    "moderate": {"min_tokens": 2000, "min_attachments": 1, "min_prompt_len": 100},
}

_COMPILED_PATTERNS: dict[str, list[re.Pattern]] = {
    intent: [re.compile(p, re.IGNORECASE) for p in patterns] for intent, patterns in INTENT_PATTERNS.items()
}


def classify_intent(
    prompt: Optional[str],
    tool_name: Optional[str] = None,
    file_path: Optional[str] = None,
    attachments: Optional[list[dict]] = None,
) -> tuple[str, float]:
    """
    Deterministic intent classification (hot path, <2ms).

    Returns (intent_category, confidence).
    Used as the immediate result; the LLM agent may override later.
    """
    if not prompt and not tool_name and not file_path:
        return "unknown", 0.0

    scores: dict[str, float] = {}
    prompt_lower = (prompt or "").lower()

    for intent, compiled in _COMPILED_PATTERNS.items():
        match_count = 0
        for pattern in compiled:
            if pattern.search(prompt_lower):
                match_count += 1
        if match_count > 0:
            scores[intent] = min(match_count * 0.3, 0.9)

    if file_path:
        for hint_key, hint_intent in _FILE_INTENT_HINTS.items():
            if hint_key in file_path:
                scores[hint_intent] = scores.get(hint_intent, 0.0) + 0.2
                break

    if tool_name and tool_name in _TOOL_INTENT_HINTS:
        hint_intent = _TOOL_INTENT_HINTS[tool_name]
        scores[hint_intent] = scores.get(hint_intent, 0.0) + 0.15

    if not scores:
        return "unknown", 0.0

    best_intent = max(scores, key=scores.get)  # type: ignore[arg-type]
    confidence = min(scores[best_intent], 1.0)
    return best_intent, round(confidence, 2)


def score_complexity(
    attachments_count: int = 0,
    context_tokens: Optional[int] = None,
    file_count: int = 0,
    prompt_length: int = 0,
    composer_mode: Optional[str] = None,
) -> str:
    """
    Deterministic complexity scorer (hot path, <1ms).

    Returns one of: 'simple', 'moderate', 'complex', 'architectural'.
    """
    tokens = context_tokens or 0

    if composer_mode == "agent" and (
        tokens >= _COMPLEXITY_THRESHOLDS["architectural"]["min_tokens"]
        or attachments_count >= _COMPLEXITY_THRESHOLDS["architectural"]["min_attachments"]
    ):
        return "architectural"

    if (
        tokens >= _COMPLEXITY_THRESHOLDS["complex"]["min_tokens"]
        or attachments_count >= _COMPLEXITY_THRESHOLDS["complex"]["min_attachments"]
        or prompt_length >= _COMPLEXITY_THRESHOLDS["complex"]["min_prompt_len"]
    ):
        return "complex"

    if (
        tokens >= _COMPLEXITY_THRESHOLDS["moderate"]["min_tokens"]
        or attachments_count >= _COMPLEXITY_THRESHOLDS["moderate"]["min_attachments"]
        or prompt_length >= _COMPLEXITY_THRESHOLDS["moderate"]["min_prompt_len"]
        or file_count >= 3
    ):
        return "moderate"

    return "simple"


# ── AI Layer (warm path, async via Celery) ────────────────────────────


def classify_intent_with_ai(
    *,
    prompt: Optional[str],
    tool_name: Optional[str] = None,
    file_path: Optional[str] = None,
    attachments_count: int = 0,
    composer_mode: Optional[str] = None,
    event_type: Optional[str] = None,
    context_tokens: Optional[int] = None,
    branch_name: Optional[str] = None,
    org_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    AI-powered intent classification via PromptIntentClassifierAgent.

    Called asynchronously from Celery — NOT on the hot path.
    Returns the full classification dict from the LLM agent:
      {intent, intent_confidence, complexity, work_type, reasoning}

    Falls back to deterministic classify_intent() on any LLM failure.
    """
    deterministic_intent, deterministic_confidence = classify_intent(
        prompt=prompt,
        tool_name=tool_name,
        file_path=file_path,
    )
    deterministic_complexity = score_complexity(
        attachments_count=attachments_count,
        context_tokens=context_tokens,
        prompt_length=len(prompt or ""),
        composer_mode=composer_mode,
    )

    if not prompt or len(prompt.strip()) < 10:
        return {
            "intent": deterministic_intent,
            "intent_confidence": deterministic_confidence,
            "complexity": deterministic_complexity,
            "work_type": None,
            "reasoning": "Prompt too short for LLM classification; deterministic only",
            "source": "deterministic",
        }

    try:
        from metrics_intelligence.sdk_runner import run_json_agent

        llm_input = json.dumps(
            {
                "prompt": (prompt or "")[:4000],
                "tool_name": tool_name,
                "file_path": file_path,
                "attachments_count": attachments_count,
                "composer_mode": composer_mode,
                "event_type": event_type,
                "context_tokens": context_tokens,
                "branch_name": branch_name,
            }
        )

        result = run_json_agent(
            agent_key="prompt_intent_classifier",
            user_message=llm_input,
            org_id=org_id,
        )

        _logger.info(
            "prompt_classifier.ai_result intent=%s confidence=%.2f complexity=%s work_type=%s",
            result.get("intent", "unknown"),
            result.get("intent_confidence", 0.0),
            result.get("complexity", "unknown"),
            result.get("work_type"),
        )

        valid_intents = {
            "code_generation",
            "debugging",
            "refactoring",
            "testing",
            "documentation",
            "architecture",
            "devops",
            "security",
            "code_review",
            "learning",
            "unknown",
        }
        valid_complexities = {"simple", "moderate", "complex", "architectural"}

        ai_intent = result.get("intent", deterministic_intent)
        if ai_intent not in valid_intents:
            ai_intent = deterministic_intent

        ai_complexity = result.get("complexity", deterministic_complexity)
        if ai_complexity not in valid_complexities:
            ai_complexity = deterministic_complexity

        ai_confidence = result.get("intent_confidence", 0.0)
        if not isinstance(ai_confidence, (int, float)) or not (0 <= ai_confidence <= 1):
            ai_confidence = deterministic_confidence

        return {
            "intent": ai_intent,
            "intent_confidence": round(float(ai_confidence), 2),
            "complexity": ai_complexity,
            "work_type": result.get("work_type"),
            "reasoning": result.get("reasoning"),
            "source": "ai",
        }

    except Exception:
        _logger.warning(
            "prompt_classifier.ai_fallback using deterministic result",
            exc_info=True,
        )
        return {
            "intent": deterministic_intent,
            "intent_confidence": deterministic_confidence,
            "complexity": deterministic_complexity,
            "work_type": None,
            "reasoning": "LLM unavailable; deterministic fallback",
            "source": "deterministic_fallback",
        }
