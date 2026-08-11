"""Pure per-change production readiness scorer."""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Literal

from brain_core.atoms.readiness import (
    ReadinessContradiction,
    ReadinessPrecedent,
    ReadinessReason,
)
from pydantic import BaseModel, ConfigDict, Field

from linkers.metrics import (
    READINESS_BAND_TOTAL,
    READINESS_COMPUTE_SECONDS,
    READINESS_DEGRADED_TOTAL,
)
from linkers.neo4j_client import neo

log = logging.getLogger(__name__)

WEIGHT_KEYS: tuple[str, ...] = (
    "plan_check",
    "ci",
    "risk",
    "human_review",
    "precedent",
    "rollback",
    "antipattern",
    "service_crit",
    "agent_track",
)

DEFAULT_WEIGHTS: dict[str, float] = {
    "plan_check": 0.16,
    "ci": 0.13,
    "risk": 0.12,
    "human_review": 0.10,
    "precedent": 0.12,
    "rollback": 0.08,
    "antipattern": 0.08,
    "service_crit": 0.09,
    "agent_track": 0.12,
}
if abs(sum(DEFAULT_WEIGHTS.values()) - 1.0) > 1e-9:
    raise RuntimeError("DEFAULT_WEIGHTS must sum to 1.0")

SEVERITY_WEIGHT: dict[str, float] = {
    "critical": 1.0,
    "high": 0.5,
    "medium": 0.2,
    "low": 0.05,
}
RISK_BURDEN_DIVISOR = 5.0
ROLLBACK_DIVISOR = 3.0
ANTIPATTERN_DIVISOR = 3.0
BLAST_RADIUS_DECAY = 50.0
CRITICALITY_MAP: dict[str, float] = {
    "tier_0": 0.4,
    "tier_1": 0.6,
    "tier_2": 0.8,
    "tier_3": 1.0,
}
AGENT_BLOCK_RATE_DIVISOR = 0.30
AGENT_NEW_SHRINK_TARGET = 0.60
AGENT_NEW_SHRINK_N = 10
PRECEDENT_NULL_PRIOR = 0.85
HUMAN_REVIEW_NULL_PRIOR = 0.5
KNN_K = 10
KNN_MIN_SIM = 0.7
FRESHNESS_HALF_LIFE_S = 14 * 24 * 3600
EFFECTIVE_WEIGHT_FLOOR = 0.5
CONFIDENCE_FLOOR_W_LOW = 0.5
CONFIDENCE_LOG_DIVISOR = 2.0
EPSILON = 1e-3
READY_SCORE_THRESHOLD = 80
BLOCKED_SCORE_THRESHOLD = 60
READY_CONFIDENCE_THRESHOLD = 0.6
BLOCKED_CONFIDENCE_THRESHOLD = 0.3
REASONS_TOP_NEGATIVE = 5
REASONS_TOP_POSITIVE = 3
EVIDENCE_ATOM_IDS_MAX = 64
PRECEDENTS_MAX = 5


@dataclass(frozen=True)
class NeoRollup:
    change_id: str
    org_id: int
    n_plan_total: int = 0
    n_plan_pass: int = 0
    plan_last_event_at: datetime | None = None
    repo_ci_enabled: bool = True
    n_ci_runs: int = 0
    sum_passed: int = 0
    sum_total: int = 0
    max_duration_s: int = 0
    ci_last_event_at: datetime | None = None
    ci_run_ids: list[str] = field(default_factory=list)
    risks: list[dict[str, Any]] = field(default_factory=list)
    risk_last_event_at: datetime | None = None
    n_actions: int = 0
    n_reviewed: int = 0
    review_last_event_at: datetime | None = None
    precedents: list[dict[str, Any]] = field(default_factory=list)
    precedent_last_event_at: datetime | None = None
    n_rollbacks_window: int = 0
    rollback_last_event_at: datetime | None = None
    n_antipattern_matches: int = 0
    antipattern_last_event_at: datetime | None = None
    criticality: str | None = None
    criticality_present: bool = False
    blast_radius: int = 0
    service_last_event_at: datetime | None = None
    n_services_touched: int = 0
    agent_kind: str = "human"
    human_in_the_loop: bool = False
    n_agent_actions: int = 0
    n_agent_verifications: int = 0
    n_block_verifications: int = 0
    agent_last_event_at: datetime | None = None
    recent_high_incident_overlap: bool = False
    recent_high_incident_atom_ids: list[str] = field(default_factory=list)
    new_high_threat_overlap: bool = False
    new_high_threat_atom_ids: list[str] = field(default_factory=list)
    precedence_atom_ids: list[str] = field(default_factory=list)
    n_files_changed: int = 0
    loc_changed: int = 0


