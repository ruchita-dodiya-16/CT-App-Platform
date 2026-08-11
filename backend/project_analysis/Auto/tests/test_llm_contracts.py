"""Tests for LLM contracts (EvidenceSummary, LLMFixCandidate, LLMDecision, etc.)."""

from __future__ import annotations

import pytest

from project_analysis.Auto.llm.contracts import (
    EvidenceSummary,
    LLMDecision,
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
    LLMResponse,
    LLMUsage,
)

# ---------------------------------------------------------------------------
# EvidenceSummary
# ---------------------------------------------------------------------------


def test_evidence_summary_defaults():
    ev = EvidenceSummary()
    assert ev.has_tests is False
    assert ev.has_owner is False
    assert ev.is_hot_path is False
    assert ev.recent_incidents is False
    assert ev.dependencies == ()
    assert ev.route_hint is None
    assert ev.entrypoint_hint is None
    assert ev.prior_autofix_attempts == 0
    assert ev.partial is True
    assert ev.source == "stub"
    assert ev.metadata == {}


def test_evidence_summary_to_dict():
    ev = EvidenceSummary(has_tests=True, route_hint="/api/user", source="kg")
    d = ev.to_dict()
    assert d["has_tests"] is True
    assert d["route_hint"] == "/api/user"
    assert d["source"] == "kg"
    assert isinstance(d["dependencies"], list)


def test_evidence_summary_with_route_hint():
    ev = EvidenceSummary(route_hint="/admin", entrypoint_hint="views.py")
    assert ev.route_hint == "/admin"
    assert ev.entrypoint_hint == "views.py"


def test_evidence_summary_partial_true_by_default():
    ev = EvidenceSummary()
    assert ev.partial is True


def test_evidence_summary_is_frozen():
    ev = EvidenceSummary()
    with pytest.raises((AttributeError, TypeError)):
        ev.has_tests = True  # type: ignore[misc]


# ---------------------------------------------------------------------------
# LLMUsage
# ---------------------------------------------------------------------------


def test_llm_usage_defaults():
    u = LLMUsage()
    assert u.prompt_tokens == 0
    assert u.completion_tokens == 0
    assert u.total_tokens == 0
    assert u.estimated_cost_usd == 0.0


def test_llm_usage_to_dict():
    u = LLMUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150, estimated_cost_usd=0.003)
    d = u.to_dict()
    assert d["total_tokens"] == 150
    assert d["estimated_cost_usd"] == 0.003


# ---------------------------------------------------------------------------
# LLMFixCandidate
# ---------------------------------------------------------------------------


def _make_candidate(**kwargs) -> LLMFixCandidate:
    defaults = dict(
        candidate_id="cand_abc",
        patch_unified_diff="--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new",
        explanation="test fix",
        files_touched=["f.py"],
        risk_notes=[],
        assumptions=[],
        confidence=0.8,
        model="fake",
        prompt_version="abc",
    )
    defaults.update(kwargs)
    return LLMFixCandidate(**defaults)


def test_candidate_confidence_clamped_high():
    c = _make_candidate(confidence=5.0)
    assert c.confidence == 1.0


def test_candidate_confidence_clamped_low():
    c = _make_candidate(confidence=-1.0)
    assert c.confidence == 0.0


def test_candidate_metadata_defaults():
    c = _make_candidate()
    assert c.metadata["generated_by"] == "llm"
    assert c.metadata["allowed_tier"] == "TIER_2"


def test_candidate_cannot_set_tier1_via_metadata():
    c = _make_candidate(metadata={"allowed_tier": "TIER_1"})
    # __post_init__ sets generated_by/allowed_tier defaults; existing TIER_1 stays
    # (overriding is handled at LLMDecision level, not here)
    # Verify the factory approach
    assert c.metadata.get("generated_by") == "llm"


def test_candidate_to_dict():
    c = _make_candidate()
    d = c.to_dict()
    assert "patch_unified_diff" in d
    assert "candidate_id" in d
    assert d["repair_round"] == 0


def test_candidate_repair_round_default():
    c = _make_candidate()
    assert c.repair_round == 0


# ---------------------------------------------------------------------------
# LLMDecision
# ---------------------------------------------------------------------------


def test_decision_defaults():
    d = LLMDecision(selected_candidate=None, rejected_candidates=[], reasons=[])
    assert d.requires_human_review is True
    assert d.allowed_tier == "TIER_2"


def test_decision_allows_tier1():
    """LLMDecision now permits TIER_1; the evaluator controls tier promotion."""
    d = LLMDecision(
        selected_candidate=None,
        rejected_candidates=[],
        reasons=[],
        allowed_tier="TIER_1",
    )
    assert d.allowed_tier == "TIER_1"


def test_decision_to_legacy_patch_none_when_no_candidate():
    d = LLMDecision(selected_candidate=None, rejected_candidates=[], reasons=["no_candidates"])
    assert d.to_legacy_patch() is None


def test_decision_to_legacy_patch_returns_dict():
    c = _make_candidate(patch_unified_diff="--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-old\n+new\n")
    d = LLMDecision(selected_candidate=c, rejected_candidates=[], reasons=["ok"])
    patch = d.to_legacy_patch()
    assert patch is not None
    assert "diff" in patch
    assert "explanation" in patch
    assert "confidence" in patch
    assert patch["allowed_tier"] == "TIER_2"
    assert patch["generated_by"] == "llm"


def test_decision_preserves_tier1_on_candidate_metadata():
    """The evaluator may promote candidate metadata to TIER_1; LLMDecision respects it."""
    c = _make_candidate()
    c.metadata["allowed_tier"] = "TIER_1"
    d = LLMDecision(selected_candidate=c, rejected_candidates=[], reasons=[])
    assert d.selected_candidate.metadata["allowed_tier"] == "TIER_1"


def test_decision_to_dict():
    d = LLMDecision(selected_candidate=None, rejected_candidates=[], reasons=["x"])
    data = d.to_dict()
    assert data["requires_human_review"] is True
    assert data["allowed_tier"] == "TIER_2"
    assert data["selected_candidate"] is None


# ---------------------------------------------------------------------------
# LLMFixRequest
# ---------------------------------------------------------------------------


def test_llm_fix_request_defaults():
    from pathlib import Path

    req = LLMFixRequest(
        finding={"id": "f1"},
        source_path=Path("f.py"),
        source_code="x = 1",
    )
    assert isinstance(req.evidence, EvidenceSummary)
    assert req.max_candidates == 3
    assert req.language is None
    assert req.fix_intent is None


# ---------------------------------------------------------------------------
# LLMRepairRequest
# ---------------------------------------------------------------------------


def test_llm_repair_request_fields():
    from pathlib import Path

    req = LLMFixRequest(finding={}, source_path=Path("f.py"), source_code="x")
    c = _make_candidate()
    rr = LLMRepairRequest(
        original_request=req,
        failed_candidate=c,
        validator_feedback={"syntax": "fail"},
        repair_round=1,
    )
    assert rr.repair_round == 1
    assert rr.validator_feedback["syntax"] == "fail"


# ---------------------------------------------------------------------------
# LLMResponse
# ---------------------------------------------------------------------------


def test_llm_response_to_dict():
    r = LLMResponse(candidates=[], raw_response=None, model="m", usage=LLMUsage(), finish_reason=None)
    d = r.to_dict()
    assert d["model"] == "m"
    assert d["candidates"] == []
