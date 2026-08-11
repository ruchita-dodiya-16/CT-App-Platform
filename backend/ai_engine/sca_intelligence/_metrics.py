# SCA v2.5 - Spec §17a.4 AI metrics allowlist
from __future__ import annotations

import logging
from typing import Mapping

_logger = logging.getLogger(__name__)

METRIC_NAMES = {
    "sca_ai_invocations_total",
    "sca_ai_latency_ms",
    "sca_ai_tokens_total",
    "sca_ai_envelope_rejected_total",
    "sca_ai_remediation_candidates_verified_total",
    "sca_ai_copilot_questions_total",
    "sca_ai_kill_switch_active",
    "sca_ai_cost_governor_blocked_total",
    "sca_ai_cost_governor_unavailable_total",
}


def emit_metric(name: str, value: float = 1.0, labels: Mapping[str, str] | None = None) -> None:
    if name not in METRIC_NAMES:
        return
    _logger.debug("sca_ai.metric name=%s value=%s labels=%s", name, value, dict(labels or {}))