class ReadinessComponents(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    plan_check: float = Field(ge=0.0, le=1.0)
    ci: float = Field(ge=0.0, le=1.0)
    risk: float = Field(ge=0.0, le=1.0)
    human_review: float = Field(ge=0.0, le=1.0)
    precedent: float = Field(ge=0.0, le=1.0)
    rollback: float = Field(ge=0.0, le=1.0)
    antipattern: float = Field(ge=0.0, le=1.0)
    service_crit: float = Field(ge=0.0, le=1.0)
    agent_track: float = Field(ge=0.0, le=1.0)
    sample_sizes: dict[str, int]


class ReadinessResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    score: int = Field(ge=0, le=100)
    score_unit: float = Field(ge=0.0, le=1.0)
    band: Literal["ready", "warn", "blocked"]
    confidence: float = Field(ge=0.0, le=1.0)
    components: ReadinessComponents
    weights: dict[str, float]
    weights_version: str
    freshness: dict[str, float]
    presence: dict[str, bool]
    reasons: list[ReadinessReason]
    contradictions: list[ReadinessContradiction]
    precedent_change_ids: list[str]
    evidence_atom_ids: list[str]
    evidence_atom_ids_truncated: bool
    evidence_atom_count: int
    missing_signals: list[str]
    degraded: bool
    compute_latency_ms: int


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _as_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    to_native = getattr(value, "to_native", None)
    if callable(to_native):
        try:
            native_value = to_native()
        except Exception:
            native_value = None
        if native_value is not None and native_value is not value:
            return _as_utc(native_value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            return None
    return None


def _freshness(now: datetime, last_event_at: datetime | None) -> float:
    if last_event_at is None:
        return 0.0
    age_s = max(0.0, (now - last_event_at).total_seconds())
    return _clamp01(math.exp(-age_s / FRESHNESS_HALF_LIFE_S))


def _band(score: int, confidence: float, has_critical_risk: bool) -> str:
    if has_critical_risk:
        return "blocked"
    if score < BLOCKED_SCORE_THRESHOLD or confidence < BLOCKED_CONFIDENCE_THRESHOLD:
        return "blocked"
    if score < READY_SCORE_THRESHOLD or confidence < READY_CONFIDENCE_THRESHOLD:
        return "warn"
    return "ready"


def _default_weights_loader(org_id: int) -> tuple[dict[str, float], str]:
    _ = org_id
    return dict(DEFAULT_WEIGHTS), "prs_v2"


def _sample_sizes(counts: NeoRollup) -> dict[str, int]:
    return {
        "n_plan_checks": counts.n_plan_total,
        "n_ci_runs": counts.n_ci_runs,
        "n_risks": len(counts.risks),
        "n_actions": counts.n_actions,
        "n_precedents": len(counts.precedents),
        "n_rollbacks_window": counts.n_rollbacks_window,
        "n_antipattern_matches": counts.n_antipattern_matches,
        "n_services_touched": counts.n_services_touched,
        "n_agent_actions": counts.n_agent_actions,
    }


def _build_reason(
    *,
    code: Any,
    severity: str,
    polarity: str,
    weight_contrib: float,
    evidence: str,
    atom_ids: list[str] | None = None,
    similar_change_id: str | None = None,
) -> ReadinessReason:
    return ReadinessReason(
        code=code,
        severity=severity,  # type: ignore[arg-type]
        polarity=polarity,  # type: ignore[arg-type]
        weight_contrib=_clamp01(weight_contrib),
        evidence=evidence[:240],
        atom_ids=list(atom_ids or []),
        similar_change_id=similar_change_id,
    )


def score_components(
    counts: NeoRollup,
    *,
    weights: dict[str, float] = DEFAULT_WEIGHTS,
    weights_version: str,
    now: datetime,
) -> ReadinessResult:
    started = time.perf_counter()
    sample_sizes = _sample_sizes(counts)

    plan_check = counts.n_plan_pass / max(1, counts.n_plan_total)

    if counts.repo_ci_enabled and counts.n_ci_runs == 0:
        ci = 0.0
        ci_presence = True
    else:
        ci = counts.sum_passed / max(1, counts.sum_total) if counts.n_ci_runs else 0.0
        ci_presence = counts.n_ci_runs > 0

    risk_burden = sum(
        SEVERITY_WEIGHT.get(str(r.get("severity", "low")).lower(), 0.05)
        for r in counts.risks
    )
    risk = max(0.0, 1.0 - min(1.0, risk_burden / RISK_BURDEN_DIVISOR))

    if counts.n_actions == 0:
        human_review = HUMAN_REVIEW_NULL_PRIOR
        human_review_presence = False
    else:
        human_review = counts.n_reviewed / max(1, counts.n_actions)
        human_review_presence = True

    if counts.precedents:
        incident_precedents = sum(
            1 for precedent in counts.precedents if precedent.get("outcome") == "incident"
        )
        precedent = 1.0 - (incident_precedents / max(1, len(counts.precedents)))
        precedent_presence = True
    else:
        precedent = PRECEDENT_NULL_PRIOR
        precedent_presence = False

    rollback = 1.0 - min(1.0, counts.n_rollbacks_window / ROLLBACK_DIVISOR)
    rollback_presence = counts.n_rollbacks_window > 0

    antipattern = 1.0 - min(1.0, counts.n_antipattern_matches / ANTIPATTERN_DIVISOR)
    antipattern_presence = counts.n_antipattern_matches > 0

    if counts.criticality_present and counts.criticality:
        service_crit = _clamp01(
            CRITICALITY_MAP.get(counts.criticality, 0.6)
            * math.exp(-counts.blast_radius / BLAST_RADIUS_DECAY)
        )
        service_presence = True
    else:
        service_crit = 0.0
        service_presence = False

    if counts.agent_kind == "human":
        agent_track = 1.0
    else:
        block_rate = counts.n_block_verifications / max(1, counts.n_agent_verifications)
        if counts.n_agent_verifications < AGENT_NEW_SHRINK_N:
            agent_track = _clamp01(
                AGENT_NEW_SHRINK_TARGET
                + (1.0 - (block_rate / AGENT_BLOCK_RATE_DIVISOR))
                * (counts.n_agent_verifications / AGENT_NEW_SHRINK_N)
                * 0.4
            )
        else:
            agent_track = 1.0 - min(1.0, block_rate / AGENT_BLOCK_RATE_DIVISOR)
    agent_presence = True

    component_values = {
        "plan_check": _clamp01(plan_check),
        "ci": _clamp01(ci),
        "risk": _clamp01(risk),
        "human_review": _clamp01(human_review),
        "precedent": _clamp01(precedent),
        "rollback": _clamp01(rollback),
        "antipattern": _clamp01(antipattern),
        "service_crit": _clamp01(service_crit),
        "agent_track": _clamp01(agent_track),
    }
    presence = {
        "plan_check": counts.n_plan_total > 0,
        "ci": ci_presence,
        "risk": len(counts.risks) > 0,
        "human_review": human_review_presence,
        "precedent": precedent_presence,
        "rollback": rollback_presence,
        "antipattern": antipattern_presence,
        "service_crit": service_presence,
        "agent_track": agent_presence,
    }
    freshness = {
        "plan_check": _freshness(now, counts.plan_last_event_at),
        "ci": _freshness(now, counts.ci_last_event_at),
        "risk": _freshness(now, counts.risk_last_event_at),
        "human_review": _freshness(now, counts.review_last_event_at),
        "precedent": _freshness(now, counts.precedent_last_event_at),
        "rollback": _freshness(now, counts.rollback_last_event_at),
        "antipattern": _freshness(now, counts.antipattern_last_event_at),
        "service_crit": _freshness(now, counts.service_last_event_at),
        "agent_track": _freshness(now, counts.agent_last_event_at),
    }
    if counts.agent_kind != "human" and counts.n_agent_verifications < AGENT_NEW_SHRINK_N:
        freshness["agent_track"] *= 0.5

    effective_weights = {
        key: weights[key] * int(presence[key]) * freshness[key] for key in WEIGHT_KEYS
    }
    total_effective_weight = sum(effective_weights.values())
    score_unit = (
        sum(effective_weights[key] * component_values[key] for key in WEIGHT_KEYS)
        / max(total_effective_weight, EPSILON)
    )
    score = round(score_unit * 100)
    sample_size_score = _clamp01(
        math.log10(1 + sum(sample_sizes.values())) / CONFIDENCE_LOG_DIVISOR
    )
    present_freshness = [freshness[key] for key in WEIGHT_KEYS if presence[key]]
    freshness_score = (
        sum(present_freshness) / max(1, len(present_freshness)) if present_freshness else 0.0
    )
    confidence = (
        2 * sample_size_score * freshness_score
        / max(EPSILON, sample_size_score + freshness_score)
        if sample_size_score or freshness_score
        else 0.0
    )
    if total_effective_weight < EFFECTIVE_WEIGHT_FLOOR:
        confidence = min(confidence, CONFIDENCE_FLOOR_W_LOW)

    reasons: list[ReadinessReason] = []
    contradictions: list[ReadinessContradiction] = []
    precedents = [
        ReadinessPrecedent(
            change_id=str(item.get("change_id")),
            similarity=float(item.get("similarity", 0.0)),
            outcome=str(item.get("outcome", "unknown")),  # type: ignore[arg-type]
        )
        for item in counts.precedents[:PRECEDENTS_MAX]
        if item.get("change_id")
    ]

    if counts.repo_ci_enabled and counts.n_ci_runs == 0:
        reasons.append(
            _build_reason(
                code="ci_missing_for_change",
                severity="high",
                polarity="negative",
                weight_contrib=weights["ci"],
                evidence="CI is required for this repo but no completed CI run was found for the change.",
                atom_ids=counts.ci_run_ids,
            )
        )
    elif not counts.repo_ci_enabled:
        reasons.append(
            _build_reason(
                code="ci_not_configured",
                severity="low",
                polarity="negative",
                weight_contrib=weights["ci"] * 0.2,
                evidence="CI is not configured for this repository.",
            )
        )

    if not counts.criticality_present:
        reasons.append(
            _build_reason(
                code="service_criticality_missing",
                severity="high",
                polarity="negative",
                weight_contrib=weights["service_crit"],
                evidence="Service criticality is missing for at least one affected service.",
            )
        )

    if not counts.precedents:
        reasons.append(
            _build_reason(
                code="novel_change_low_precedent_evidence",
                severity="low",
                polarity="negative",
                weight_contrib=weights["precedent"] * (1.0 - component_values["precedent"]),
                evidence="No sufficiently similar precedent changes were found for this change.",
            )
        )

    if counts.n_rollbacks_window > 0:
        reasons.append(
            _build_reason(
                code="rollback_history_in_window",
                severity="high" if counts.n_rollbacks_window > 1 else "medium",
                polarity="negative",
                weight_contrib=weights["rollback"] * (1.0 - component_values["rollback"]),
                evidence=f"{counts.n_rollbacks_window} rollback events were found in the trailing 90-day overlap window.",
            )
        )

    if counts.n_antipattern_matches > 0:
        reasons.append(
            _build_reason(
                code="repeated_antipattern_detected",
                severity="medium",
                polarity="negative",
                weight_contrib=weights["antipattern"] * (1.0 - component_values["antipattern"]),
                evidence=f"{counts.n_antipattern_matches} repeated anti-pattern matches were found on overlapping paths.",
            )
        )

    if counts.n_actions > 0 and human_review < 0.7:
        reasons.append(
            _build_reason(
                code="human_review_coverage_low",
                severity="medium",
                polarity="negative",
                weight_contrib=weights["human_review"] * (1.0 - component_values["human_review"]),
                evidence=f"Human review coverage is {human_review:.3f} across action-bearing atoms.",
            )
        )

    if counts.agent_kind != "human" and counts.n_agent_verifications < AGENT_NEW_SHRINK_N:
        reasons.append(
            _build_reason(
                code="ai_generated_no_track_record",
                severity="low",
                polarity="negative",
                weight_contrib=weights["agent_track"] * (1.0 - component_values["agent_track"]),
                evidence="The authoring agent has insufficient 60-day verification history; a shrunk prior is in use.",
            )
        )

    if counts.agent_kind != "human" and counts.criticality == "tier_0" and not counts.human_in_the_loop:
        reasons.append(
            _build_reason(
                code="tier0_autonomous_block",
                severity="critical",
                polarity="negative",
                weight_contrib=weights["service_crit"],
                evidence="Tier-0 service changes authored autonomously without human-in-the-loop are blocked.",
            )
        )

    if counts.n_files_changed >= 200 or counts.loc_changed >= 5000:
        reasons.append(
            _build_reason(
                code="massive_refactor_blast_radius",
                severity="high",
                polarity="negative",
                weight_contrib=weights["service_crit"] * (1.0 - component_values["service_crit"]),
                evidence="The change exceeds the blast-radius threshold for files changed or lines changed.",
            )
        )

    for risk_item in counts.risks:
        severity = str(risk_item.get("severity", "low")).lower()
        if severity == "critical" and bool(risk_item.get("kev_match")):
            reasons.append(
                _build_reason(
                    code="kev_match",
                    severity="critical",
                    polarity="negative",
                    weight_contrib=weights["risk"],
                    evidence=str(risk_item.get("evidence") or "Known exploited risk introduced by this change."),
                    atom_ids=[str(risk_item.get("atom_id"))] if risk_item.get("atom_id") else [],
                )
            )
            break

    if counts.recent_high_incident_overlap and component_values["ci"] >= 0.9:
        contradictions.append(
            ReadinessContradiction(
                between=["ci", "incidents"],
                note="High CI success conflicts with a recent high-severity overlapping incident.",
                atom_ids=list(counts.recent_high_incident_atom_ids),
                hard=True,
            )
        )
    if counts.new_high_threat_overlap and component_values["precedent"] >= 0.9:
        contradictions.append(
            ReadinessContradiction(
                between=["precedent", "threats"],
                note="Clean precedent priors conflict with new high-severity threats on overlapping paths.",
                atom_ids=list(counts.new_high_threat_atom_ids),
                hard=False,
            )
        )
    if contradictions:
        worst = "high" if any(item.hard for item in contradictions) else "medium"
        reasons.append(
            _build_reason(
                code="contradiction_detected",
                severity=worst,
                polarity="negative",
                weight_contrib=max(weights["ci"], weights["precedent"]),
                evidence=contradictions[0].note,
                atom_ids=contradictions[0].atom_ids,
            )
        )

    if component_values["ci"] >= 0.9 and counts.n_ci_runs > 0:
        reasons.append(
            _build_reason(
                code="ci_pass_rate_high",
                severity="low",
                polarity="positive",
                weight_contrib=weights["ci"] * component_values["ci"],
                evidence=f"CI pass rate is {component_values['ci']:.3f} across completed runs.",
                atom_ids=counts.ci_run_ids[:5],
            )
        )
    if component_values["precedent"] >= 0.9 and counts.precedents:
        lead = counts.precedents[0]
        reasons.append(
            _build_reason(
                code="precedent_clean_high",
                severity="low",
                polarity="positive",
                weight_contrib=weights["precedent"] * component_values["precedent"],
                evidence="Similar precedent changes were predominantly clean.",
                similar_change_id=str(lead.get("change_id")) if lead.get("change_id") else None,
            )
        )
    if component_values["plan_check"] >= 0.9 and counts.n_plan_total > 0:
        reasons.append(
            _build_reason(
                code="policy_pass_high",
                severity="low",
                polarity="positive",
                weight_contrib=weights["plan_check"] * component_values["plan_check"],
                evidence="Plan and policy checks are passing at a high rate for this change.",
            )
        )
    if component_values["human_review"] >= 0.99 and counts.n_actions > 0:
        reasons.append(
            _build_reason(
                code="human_review_complete",
                severity="low",
                polarity="positive",
                weight_contrib=weights["human_review"] * component_values["human_review"],
                evidence="Human review coverage is complete for action-bearing atoms.",
            )
        )
    if counts.agent_kind != "human" and component_values["agent_track"] >= 0.9:
        reasons.append(
            _build_reason(
                code="agent_track_record_high",
                severity="low",
                polarity="positive",
                weight_contrib=weights["agent_track"] * component_values["agent_track"],
                evidence="The authoring agent has a strong 60-day verification track record.",
            )
        )

    has_critical_risk = any(reason.severity == "critical" for reason in reasons)
    band = _band(score, confidence, has_critical_risk)
    if total_effective_weight < EFFECTIVE_WEIGHT_FLOOR and band == "ready":
        band = "warn"
    if counts.n_rollbacks_window > 1 and band == "ready":
        band = "warn"
    if any(item.hard for item in contradictions) and band == "ready":
        band = "warn"
    if not counts.criticality_present and band == "ready":
        band = "warn"
    if counts.repo_ci_enabled and counts.n_ci_runs == 0 and band == "ready":
        band = "warn"
    total_evidence = sum(sample_sizes.values())
    if total_evidence < 3 and band == "ready":
        band = "warn"
        reasons.append(
            _build_reason(
                code="low_confidence_blocked",
                severity="medium",
                polarity="negative",
                weight_contrib=0.0,
                evidence=f"Insufficient evidence ({total_evidence} signals) to confirm readiness.",
            )
        )
    if band == "blocked" and confidence < BLOCKED_CONFIDENCE_THRESHOLD:
        reasons.append(
            _build_reason(
                code="low_confidence_blocked",
                severity="medium",
                polarity="negative",
                weight_contrib=0.0,
                evidence=f"Confidence is {confidence:.3f}, below the blocked threshold.",
            )
        )

    negative = [reason for reason in reasons if reason.polarity == "negative"][:REASONS_TOP_NEGATIVE]
    positive = [reason for reason in reasons if reason.polarity == "positive"][:REASONS_TOP_POSITIVE]
    all_reasons = negative + positive

    evidence_atom_ids: list[str] = []
    for item in all_reasons:
        for atom_id in item.atom_ids:
            if atom_id and atom_id not in evidence_atom_ids:
                evidence_atom_ids.append(atom_id)
    for contradiction in contradictions:
        for atom_id in contradiction.atom_ids:
            if atom_id and atom_id not in evidence_atom_ids:
                evidence_atom_ids.append(atom_id)
    for precedent_item in precedents:
        if precedent_item.change_id not in evidence_atom_ids:
            evidence_atom_ids.append(precedent_item.change_id)
    total_evidence_atom_count = len(evidence_atom_ids)
    evidence_atom_ids_truncated = total_evidence_atom_count > EVIDENCE_ATOM_IDS_MAX
    evidence_atom_ids = evidence_atom_ids[:EVIDENCE_ATOM_IDS_MAX]

    degraded = (not counts.criticality_present) or (
        counts.repo_ci_enabled and counts.n_ci_runs == 0
    )
    if degraded:
        reason_key = (
            "service_criticality_missing"
            if not counts.criticality_present
            else "ci_missing_for_change"
        )
        READINESS_DEGRADED_TOTAL.labels(reason_key).inc()

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return ReadinessResult(
        score=score,
        score_unit=_clamp01(score_unit),
        band=band,
        confidence=_clamp01(confidence),
        components=ReadinessComponents(
            **component_values,
            sample_sizes=sample_sizes,
        ),
        weights=dict(weights),
        weights_version=weights_version,
        freshness={key: _clamp01(value) for key, value in freshness.items()},
        presence=presence,
        reasons=all_reasons[: REASONS_TOP_NEGATIVE + REASONS_TOP_POSITIVE],
        contradictions=contradictions,
        precedent_change_ids=[item.change_id for item in precedents],
        evidence_atom_ids=evidence_atom_ids,
        evidence_atom_ids_truncated=evidence_atom_ids_truncated,
        evidence_atom_count=total_evidence_atom_count,
        missing_signals=[key for key, value in presence.items() if not value],
        degraded=degraded,
        compute_latency_ms=elapsed_ms,
    )


def _coerce_rollup(row: dict[str, Any], *, change_id: str, org_id: int) -> NeoRollup:
    return NeoRollup(
        change_id=change_id,
        org_id=org_id,
        n_plan_total=int(row.get("n_plan_total") or 0),
        n_plan_pass=int(row.get("n_plan_pass") or 0),
        plan_last_event_at=_as_utc(row.get("plan_last_event_at")),
        repo_ci_enabled=bool(row.get("repo_ci_enabled", True)),
        n_ci_runs=int(row.get("n_ci_runs") or 0),
        sum_passed=int(row.get("sum_passed") or 0),
        sum_total=int(row.get("sum_total") or 0),
        max_duration_s=int(row.get("max_duration_s") or 0),
        ci_last_event_at=_as_utc(row.get("ci_last_event_at")),
        ci_run_ids=[str(item) for item in row.get("ci_run_ids") or [] if item],
        risks=list(row.get("risks") or []),
        risk_last_event_at=_as_utc(row.get("risk_last_event_at")),
        n_actions=int(row.get("n_actions") or 0),
        n_reviewed=int(row.get("n_reviewed") or 0),
        review_last_event_at=_as_utc(row.get("review_last_event_at")),
        precedents=list(row.get("precedents") or []),
        precedent_last_event_at=_as_utc(row.get("precedent_last_event_at")),
        n_rollbacks_window=int(row.get("n_rollbacks_window") or 0),
        rollback_last_event_at=_as_utc(row.get("rollback_last_event_at")),
        n_antipattern_matches=int(row.get("n_antipattern_matches") or 0),
        antipattern_last_event_at=_as_utc(row.get("antipattern_last_event_at")),
        criticality=row.get("criticality"),
        criticality_present=bool(row.get("criticality_present")),
        blast_radius=int(row.get("blast_radius") or 0),
        service_last_event_at=_as_utc(row.get("service_last_event_at")),
        n_services_touched=int(row.get("n_services_touched") or 0),
        agent_kind=str(row.get("agent_kind") or "human"),
        human_in_the_loop=bool(row.get("human_in_the_loop")),
        n_agent_actions=int(row.get("n_agent_actions") or 0),
        n_agent_verifications=int(row.get("n_agent_verifications") or 0),
        n_block_verifications=int(row.get("n_block_verifications") or 0),
        agent_last_event_at=_as_utc(row.get("agent_last_event_at")),
        recent_high_incident_overlap=bool(row.get("recent_high_incident_overlap")),
        recent_high_incident_atom_ids=[
            str(item) for item in row.get("recent_high_incident_atom_ids") or [] if item
        ],
        new_high_threat_overlap=bool(row.get("new_high_threat_overlap")),
        new_high_threat_atom_ids=[
            str(item) for item in row.get("new_high_threat_atom_ids") or [] if item
        ],
        precedence_atom_ids=[
            str(item) for item in row.get("precedence_atom_ids") or [] if item
        ],
        n_files_changed=int(row.get("n_files_changed") or 0),
        loc_changed=int(row.get("loc_changed") or 0),
    )


async def compute_for_change(
    change_id: str,
    org_id: int,
    *,
    weights: dict[str, float] | None = None,
    weights_version: str | None = None,
    now_fn: Callable[[], datetime] | None = None,
    weights_loader: Callable[[int], tuple[dict[str, float], str]] | None = None,
    neo_client: Any | None = None,
) -> ReadinessResult:
    started = time.perf_counter()
    now = (now_fn or (lambda: datetime.now(UTC)))()
    loader = weights_loader or _default_weights_loader
    resolved_weights, resolved_version = (
        (dict(weights), weights_version or "prs_v2")
        if weights is not None
        else loader(org_id)
    )
    client = neo_client or neo

    cypher = """
    MATCH (c:Atom {id: $change_id, org_id: $org_id, type: 'change'})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS cp
    OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(plan:Atom {type: 'governance_trace'})
    WITH c, cp, collect(plan) AS plans
    OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(ci:Atom {type: 'governance_trace'})
    WHERE apoc.convert.fromJsonMap(coalesce(ci.payload, '{}')).ci_run_id IS NOT NULL
       OR apoc.convert.fromJsonMap(coalesce(ci.payload, '{}')).pipeline IS NOT NULL
    WITH c, cp, plans, collect(ci) AS cis
    OPTIONAL MATCH (c)-[:INTRODUCES_RISK]->(risk:Atom)
    WITH c, cp, plans, cis, collect(DISTINCT risk) AS risks
    OPTIONAL MATCH (c)-[:HAS_DECISION|INCLUDES_CODE]->(act:Atom)
    WITH c, cp, plans, cis, risks, collect(DISTINCT act) AS actions
    OPTIONAL MATCH (c)-[:HAS_REVIEW]->(review:Atom)
    WITH c, cp, plans, cis, risks, actions, collect(DISTINCT review) AS reviews
    OPTIONAL MATCH (c)-[sim:SIMILAR_CHANGE]->(precedent:Atom {type:'change'})
    WHERE coalesce(sim.similarity, 0.0) >= $min_sim
    WITH c, cp, plans, cis, risks, actions, reviews,
         collect(DISTINCT {
            change_id: precedent.id,
            similarity: coalesce(sim.similarity, 0.0),
            outcome: CASE
                WHEN exists((precedent)-[:CAUSED_INCIDENT]->(:Atom {type:'incident'})) THEN 'incident'
                WHEN exists((:Atom)-[:ROLLBACK_OF]->(precedent)) THEN 'rollback'
                ELSE 'clean'
            END
         })[..$knn_k] AS precedents
    OPTIONAL MATCH (rb_src:Atom)-[:ROLLBACK_OF]->(rb_dst:Atom {id: $change_id, org_id: $org_id, type:'change'})
    WHERE rb_src.org_id = $org_id AND rb_src.event_time >= datetime() - duration({days: 90})
    WITH c, cp, plans, cis, risks, actions, reviews, precedents,
         collect(DISTINCT rb_src) AS rollbacks
    OPTIONAL MATCH (c)-[:INTRODUCES_RISK]->(th:Atom {type:'threat'})
    WITH c, cp, plans, cis, risks, actions, reviews, precedents, rollbacks,
         collect(DISTINCT th) AS threats
    OPTIONAL MATCH (c)-[:INCLUDES_CODE]->(code:Atom {type:'code'})
    WITH c, cp, plans, cis, risks, actions, reviews, precedents, rollbacks, threats,
         collect(DISTINCT code) AS codes
    OPTIONAL MATCH (svc:Atom {type:'service', org_id: $org_id})
    WHERE svc.id IN coalesce(apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')), [])
       OR svc.name IN coalesce(apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')), [])
    WITH c, cp, plans, cis, risks, actions, reviews, precedents, rollbacks, threats, codes,
         collect(DISTINCT svc) AS services
    OPTIONAL MATCH (agent:Atom {type:'agent', org_id:$org_id})<-[:PRODUCED_BY_AGENT]-(:Atom {change_id:$change_id, org_id:$org_id})
    WITH c, cp, plans, cis, risks, actions, reviews, precedents, rollbacks, threats, codes, services,
         head(collect(DISTINCT agent)) AS agent
    OPTIONAL MATCH (v:Atom {type:'verification', org_id:$org_id})
    WHERE apoc.convert.fromJsonMap(coalesce(v.payload, '{}')).agent_id = coalesce(agent.name, agent.id)
      AND v.event_time >= datetime() - duration({days: 60})
    WITH c, cp, plans, cis, risks, actions, reviews, precedents, rollbacks, threats, codes, services, agent,
         collect(v) AS verifs
    RETURN
      size(plans) AS n_plan_total,
      size([p IN plans WHERE apoc.convert.fromJsonMap(coalesce(p.payload, '{}')).verdict = 'pass']) AS n_plan_pass,
      apoc.coll.max([p IN plans WHERE p IS NOT NULL AND p.event_time IS NOT NULL | p.event_time]) AS plan_last_event_at,
      coalesce(cp.repo_ci_enabled, true) AS repo_ci_enabled,
      size(cis) AS n_ci_runs,
      reduce(total = 0, item IN cis | total + toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(item.payload, '{}')).passed, 0))) AS sum_passed,
      reduce(total = 0, item IN cis | total + toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(item.payload, '{}')).total, 0))) AS sum_total,
      reduce(mx = 0, item IN cis | CASE
        WHEN toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(item.payload, '{}')).duration_s, 0)) > mx
        THEN toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(item.payload, '{}')).duration_s, 0))
        ELSE mx END) AS max_duration_s,
      apoc.coll.max([ci IN cis WHERE ci IS NOT NULL AND ci.event_time IS NOT NULL | ci.event_time]) AS ci_last_event_at,
      [ci IN cis WHERE apoc.convert.fromJsonMap(coalesce(ci.payload, '{}')).ci_run_id IS NOT NULL | apoc.convert.fromJsonMap(coalesce(ci.payload, '{}')).ci_run_id] AS ci_run_ids,
      [risk IN risks WHERE risk IS NOT NULL | {
        atom_id: risk.id,
        severity: coalesce(risk.severity, apoc.convert.fromJsonMap(coalesce(risk.payload, '{}')).severity, 'low'),
        kev_match: coalesce(apoc.convert.fromJsonMap(coalesce(risk.payload, '{}')).kev_match, false),
        evidence: coalesce(apoc.convert.fromJsonMap(coalesce(risk.payload, '{}')).title, risk.summary, risk.evidence)
      }] AS risks,
      apoc.coll.max([risk IN risks WHERE risk IS NOT NULL AND risk.event_time IS NOT NULL | risk.event_time]) AS risk_last_event_at,
      size(actions) AS n_actions,
      CASE WHEN size(actions) = 0 THEN 0 ELSE size(reviews) END AS n_reviewed,
      apoc.coll.max([review IN reviews WHERE review IS NOT NULL AND review.event_time IS NOT NULL | review.event_time]) AS review_last_event_at,
      precedents AS precedents,
      datetime() AS precedent_last_event_at,
      size(rollbacks) AS n_rollbacks_window,
      apoc.coll.max([rb IN rollbacks WHERE rb IS NOT NULL AND rb.event_time IS NOT NULL | rb.event_time]) AS rollback_last_event_at,
      size(threats) AS n_antipattern_matches,
      apoc.coll.max([th IN threats WHERE th IS NOT NULL AND th.event_time IS NOT NULL | th.event_time]) AS antipattern_last_event_at,
      head([svc IN services WHERE svc IS NOT NULL | coalesce(apoc.convert.fromJsonMap(coalesce(svc.payload, '{}')).criticality, null)]) AS criticality,
      any(svc IN services WHERE apoc.convert.fromJsonMap(coalesce(svc.payload, '{}')).criticality IS NOT NULL) AS criticality_present,
      size(codes) AS blast_radius,
      datetime() AS service_last_event_at,
      size(services) AS n_services_touched,
      coalesce(apoc.convert.fromJsonMap(coalesce(agent.payload, '{}')).kind, 'human') AS agent_kind,
      coalesce(apoc.convert.fromJsonMap(coalesce(agent.payload, '{}')).human_in_the_loop, false) AS human_in_the_loop,
      size([x IN verifs WHERE x IS NOT NULL]) AS n_agent_actions,
      size([x IN verifs WHERE x IS NOT NULL]) AS n_agent_verifications,
      size([x IN verifs WHERE apoc.convert.fromJsonMap(coalesce(x.payload, '{}')).verdict = 'block']) AS n_block_verifications,
      apoc.coll.max([vf IN verifs WHERE vf IS NOT NULL AND vf.event_time IS NOT NULL | vf.event_time]) AS agent_last_event_at,
      false AS recent_high_incident_overlap,
      [] AS recent_high_incident_atom_ids,
      any(th IN threats WHERE coalesce(apoc.convert.fromJsonMap(coalesce(th.payload, '{}')).severity, 'low') IN ['high','critical']) AS new_high_threat_overlap,
      [th IN threats WHERE coalesce(apoc.convert.fromJsonMap(coalesce(th.payload, '{}')).severity, 'low') IN ['high','critical'] | th.id] AS new_high_threat_atom_ids,
      [p IN precedents | p.change_id] AS precedence_atom_ids,
      toInteger(coalesce(cp.n_files_changed, 0)) AS n_files_changed,
      toInteger(coalesce(cp.loc_changed, 0)) AS loc_changed
    """
    outcome = "success"
    try:
        rows = await client.run(
            cypher,
            {
                "change_id": change_id,
                "org_id": org_id,
                "min_sim": KNN_MIN_SIM,
                "knn_k": KNN_K,
            },
        )
        rollup = _coerce_rollup(rows[0] if rows else {}, change_id=change_id, org_id=org_id)
        result = score_components(
            rollup,
            weights=resolved_weights,
            weights_version=weights_version or resolved_version,
            now=now,
        )
        READINESS_BAND_TOTAL.labels(result.band, str(org_id)).inc()
        return result
    except Exception:
        outcome = "failure"
        log.exception(
            "linker.readiness.compute.error",
            extra={
                "feature": "per-change-production-readiness-score",
                "org_id": org_id,
                "change_id": change_id,
                "weights_version": weights_version or resolved_version,
            },
        )
        raise
    finally:
        elapsed = time.perf_counter() - started
        READINESS_COMPUTE_SECONDS.labels(str(org_id), "true" if outcome != "success" else "false").observe(
            elapsed
        )
        log.info(
            "linker.readiness.compute.end",
            extra={
                "feature": "per-change-production-readiness-score",
                "org_id": org_id,
                "change_id": change_id,
                "weights_version": weights_version or resolved_version,
                "outcome": outcome,
                "latency_ms": int(elapsed * 1000),
            },
        )
