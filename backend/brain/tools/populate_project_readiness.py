#!/usr/bin/env python3
"""Populate project readiness snapshots in postgres-brain and Neo4j."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
from neo4j import GraphDatabase

ORG_ID = 1
PROJECT_ID = "8"
BASE_DATE = datetime(2026, 5, 27, 12, 0, 0, tzinfo=UTC)
TIMELINE_SPAN_DAYS = 56  # 8 weeks ending at BASE_DATE
TIMELINE_POINTS = 30

# Target project rollup scores at each evenly spaced day (varied ~35–80).
PROJECT_ROLLUP_TARGETS = [
    36,
    38,
    41,
    44,
    48,
    52,
    55,
    58,
    54,
    50,
    46,
    42,
    38,
    35,
    37,
    40,
    43,
    47,
    51,
    55,
    58,
    62,
    66,
    70,
    74,
    78,
    80,
    76,
    72,
    70,
]

WEIGHTS = {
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

SAMPLE_SIZES = {
    "n_plan_checks": 3,
    "n_ci_runs": 8,
    "n_risks": 2,
    "n_actions": 14,
    "n_precedents": 6,
    "n_rollbacks_window": 1,
    "n_antipattern_matches": 2,
    "n_services_touched": 2,
    "n_agent_actions": 3,
}

FRESHNESS = {k: 0.82 for k in WEIGHTS}

REASON_TEMPLATES: dict[str, dict[str, Any]] = {
    "ci_pass_rate_high": {
        "code": "ci_pass_rate_high",
        "severity": "low",
        "polarity": "positive",
        "weight_contrib": 0.13,
        "evidence": "Required CI workflows passed on the latest commit.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "human_review_complete": {
        "code": "human_review_complete",
        "severity": "low",
        "polarity": "positive",
        "weight_contrib": 0.1,
        "evidence": "All required reviewers approved the current revision.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "precedent_clean_high": {
        "code": "precedent_clean_high",
        "severity": "low",
        "polarity": "positive",
        "weight_contrib": 0.12,
        "evidence": "Similar changes in this service merged without incident.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "policy_pass_high": {
        "code": "policy_pass_high",
        "severity": "low",
        "polarity": "positive",
        "weight_contrib": 0.16,
        "evidence": "Diff satisfies deployment and change-management policies.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "human_review_coverage_low": {
        "code": "human_review_coverage_low",
        "severity": "medium",
        "polarity": "negative",
        "weight_contrib": 0.1,
        "evidence": "Owner review coverage is below the threshold for this service tier.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "ci_missing_for_change": {
        "code": "ci_missing_for_change",
        "severity": "high",
        "polarity": "negative",
        "weight_contrib": 0.13,
        "evidence": "No completed CI run is linked to the latest push.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "repeated_antipattern_detected": {
        "code": "repeated_antipattern_detected",
        "severity": "medium",
        "polarity": "negative",
        "weight_contrib": 0.08,
        "evidence": "Static analysis flagged a known anti-pattern on touched paths.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "novel_change_low_precedent_evidence": {
        "code": "novel_change_low_precedent_evidence",
        "severity": "medium",
        "polarity": "negative",
        "weight_contrib": 0.12,
        "evidence": "Limited precedent exists for changes in these modules.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "introduces_known_risk": {
        "code": "introduces_known_risk",
        "severity": "high",
        "polarity": "negative",
        "weight_contrib": 0.12,
        "evidence": "Threat model marks overlapping paths as elevated risk.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "service_criticality_missing": {
        "code": "service_criticality_missing",
        "severity": "medium",
        "polarity": "negative",
        "weight_contrib": 0.09,
        "evidence": "Service tier metadata is incomplete for an affected component.",
        "atom_ids": [],
        "similar_change_id": None,
    },
    "contradiction_detected": {
        "code": "contradiction_detected",
        "severity": "medium",
        "polarity": "negative",
        "weight_contrib": 0.13,
        "evidence": "Clean precedent conflicts with new findings on the same paths.",
        "atom_ids": [],
        "similar_change_id": None,
    },
}


def band_for_score(score: int) -> str:
    if score >= 80:
        return "ready"
    if score >= 60:
        return "warn"
    return "blocked"


def build_components(score: int) -> dict[str, float]:
    unit = score / 100.0
    return {
        "plan_check": min(1.0, unit + 0.06),
        "ci": min(1.0, max(0.0, unit - 0.04)),
        "risk": min(1.0, unit + 0.05),
        "human_review": max(0.0, unit - 0.14),
        "precedent": min(1.0, unit + 0.08),
        "rollback": 1.0,
        "antipattern": max(0.0, unit - 0.08),
        "service_crit": min(1.0, unit - 0.02),
        "agent_track": 1.0,
    }


def build_presence(components: dict[str, float]) -> dict[str, bool]:
    return {k: components[k] >= 0.5 for k in components}


def reasons_from_codes(codes: list[str]) -> list[dict]:
    return [dict(REASON_TEMPLATES[c]) for c in codes]


# Metadata for each change. Snapshots are in SNAPSHOT_EVENTS.
CHANGES: list[dict[str, Any]] = [
    # --- Open PRs (10) ---
    {
        "change_id": "chg_p8_us_oauth",
        "title": "Tighten OAuth scope validation",
        "repo": "yashshah-ct/user-service",
        "pr_number": 14,
        "branch": "feat/oauth-scope",
        "service_id": "user-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.35,
        "reason_codes": ["ci_pass_rate_high", "human_review_complete", "precedent_clean_high"],
        "missing_signals": [],
        "open": True,
    },
    {
        "change_id": "chg_p8_us_sess_ttl",
        "title": "Add session TTL configuration",
        "repo": "yashshah-ct/user-service",
        "pr_number": 12,
        "branch": "feat/session-ttl",
        "service_id": "user-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.2,
        "reason_codes": ["ci_pass_rate_high", "human_review_complete", "precedent_clean_high"],
        "missing_signals": [],
        "open": True,
    },
    {
        "change_id": "chg_p8_us_auth_refactor",
        "title": "Refactor auth middleware pipeline",
        "repo": "yashshah-ct/user-service",
        "pr_number": 11,
        "branch": "refactor/auth-middleware",
        "service_id": "user-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.55,
        "reason_codes": ["human_review_coverage_low", "novel_change_low_precedent_evidence", "ci_pass_rate_high"],
        "missing_signals": ["human_review"],
        "open": True,
    },
    {
        "change_id": "chg_p8_ord_idempotency",
        "title": "Harden checkout idempotency keys",
        "repo": "yashshah-ct/order-service",
        "pr_number": 7,
        "branch": "fix/idempotency-keys",
        "service_id": "order-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.45,
        "reason_codes": ["human_review_coverage_low", "novel_change_low_precedent_evidence", "ci_pass_rate_high"],
        "missing_signals": ["human_review"],
        "open": True,
    },
    {
        "change_id": "chg_p8_ord_cart_race",
        "title": "Fix cart reservation race under load",
        "repo": "yashshah-ct/order-service",
        "pr_number": 13,
        "branch": "fix/cart-race",
        "service_id": "order-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.3,
        "reason_codes": ["ci_missing_for_change", "human_review_coverage_low", "introduces_known_risk"],
        "missing_signals": ["ci", "human_review"],
        "open": True,
    },
    {
        "change_id": "chg_p8_ord_sub_webhooks",
        "title": "Add subscription lifecycle webhooks",
        "repo": "yashshah-ct/order-service",
        "pr_number": 9,
        "branch": "feat/subscription-webhooks",
        "service_id": "order-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.85,
        "reason_codes": ["ci_missing_for_change", "introduces_known_risk", "repeated_antipattern_detected"],
        "missing_signals": ["ci", "plan_check", "human_review"],
        "open": True,
    },
    {
        "change_id": "chg_p8_notif_template",
        "title": "Escape HTML in notification templates",
        "repo": "yashshah-ct/notification-service",
        "pr_number": 6,
        "branch": "fix/template-escape",
        "service_id": "notification-service",
        "service_criticality": "tier_2",
        "impact_weight": 1.1,
        "reason_codes": ["human_review_coverage_low", "novel_change_low_precedent_evidence", "ci_pass_rate_high"],
        "missing_signals": ["human_review"],
        "open": True,
    },
    {
        "change_id": "chg_p8_notif_webhook",
        "title": "Upgrade webhook retry backoff",
        "repo": "yashshah-ct/notification-service",
        "pr_number": 4,
        "branch": "chore/webhook-backoff",
        "service_id": "notification-service",
        "service_criticality": "tier_2",
        "impact_weight": 1.25,
        "reason_codes": ["ci_missing_for_change", "repeated_antipattern_detected", "service_criticality_missing"],
        "missing_signals": ["ci", "service_crit"],
        "open": True,
    },
    {
        "change_id": "chg_p8_deploy_pins",
        "title": "Pin production image digests",
        "repo": "yashshah-ct/deployment",
        "pr_number": 3,
        "branch": "release/pin-digests",
        "service_id": "deployment",
        "service_criticality": "tier_1",
        "impact_weight": 1.0,
        "reason_codes": ["policy_pass_high", "human_review_complete", "precedent_clean_high"],
        "missing_signals": [],
        "open": True,
    },
    {
        "change_id": "chg_p8_deploy_probes",
        "title": "Fix Helm liveness probe thresholds",
        "repo": "yashshah-ct/deployment",
        "pr_number": 8,
        "branch": "fix/helm-probes",
        "service_id": "deployment",
        "service_criticality": "tier_1",
        "impact_weight": 0.95,
        "reason_codes": ["ci_missing_for_change", "service_criticality_missing", "contradiction_detected"],
        "missing_signals": ["ci", "rollback"],
        "open": True,
    },
    # --- Merged PRs (8) ---
    {
        "change_id": "chg_p8_us_audit_log",
        "title": "Structured audit logging for profile updates",
        "repo": "yashshah-ct/user-service",
        "pr_number": 10,
        "branch": "feat/audit-logging",
        "service_id": "user-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.15,
        "reason_codes": ["precedent_clean_high", "ci_pass_rate_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 20,
    },
    {
        "change_id": "chg_p8_ord_rate_limit",
        "title": "Tune API rate limits for checkout peak",
        "repo": "yashshah-ct/order-service",
        "pr_number": 5,
        "branch": "perf/checkout-rate-limits",
        "service_id": "order-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.2,
        "reason_codes": ["ci_pass_rate_high", "human_review_complete"],
        "missing_signals": [],
        "open": False,
        "merge_day": 14,
    },
    {
        "change_id": "chg_p8_notif_dlq",
        "title": "Route failed deliveries to DLQ",
        "repo": "yashshah-ct/notification-service",
        "pr_number": 2,
        "branch": "feat/dlq-routing",
        "service_id": "notification-service",
        "service_criticality": "tier_2",
        "impact_weight": 1.05,
        "reason_codes": ["precedent_clean_high", "policy_pass_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 8,
    },
    {
        "change_id": "chg_p8_deploy_staging",
        "title": "Split staging cluster manifests",
        "repo": "yashshah-ct/deployment",
        "pr_number": 1,
        "branch": "chore/staging-split",
        "service_id": "deployment",
        "service_criticality": "tier_1",
        "impact_weight": 0.9,
        "reason_codes": ["ci_pass_rate_high", "precedent_clean_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 6,
    },
    {
        "change_id": "chg_p8_us_password_reset",
        "title": "Rate-limit password reset endpoint",
        "repo": "yashshah-ct/user-service",
        "pr_number": 15,
        "branch": "fix/password-reset-limit",
        "service_id": "user-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.1,
        "reason_codes": ["human_review_complete", "ci_pass_rate_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 22,
    },
    {
        "change_id": "chg_p8_ord_tax_calc",
        "title": "Correct EU VAT rounding in checkout",
        "repo": "yashshah-ct/order-service",
        "pr_number": 16,
        "branch": "fix/vat-rounding",
        "service_id": "order-service",
        "service_criticality": "tier_1",
        "impact_weight": 1.25,
        "reason_codes": ["precedent_clean_high", "human_review_complete"],
        "missing_signals": [],
        "open": False,
        "merge_day": 18,
    },
    {
        "change_id": "chg_p8_notif_sms_retry",
        "title": "SMS provider failover retries",
        "repo": "yashshah-ct/notification-service",
        "pr_number": 17,
        "branch": "feat/sms-failover",
        "service_id": "notification-service",
        "service_criticality": "tier_2",
        "impact_weight": 1.0,
        "reason_codes": ["ci_pass_rate_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 24,
    },
    {
        "change_id": "chg_p8_deploy_canary",
        "title": "Canary analysis gate for prod rollouts",
        "repo": "yashshah-ct/deployment",
        "pr_number": 18,
        "branch": "feat/canary-gate",
        "service_id": "deployment",
        "service_criticality": "tier_1",
        "impact_weight": 1.3,
        "reason_codes": ["policy_pass_high", "precedent_clean_high"],
        "missing_signals": [],
        "open": False,
        "merge_day": 11,
    },
]

CHANGE_BY_ID = {c["change_id"]: c for c in CHANGES}

# (change_id, day_offset_from_base, score, status_override optional)
# Weekly project rollups target: W19~36, W20~54, W21~80, W22~40
SNAPSHOT_EVENTS: list[tuple[str, int, int, str | None]] = [
    # Week 19 (~day 6) — low project score, mostly immature open PRs
    ("chg_p8_deploy_staging", 6, 66, "merged"),
    ("chg_p8_notif_dlq", 6, 40, "open"),
    ("chg_p8_ord_rate_limit", 6, 34, "open"),
    ("chg_p8_us_sess_ttl", 6, 30, "open"),
    ("chg_p8_ord_idempotency", 6, 28, "open"),
    ("chg_p8_notif_webhook", 6, 26, "open"),
    ("chg_p8_deploy_pins", 6, 44, "open"),
    ("chg_p8_us_auth_refactor", 6, 24, "open"),
    ("chg_p8_deploy_probes", 6, 28, "open"),
    # Week 20 (~day 13) — merges lift score, new risky PR opens
    ("chg_p8_deploy_staging", 13, 72, "merged"),
    ("chg_p8_notif_dlq", 13, 68, "merged"),
    ("chg_p8_ord_rate_limit", 13, 76, "merged"),
    ("chg_p8_deploy_canary", 13, 74, "merged"),
    ("chg_p8_us_sess_ttl", 13, 52, "open"),
    ("chg_p8_ord_idempotency", 13, 48, "open"),
    ("chg_p8_notif_webhook", 13, 40, "open"),
    ("chg_p8_deploy_pins", 13, 78, "open"),
    ("chg_p8_us_auth_refactor", 13, 38, "open"),
    ("chg_p8_ord_cart_race", 13, 35, "open"),
    ("chg_p8_notif_template", 13, 46, "open"),
    ("chg_p8_deploy_probes", 13, 34, "open"),
    ("chg_p8_ord_sub_webhooks", 13, 32, "open"),
    # Week 21 (~day 20) — peak (open PRs only)
    ("chg_p8_us_oauth", 20, 80, "open"),
    ("chg_p8_us_sess_ttl", 20, 78, "open"),
    ("chg_p8_ord_idempotency", 20, 76, "open"),
    ("chg_p8_deploy_pins", 20, 88, "open"),
    ("chg_p8_us_auth_refactor", 20, 72, "open"),
    ("chg_p8_ord_cart_race", 20, 68, "open"),
    ("chg_p8_notif_template", 20, 74, "open"),
    ("chg_p8_notif_webhook", 20, 58, "open"),
    ("chg_p8_ord_sub_webhooks", 20, 52, "open"),
    ("chg_p8_deploy_probes", 20, 50, "open"),
    # Week 21 (~day 24) — sprint dip (~35 project rollup; last snapshot in W21)
    ("chg_p8_us_oauth", 24, 42, "open"),
    ("chg_p8_us_sess_ttl", 24, 38, "open"),
    ("chg_p8_us_auth_refactor", 24, 32, "open"),
    ("chg_p8_ord_idempotency", 24, 30, "open"),
    ("chg_p8_ord_cart_race", 24, 28, "open"),
    ("chg_p8_ord_sub_webhooks", 24, 26, "open"),
    ("chg_p8_notif_template", 24, 34, "open"),
    ("chg_p8_notif_webhook", 24, 24, "open"),
    ("chg_p8_deploy_pins", 24, 48, "open"),
    ("chg_p8_deploy_probes", 24, 22, "open"),
    ("chg_p8_us_password_reset", 24, 66, "open"),
    # Today (day 27, week 22) — recovery / current head (~80 project rollup)
    ("chg_p8_us_oauth", 27, 82, "open"),
    ("chg_p8_us_sess_ttl", 27, 86, "open"),
    ("chg_p8_us_auth_refactor", 27, 74, "open"),
    ("chg_p8_ord_idempotency", 27, 76, "open"),
    ("chg_p8_ord_cart_race", 27, 64, "open"),
    ("chg_p8_ord_sub_webhooks", 27, 38, "open"),
    ("chg_p8_notif_template", 27, 70, "open"),
    ("chg_p8_notif_webhook", 27, 56, "open"),
    ("chg_p8_deploy_pins", 27, 93, "open"),
    ("chg_p8_deploy_probes", 27, 48, "open"),
    ("chg_p8_us_audit_log", 27, 79, "merged"),
    ("chg_p8_ord_rate_limit", 27, 76, "merged"),
    ("chg_p8_notif_dlq", 27, 71, "merged"),
    ("chg_p8_deploy_staging", 27, 74, "merged"),
    ("chg_p8_us_password_reset", 27, 81, "merged"),
    ("chg_p8_ord_tax_calc", 27, 79, "merged"),
    ("chg_p8_notif_sms_retry", 27, 77, "merged"),
    ("chg_p8_deploy_canary", 27, 75, "merged"),
    # Mid-week churn (merges within W20–W21)
    ("chg_p8_ord_sub_webhooks", 23, 35, "open"),
    ("chg_p8_deploy_probes", 23, 40, "open"),
    # Earlier trajectory for key open PRs
    ("chg_p8_us_oauth", 16, 58, "open"),
    ("chg_p8_ord_sub_webhooks", 16, 30, "open"),
    ("chg_p8_ord_cart_race", 16, 33, "open"),
    ("chg_p8_notif_template", 16, 44, "open"),
    ("chg_p8_deploy_probes", 16, 29, "open"),
    ("chg_p8_us_sess_ttl", 16, 50, "open"),
    ("chg_p8_ord_idempotency", 16, 46, "open"),
    # Merged PR histories while still open
    ("chg_p8_us_audit_log", 14, 68, "open"),
    ("chg_p8_us_audit_log", 18, 76, "open"),
    ("chg_p8_ord_tax_calc", 15, 65, "open"),
    ("chg_p8_ord_tax_calc", 18, 74, "open"),
    ("chg_p8_us_password_reset", 21, 68, "open"),
    ("chg_p8_notif_sms_retry", 22, 66, "open"),
    ("chg_p8_deploy_canary", 9, 58, "open"),
    ("chg_p8_notif_dlq", 10, 62, "open"),
    ("chg_p8_ord_rate_limit", 10, 48, "open"),
    ("chg_p8_ord_rate_limit", 12, 68, "open"),
]


def iso_week_id(dt: datetime) -> str:
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def scale_timeline_day(day: int) -> int:
    """Map legacy 0–27 day offsets onto the 8-week window."""
    return min(TIMELINE_SPAN_DAYS, round(day * TIMELINE_SPAN_DAYS / 27))


def timeline_day_offsets(n_points: int = TIMELINE_POINTS, span_days: int = TIMELINE_SPAN_DAYS) -> list[int]:
    if n_points <= 1:
        return [span_days]
    return [round(i * span_days / (n_points - 1)) for i in range(n_points)]


def computed_at_for_day(day_offset: int) -> datetime:
    return (BASE_DATE - timedelta(days=TIMELINE_SPAN_DAYS - day_offset)).replace(
        hour=9 + (day_offset % 6),
        minute=(day_offset * 7) % 60,
    )


def change_score_for_timeline(change: dict, day: int, target_project: int) -> int:
    spread = (hash(f"{change['change_id']}:{day}") % 23) - 11
    weight = 0.35 if change["impact_weight"] > 1.2 else 0.25
    raw = int(target_project + spread * weight)
    return max(22, min(94, raw))


def build_timeline_fill_events() -> list[tuple[str, int, int, str | None]]:
    """Daily rollup snapshots on ~30 evenly spaced days across 8 weeks."""
    events: list[tuple[str, int, int, str | None]] = []
    days = timeline_day_offsets()
    for index, day in enumerate(days):
        target = PROJECT_ROLLUP_TARGETS[min(index, len(PROJECT_ROLLUP_TARGETS) - 1)]
        for change in CHANGES:
            status = status_for_event(change, day, None)
            if status != "open":
                continue
            score = change_score_for_timeline(change, day, target)
            events.append((change["change_id"], day, score, "open"))
    return events


def all_snapshot_events() -> list[tuple[str, int, int, str | None]]:
    scaled_detail = [
        (change_id, scale_timeline_day(day), score, status_override)
        for change_id, day, score, status_override in SNAPSHOT_EVENTS
    ]
    merged: dict[tuple[str, int], tuple[str, int, int, str | None]] = {}
    for event in scaled_detail + build_timeline_fill_events():
        change_id, day, score, status_override = event
        merged[(change_id, day)] = event
    return list(merged.values())


def status_for_event(change: dict, day: int, override: str | None) -> str:
    if override:
        return override
    if change["open"]:
        return "open"
    merge_day = scale_timeline_day(change.get("merge_day", 27))
    return "merged" if day >= merge_day else "open"


def snapshot_payload(
    *,
    snapshot_atom_id: str,
    score: int,
    reasons: list[dict],
    missing_signals: list[str],
    computed_at: datetime,
) -> dict:
    components = build_components(score)
    presence = build_presence(components)
    unit = score / 100.0
    return {
        "schema_version": "readiness.v2",
        "score": score,
        "score_unit": unit,
        "band": band_for_score(score),
        "confidence": min(0.95, 0.58 + unit * 0.38),
        "components": components,
        "weights": WEIGHTS,
        "weights_version": "prs_v2",
        "sample_sizes": SAMPLE_SIZES,
        "freshness": FRESHNESS,
        "presence": presence,
        "missing_signals": missing_signals,
        "reasons": reasons,
        "contradictions": [],
        "precedents": [],
        "evidence_atom_ids": [],
        "evidence_atom_ids_truncated": False,
        "evidence_atom_count": 0,
        "triggering_atom_id": "atm_evt_p8_recompute",
        "triggering_event_kind": "scheduled",
        "supersedes": None,
        "degraded": score < 50,
        "degraded_reason": "plan_check" if score < 50 else None,
        "narrative": None,
        "compute_latency_ms": 38,
        "computed_at": computed_at.isoformat().replace("+00:00", "Z"),
        "snapshot_atom_id": snapshot_atom_id,
    }


def change_payload(change: dict, *, score: int, status: str, computed_at: datetime) -> dict:
    return {
        "title": change["title"],
        "status": status,
        "origin": "github_pr",
        "primary_owner": "platform-team",
        "affected_services": [change["service_id"]],
        "project_id": int(PROJECT_ID),
        "repo_full_name": change["repo"],
        "pr_number": change["pr_number"],
        "branch": change["branch"],
        "head_sha": f"sha{change['change_id'][-10:]}",
        "change_status": status,
        "last_event_at": computed_at.isoformat().replace("+00:00", "Z"),
        "decision_count": 2 if score >= 70 else 1,
        "risk_count": 0 if score >= 65 else 1,
        "risk_count_critical": 1 if score < 45 else 0,
        "feedback_count": 0,
        "agent_action_count": 0,
        "verification_count": 1,
        "readiness_score": score,
        "readiness_band": band_for_score(score),
        "readiness_components": build_components(score),
        "readiness_weights_version": "prs_v2",
        "readiness_confidence": min(0.95, 0.58 + score / 100.0 * 0.38),
        "readiness_computed_at": computed_at.isoformat().replace("+00:00", "Z"),
        "repo": change["repo"],
        "base_ref": "main",
        "head_ref": change["branch"],
    }


async def clear_existing(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "DELETE FROM readiness_timeseries WHERE org_id = $1 AND project_id = $2",
        ORG_ID,
        PROJECT_ID,
    )
    print(f"Cleared postgres readiness rows for project {PROJECT_ID}")


def clear_neo4j(driver) -> None:
    with driver.session() as session:
        session.run(
            """
            MATCH (n:Atom)
            WHERE n.org_id = $org_id
              AND (n.change_id STARTS WITH 'chg_p8_' OR n.id STARTS WITH 'chg_p8_')
            DETACH DELETE n
            """,
            org_id=ORG_ID,
        )
    print("Cleared neo4j atoms for project 8 changes")


async def insert_timeseries(conn: asyncpg.Connection) -> int:
    rows = 0
    seen: set[tuple[str, str]] = set()
    for change_id, day, score, status_override in all_snapshot_events():
        change = CHANGE_BY_ID[change_id]
        computed_at = computed_at_for_day(day)
        key = (change_id, computed_at.isoformat())
        if key in seen:
            continue
        seen.add(key)
        status = status_for_event(change, day, status_override)
        snapshot_id = f"atm_p8_{change_id}_{day}"
        reasons = reasons_from_codes(change["reason_codes"])
        payload = snapshot_payload(
            snapshot_atom_id=snapshot_id,
            score=score,
            reasons=reasons,
            missing_signals=change["missing_signals"],
            computed_at=computed_at,
        )
        components = payload["components"]
        presence = payload["presence"]
        evidence_values = [1.0 if presence[k] else 0.0 for k in presence]
        evidence_completeness = sum(evidence_values) / len(evidence_values)
        release_window_id = f"main-{iso_week_id(computed_at)}"
        blast = 8 if change["impact_weight"] > 1.4 else 4 if change["impact_weight"] > 1.1 else 2
        await conn.execute(
            """
            INSERT INTO readiness_timeseries (
                snapshot_atom_id, org_id, change_id, weights_version, score, score_unit,
                band, confidence, components_json, weights_json, sample_sizes_json,
                freshness_json, reasons_json, contradictions_json, precedents_json,
                presence_json, missing_signals_json, evidence_atom_ids,
                triggering_atom_id, triggering_event_kind, compute_latency_ms,
                release_window_id, sprint_id, service_id, agent_kind, is_ai_generated,
                event_time, ingest_time, valid_from, computed_at,
                project_id, repo_full_name, pr_number, change_status,
                service_criticality, blast_radius, impact_weight,
                is_policy_blocked, evidence_completeness
            ) VALUES (
                $1,$2,$3,'prs_v2',$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,$11::jsonb,
                $12::jsonb,'[]'::jsonb,'[]'::jsonb,$13::jsonb,$14::jsonb,'{}',
                'atm_evt_p8_recompute','scheduled',38,$15,NULL,$16,'human',false,
                $17,$17,$17,$17,$18,$19,$20,$21,$22,$23,$24,false,$25
            )
            ON CONFLICT (snapshot_atom_id, computed_at) DO NOTHING
            """,
            snapshot_id,
            ORG_ID,
            change_id,
            score,
            score / 100.0,
            band_for_score(score),
            payload["confidence"],
            json.dumps(components),
            json.dumps(WEIGHTS),
            json.dumps(SAMPLE_SIZES),
            json.dumps(FRESHNESS),
            json.dumps(reasons),
            json.dumps(presence),
            json.dumps(change["missing_signals"]),
            release_window_id,
            change["service_id"],
            computed_at,
            PROJECT_ID,
            change["repo"],
            change["pr_number"],
            status,
            change["service_criticality"],
            blast,
            change["impact_weight"],
            evidence_completeness,
        )
        rows += 1
    return rows


def upsert_neo4j(driver) -> None:
    latest: dict[str, tuple[int, int, str | None]] = {}
    for change_id, day, score, status_override in all_snapshot_events():
        prev = latest.get(change_id)
        if prev is None or day >= prev[0]:
            latest[change_id] = (day, score, status_override)

    with driver.session() as session:
        for change_id, (day, score, status_override) in latest.items():
            change = CHANGE_BY_ID[change_id]
            computed_at = computed_at_for_day(day)
            status = status_for_event(change, day, status_override)
            snapshot_id = f"atm_p8_{change_id}_{day}"
            reasons = reasons_from_codes(change["reason_codes"])
            snap = snapshot_payload(
                snapshot_atom_id=snapshot_id,
                score=score,
                reasons=reasons,
                missing_signals=change["missing_signals"],
                computed_at=computed_at,
            )
            ch_payload = change_payload(change, score=score, status=status, computed_at=computed_at)
            session.run(
                """
                MERGE (c:Atom {id: $change_id})
                SET c:ChangeAtom,
                    c.org_id = $org_id,
                    c.type = 'change',
                    c.change_id = $change_id,
                    c.schema_version = 'atom.v1',
                    c.source_system = 'change_correlator',
                    c.confidence = 1.0,
                    c.event_time = datetime($event_time),
                    c.ingest_time = datetime($event_time),
                    c.valid_from = datetime($event_time),
                    c.title = $title,
                    c.status = $status,
                    c.summary = $title,
                    c.payload = $change_payload
                """,
                change_id=change_id,
                org_id=ORG_ID,
                event_time=computed_at.isoformat(),
                title=change["title"],
                status=status,
                change_payload=json.dumps(ch_payload),
            )
            session.run(
                """
                MERGE (n:Atom {id: $snapshot_id})
                SET n:ReadinessSnapshotAtom,
                    n.org_id = $org_id,
                    n.type = 'readiness_snapshot',
                    n.change_id = $change_id,
                    n.schema_version = 'atom.v1',
                    n.source_system = 'change_edge_linker',
                    n.confidence = $confidence,
                    n.event_time = datetime($event_time),
                    n.ingest_time = datetime($event_time),
                    n.valid_from = datetime($event_time),
                    n.title = $title,
                    n.summary = $title,
                    n.payload = $snapshot_payload
                """,
                snapshot_id=snapshot_id,
                org_id=ORG_ID,
                change_id=change_id,
                confidence=snap["confidence"],
                event_time=computed_at.isoformat(),
                title=change["title"],
                snapshot_payload=json.dumps(snap),
            )
    print(f"Upserted {len(latest)} change + readiness_snapshot pairs in neo4j")


async def print_summary(conn: asyncpg.Connection) -> None:
    open_rows = await conn.fetch(
        """
        SELECT change_id, score, band, pr_number, repo_full_name, impact_weight
        FROM (
            SELECT DISTINCT ON (change_id) *
            FROM readiness_timeseries
            WHERE org_id = $1 AND project_id = $2
            ORDER BY change_id, computed_at DESC
        ) latest
        WHERE change_status = 'open'
        ORDER BY score DESC
        """,
        ORG_ID,
        PROJECT_ID,
    )
    week_rows = await conn.fetch(
        """
        SELECT to_char(date_trunc('week', computed_at), 'IYYY-"W"IW') AS bucket,
               COUNT(DISTINCT change_id) AS n_changes
        FROM readiness_timeseries
        WHERE org_id = $1 AND project_id = $2
        GROUP BY 1 ORDER BY 1
        """,
        ORG_ID,
        PROJECT_ID,
    )
    total = await conn.fetchval(
        "SELECT COUNT(*) FROM readiness_timeseries WHERE org_id = $1 AND project_id = $2",
        ORG_ID,
        PROJECT_ID,
    )
    print(f"Timeseries rows: {total}; open PRs at head: {len(open_rows)}")
    for row in week_rows:
        print(f"  {row['bucket']}: {row['n_changes']} distinct changes")
    print("Open PRs:")
    for row in open_rows:
        print(f"  PR #{row['pr_number']} score={row['score']} band={row['band']} impact={row['impact_weight']}")


async def main() -> None:
    pg_dsn = os.environ.get(
        "BRAIN_INTERNAL_DB_DSN",
        "postgresql://brain:brain-pg-please-change@postgres-brain:5432/brain",
    )
    neo_uri = os.environ.get("NEO4J_URI", "bolt://neo4j-brain:7687")
    neo_user = os.environ.get("NEO4J_USER", "neo4j")
    neo_password = os.environ.get("NEO4J_PASSWORD", "brain-neo4j-please-change")

    conn = await asyncpg.connect(pg_dsn)
    driver = GraphDatabase.driver(neo_uri, auth=(neo_user, neo_password))
    try:
        await clear_existing(conn)
        clear_neo4j(driver)
        inserted = await insert_timeseries(conn)
        upsert_neo4j(driver)
        print(f"Inserted {inserted} snapshot events")
        await print_summary(conn)
    finally:
        await conn.close()
        driver.close()


if __name__ == "__main__":
    asyncio.run(main())
