"""Typed contracts for the LLM layer.

All models use frozen dataclasses matching the existing repo style in models.py
and v2_models.py.  No KG / Context Graph imports exist here.

EvidenceSummary is re-exported from policy.contracts (canonical location).
All existing imports of ``EvidenceSummary`` from this module continue to
work unchanged.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Re-export the canonical EvidenceSummary definition from policy.contracts.
# All downstream importers (llm/evidence.py, llm/ranking.py, engine.py, …)
# continue to work without modification.
from project_analysis.Auto.policy.contracts import EvidenceSummary  # noqa: F401


@dataclass(frozen=True)
class LLMUsage:
    """Token and cost accounting returned by a provider call."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass(frozen=False)
class LLMFixCandidate:
    """A single patch candidate produced by the LLM.

    `confidence` is clamped to [0.0, 1.0] on construction.
    Metadata always includes generated_by="llm" and allowed_tier="TIER_2".
    """

    candidate_id: str
    patch_unified_diff: str
    explanation: str
    files_touched: list[str]
    risk_notes: list[str]
    assumptions: list[str]
    confidence: float
    model: str | None
    prompt_version: str
    repair_round: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.confidence = max(0.0, min(1.0, float(self.confidence)))
        self.metadata.setdefault("generated_by", "llm")
        self.metadata.setdefault("allowed_tier", "TIER_2")

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "patch_unified_diff": self.patch_unified_diff,
            "explanation": self.explanation,
            "files_touched": list(self.files_touched),
            "risk_notes": list(self.risk_notes),
            "assumptions": list(self.assumptions),
            "confidence": self.confidence,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "repair_round": self.repair_round,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class LLMFixRequest:
    """Input payload for LLM fix generation."""

    finding: Any
    source_path: Path
    source_code: str
    fix_intent: Any | None = None
    validation_results: Any | None = None
    evidence: EvidenceSummary = field(default_factory=EvidenceSummary)
    language: str | None = None
    max_candidates: int = 3
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LLMRepairRequest:
    """Input payload for a repair attempt."""

    original_request: LLMFixRequest
    failed_candidate: LLMFixCandidate
    validator_feedback: dict[str, Any]
    repair_round: int


@dataclass(frozen=True)
class LLMResponse:
    """Raw response envelope returned by a gateway call."""

    candidates: list[LLMFixCandidate]
    raw_response: str | None
    model: str
    usage: LLMUsage
    finish_reason: str | None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidates": [c.to_dict() for c in self.candidates],
            "raw_response": self.raw_response,
            "model": self.model,
            "usage": self.usage.to_dict(),
            "finish_reason": self.finish_reason,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=False)
class LLMDecision:
    """Final decision after repair loop and ranking.

    ``allowed_tier`` defaults to ``"TIER_2"``.  The deterministic tier
    classifier (``policy/evaluator.py``) may promote a candidate to
    ``"TIER_1"`` *after* strict validation and simulation have passed — the
    LLM itself never sets this field to ``"TIER_1"``.

    ``"TIER_PENDING"`` signals that no classification has been performed yet
    (e.g. early-exit paths from the repair loop before the evaluator runs).
    """

    selected_candidate: LLMFixCandidate | None
    rejected_candidates: list[LLMFixCandidate]
    reasons: list[str]
    requires_human_review: bool = True
    allowed_tier: str = "TIER_2"

    def to_dict(self) -> dict[str, Any]:
        return {
            "selected_candidate": self.selected_candidate.to_dict() if self.selected_candidate else None,
            "rejected_candidates": [c.to_dict() for c in self.rejected_candidates],
            "reasons": list(self.reasons),
            "requires_human_review": self.requires_human_review,
            "allowed_tier": self.allowed_tier,
        }

    def to_legacy_patch(self) -> dict[str, Any] | None:
        """Convert to the legacy dict format expected by ai_reasoner / engine.

        Returns None when no candidate was selected.
        Returns {"diff": ..., "explanation": ..., "confidence": ..., "changed_lines": ...}.
        """
        if self.selected_candidate is None:
            return None
        c = self.selected_candidate
        diff = c.patch_unified_diff
        changed_lines = sum(
            1
            for ln in diff.splitlines()
            if ln.startswith("+") or ln.startswith("-")
            if not ln.startswith(("+++", "---"))
        )
        return {
            "diff": diff,
            "explanation": c.explanation,
            "confidence": c.confidence,
            "changed_lines": changed_lines,
            "candidate_id": c.candidate_id,
            "prompt_version": c.prompt_version,
            "repair_round": c.repair_round,
            "llm_model": c.model,
            "generated_by": "llm",
            "allowed_tier": self.allowed_tier,
        }
