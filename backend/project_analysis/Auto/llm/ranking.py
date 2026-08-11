"""Deterministic candidate ranking.

Ranking criteria (in priority order):
1. Validator passed beats failed
2. Safety passed beats warnings
3. Exploit replay passed beats skipped/error
4. Smaller diff beats larger diff
5. Fewer files touched beats many
6. Fewer assumptions beats many
7. Higher confidence helps but cannot override safety failure

Evidence can influence tiebreaking explanations but never decides tier.
Tier assignment is performed by the policy evaluator after simulation.
"""

from __future__ import annotations

from dataclasses import dataclass

from project_analysis.Auto.llm.contracts import LLMDecision, LLMFixCandidate


@dataclass
class _RankedCandidate:
    candidate: LLMFixCandidate
    score: float
    reasons: list[str]


def rank_candidates(
    candidates: list[LLMFixCandidate],
    finding_id: str = "",
) -> LLMDecision:
    """Rank candidates deterministically and return an LLMDecision.

    All candidates that fail safety checks are automatically rejected.
    ``requires_human_review`` defaults to True.
    ``allowed_tier`` defaults to ``"TIER_2"``; the policy evaluator
    (``assign_tier_v2``) assigns the final tier after simulation.
    """
    if not candidates:
        return LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=["no_candidates"],
            requires_human_review=True,
            allowed_tier="TIER_2",
        )

    scored: list[_RankedCandidate] = [_score_candidate(c) for c in candidates]
    scored.sort(key=lambda r: r.score, reverse=True)

    # Separate safety failures from viable candidates
    viable = [r for r in scored if _is_viable(r.candidate)]
    rejected_by_safety = [r for r in scored if not _is_viable(r.candidate)]

    rejected_candidates = [r.candidate for r in rejected_by_safety]
    rejection_reasons: list[str] = []

    for r in rejected_by_safety:
        rejection_reasons.append(f"rejected {r.candidate.candidate_id}: {', '.join(r.reasons[:3])}")

    if not viable:
        # All candidates failed safety or validation
        rejection_reasons.append("all_candidates_failed_safety_or_validation")
        return LLMDecision(
            selected_candidate=None,
            rejected_candidates=rejected_candidates,
            reasons=rejection_reasons,
            requires_human_review=True,
            allowed_tier="TIER_2",
        )

    best = viable[0]
    remaining_rejected = [r.candidate for r in viable[1:]] + rejected_candidates

    selection_reasons = [
        f"selected {best.candidate.candidate_id}: score={best.score:.3f}",
        *best.reasons[:5],
        "requires_human_review=true",
        "tier_pending_policy_evaluator",
    ]

    return LLMDecision(
        selected_candidate=best.candidate,
        rejected_candidates=remaining_rejected,
        reasons=selection_reasons,
        requires_human_review=True,
        allowed_tier="TIER_2",
    )


def _score_candidate(candidate: LLMFixCandidate) -> _RankedCandidate:
    """Compute a ranking score and record reasoning."""
    score = 0.0
    reasons: list[str] = []
    meta = candidate.metadata

    # 1. Validation status (highest weight: 40 points)
    val_status = meta.get("validation_status", "unknown")
    if val_status == "pass":
        score += 40.0
        reasons.append("validation_pass")
    elif val_status == "fail":
        score -= 20.0
        reasons.append("validation_fail")
    else:
        reasons.append("validation_unknown")

    # 2. Safety status (second: 30 points)
    safety_status = meta.get("safety_status", "unknown")
    if safety_status == "pass":
        score += 30.0
        reasons.append("safety_pass")
    elif safety_status == "fail":
        score -= 50.0  # Hard demote — safety failure cannot be compensated
        reasons.append("safety_fail")
    else:
        reasons.append("safety_unknown")

    # 3. Exploit replay (15 points)
    val_detail = meta.get("validation_detail", {}) or {}
    exploit_replay = val_detail.get("exploit_replay", "not_run")
    if exploit_replay == "pass":
        score += 15.0
        reasons.append("exploit_replay_pass")
    elif exploit_replay == "fail":
        score -= 15.0
        reasons.append("exploit_replay_fail")
    elif exploit_replay == "not_run":
        pass  # neutral

    # 4. Diff size (smaller is better: up to 10 points)
    diff_lines = _count_changed_lines(candidate.patch_unified_diff)
    if 0 < diff_lines <= 10:
        score += 10.0
        reasons.append(f"minimal_diff_{diff_lines}_lines")
    elif diff_lines <= 20:
        score += 5.0
        reasons.append(f"small_diff_{diff_lines}_lines")
    elif diff_lines > 40:
        score -= 5.0
        reasons.append(f"large_diff_{diff_lines}_lines")

    # 5. Files touched (fewer is better: up to 5 points)
    num_files = len(candidate.files_touched)
    if num_files <= 1:
        score += 5.0
        reasons.append("single_file_change")
    elif num_files > 3:
        score -= 3.0
        reasons.append(f"many_files_touched_{num_files}")

    # 6. Assumptions (fewer is better: up to 5 points)
    num_assumptions = len(candidate.assumptions)
    if num_assumptions == 0:
        score += 5.0
        reasons.append("no_assumptions")
    elif num_assumptions > 3:
        score -= 3.0
        reasons.append(f"many_assumptions_{num_assumptions}")

    # 7. Confidence (tiebreaker only: up to 5 points; cannot override safety)
    score += candidate.confidence * 5.0
    if candidate.confidence >= 0.8:
        reasons.append(f"high_confidence_{candidate.confidence:.2f}")

    # 8. Repair round penalty (prefer earlier rounds for equivalent quality)
    score -= candidate.repair_round * 1.0
    if candidate.repair_round > 0:
        reasons.append(f"repair_round_{candidate.repair_round}")

    return _RankedCandidate(candidate=candidate, score=score, reasons=reasons)


def _is_viable(candidate: LLMFixCandidate) -> bool:
    """A candidate is viable if safety passed (validation failure is recoverable)."""
    safety_status = candidate.metadata.get("safety_status", "unknown")
    return safety_status != "fail"


def _count_changed_lines(diff: str) -> int:
    count = 0
    for ln in diff.splitlines():
        if ln.startswith(("+++", "---", "@@")):
            continue
        if ln.startswith("+") or ln.startswith("-"):
            count += 1
    return count
