"""Structured logging helpers for the LLM layer.

Emits structured log records at DEBUG/INFO/WARNING level.
Does NOT log full source code, secrets, API keys, or raw provider credentials.

Optional OpenTelemetry spans are emitted if the `opentelemetry` package is
available (soft dependency — no import error if absent).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("project_analysis.Auto.llm")

# Attempt OTel import; silently skip if not installed
try:
    from opentelemetry import trace as _otel_trace  # type: ignore[import]

    _tracer = _otel_trace.get_tracer("autofix.llm")
    _OTEL_AVAILABLE = True
except Exception:
    _tracer = None  # type: ignore[assignment]
    _OTEL_AVAILABLE = False


def _span(name: str):  # type: ignore[return]
    """Context manager: real OTel span if available, no-op otherwise."""
    if _OTEL_AVAILABLE and _tracer is not None:
        return _tracer.start_as_current_span(name)
    from contextlib import nullcontext

    return nullcontext()


def log_generate_started(
    finding_id: str,
    provider: str,
    model: str,
    max_candidates: int,
) -> None:
    logger.info(
        "llm_generate_started",
        extra={
            "event": "llm_generate_started",
            "finding_id": finding_id,
            "provider": provider,
            "model": model,
            "max_candidates": max_candidates,
        },
    )


def log_generate_completed(
    finding_id: str,
    model: str,
    candidates_returned: int,
    total_tokens: int,
    estimated_cost_usd: float,
) -> None:
    logger.info(
        "llm_generate_completed",
        extra={
            "event": "llm_generate_completed",
            "finding_id": finding_id,
            "model": model,
            "candidates_returned": candidates_returned,
            "total_tokens": total_tokens,
            "estimated_cost_usd": round(estimated_cost_usd, 6),
        },
    )


def log_repair_started(
    finding_id: str,
    candidate_id: str,
    repair_round: int,
    validator_feedback_keys: list[str],
) -> None:
    logger.info(
        "llm_repair_started",
        extra={
            "event": "llm_repair_started",
            "finding_id": finding_id,
            "candidate_id": candidate_id,
            "repair_round": repair_round,
            "feedback_keys": validator_feedback_keys,
        },
    )


def log_repair_completed(
    finding_id: str,
    candidate_id: str,
    repair_round: int,
    success: bool,
) -> None:
    logger.info(
        "llm_repair_completed",
        extra={
            "event": "llm_repair_completed",
            "finding_id": finding_id,
            "candidate_id": candidate_id,
            "repair_round": repair_round,
            "success": success,
        },
    )


def log_budget_exceeded(
    finding_id: str,
    reason: str,
    total_tokens: int,
    estimated_cost_usd: float,
) -> None:
    logger.warning(
        "llm_budget_exceeded",
        extra={
            "event": "llm_budget_exceeded",
            "finding_id": finding_id,
            "reason": reason,
            "total_tokens": total_tokens,
            "estimated_cost_usd": round(estimated_cost_usd, 6),
        },
    )


def log_candidate_rejected(
    finding_id: str,
    candidate_id: str,
    reasons: list[str],
) -> None:
    logger.debug(
        "llm_candidate_rejected",
        extra={
            "event": "llm_candidate_rejected",
            "finding_id": finding_id,
            "candidate_id": candidate_id,
            "reasons": reasons,
        },
    )


def log_candidate_selected(
    finding_id: str,
    candidate_id: str,
    confidence: float,
    repair_round: int,
) -> None:
    logger.info(
        "llm_candidate_selected",
        extra={
            "event": "llm_candidate_selected",
            "finding_id": finding_id,
            "candidate_id": candidate_id,
            "confidence": round(confidence, 4),
            "repair_round": repair_round,
        },
    )


def log_safety_failure(finding_id: str, candidate_id: str, reasons: list[str]) -> None:
    logger.warning(
        "llm_safety_failure",
        extra={
            "event": "llm_safety_failure",
            "finding_id": finding_id,
            "candidate_id": candidate_id,
            "reasons": reasons,
        },
    )


def redact_for_log(value: Any, max_len: int = 80) -> str:
    """Truncate a value for safe logging (no source code, no secrets)."""
    s = str(value)
    if len(s) > max_len:
        return s[:max_len] + "...[truncated]"
    return s
