"""High-level prompt construction helpers for each LLM call type.

These functions assemble the variables dict for each prompt template,
then delegate to prompt_loader.render_prompt().
Source code excerpts are truncated and redacted before being sent.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from project_analysis.Auto.llm.contracts import (
    EvidenceSummary,
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
)
from project_analysis.Auto.llm.prompt_loader import prompt_version, redact_secret_values, render_prompt

logger = logging.getLogger(__name__)

# Maximum chars of source code sent in prompts (to avoid token overflow)
_MAX_SOURCE_CHARS = 5000
# Maximum chars per feedback field
_MAX_FEEDBACK_CHARS = 2000


def build_generate_prompt(request: LLMFixRequest, prompt_dir: Path | None = None) -> tuple[str, str]:
    """Build the generation prompt and return (prompt_text, version_hash)."""
    finding = request.finding if isinstance(request.finding, dict) else {}
    variables = {
        "finding_title": str(finding.get("title", "")),
        "finding_archetype": str(finding.get("archetype", "")),
        "finding_description": str(finding.get("threat_description", "")),
        "finding_evidence": _safe_str(finding.get("evidence", ""))[:1000],
        "finding_fix": str(finding.get("fix", "")),
        "finding_severity": str(finding.get("severity", "")),
        "fix_intent": _serialize_fix_intent(request.fix_intent),
        "source_path": str(request.source_path),
        "language": str(request.language or "unknown"),
        "source_code": redact_secret_values(request.source_code[:_MAX_SOURCE_CHARS]),
        "validation_results": _serialize_validation(request.validation_results),
        "evidence_summary": _serialize_evidence(request.evidence),
        "max_candidates": str(request.max_candidates),
    }
    pv = prompt_version("generate_fix", prompt_dir)
    prompt_text = render_prompt("generate_fix", variables, prompt_dir)
    return prompt_text, pv


def build_repair_prompt(request: LLMRepairRequest, prompt_dir: Path | None = None) -> tuple[str, str]:
    """Build the repair prompt and return (prompt_text, version_hash)."""
    orig = request.original_request
    finding = orig.finding if isinstance(orig.finding, dict) else {}
    fb = request.validator_feedback

    # Extract specific feedback categories
    exploit_probe = _safe_str(fb.get("exploit_probe_feedback", ""))[:_MAX_FEEDBACK_CHARS]
    syntax_fb = _safe_str(fb.get("syntax", ""))[:_MAX_FEEDBACK_CHARS]
    static_fb = _safe_str(fb.get("static", ""))[:_MAX_FEEDBACK_CHARS]
    diff_consistency = _safe_str(fb.get("diff_consistency", ""))[:_MAX_FEEDBACK_CHARS]

    variables = {
        "validator_feedback": json.dumps(fb, default=str)[:_MAX_FEEDBACK_CHARS],
        "exploit_probe_feedback": exploit_probe,
        "syntax_feedback": syntax_fb,
        "static_feedback": static_fb,
        "diff_consistency_feedback": diff_consistency,
        "finding_title": str(finding.get("title", "")),
        "finding_archetype": str(finding.get("archetype", "")),
        "finding_description": str(finding.get("threat_description", "")),
        "finding_evidence": _safe_str(finding.get("evidence", ""))[:1000],
        "source_path": str(orig.source_path),
        "language": str(orig.language or "unknown"),
        "source_code": redact_secret_values(orig.source_code[:_MAX_SOURCE_CHARS]),
        "fix_intent": _serialize_fix_intent(orig.fix_intent),
        "evidence_summary": _serialize_evidence(orig.evidence),
        "failed_patch": request.failed_candidate.patch_unified_diff[:3000],
        "failure_reasons": json.dumps(
            request.failed_candidate.metadata.get("safety_reasons", [])
            + [request.failed_candidate.metadata.get("validation_status", "")],
            default=str,
        )[:500],
        "repair_round": str(request.repair_round),
    }
    pv = prompt_version("repair_fix", prompt_dir)
    prompt_text = render_prompt("repair_fix", variables, prompt_dir)
    return prompt_text, pv


def build_rank_prompt(
    request: LLMFixRequest,
    candidates: list[LLMFixCandidate],
    prompt_dir: Path | None = None,
) -> tuple[str, str]:
    """Build the ranking prompt and return (prompt_text, version_hash)."""
    candidates_data = [
        {
            "candidate_id": c.candidate_id,
            "explanation": c.explanation[:500],
            "confidence": c.confidence,
            "files_touched": c.files_touched,
            "assumptions": c.assumptions,
            "risk_notes": c.risk_notes,
            "repair_round": c.repair_round,
            "metadata": {
                "safety_status": c.metadata.get("safety_status", "unknown"),
                "validation_status": c.metadata.get("validation_status", "unknown"),
            },
        }
        for c in candidates
    ]
    val_summaries = {c.candidate_id: c.metadata.get("validation_detail", {}) for c in candidates}
    variables = {
        "candidates_json": json.dumps(candidates_data, indent=2, default=str)[:4000],
        "validation_summaries": json.dumps(val_summaries, indent=2, default=str)[:2000],
        "evidence_summary": _serialize_evidence(request.evidence),
    }
    pv = prompt_version("rank_candidates", prompt_dir)
    prompt_text = render_prompt("rank_candidates", variables, prompt_dir)
    return prompt_text, pv


def _serialize_fix_intent(fix_intent: Any) -> str:
    if fix_intent is None:
        return "none"
    if isinstance(fix_intent, dict):
        return json.dumps(fix_intent, default=str)[:1000]
    if hasattr(fix_intent, "to_dict"):
        return json.dumps(fix_intent.to_dict(), default=str)[:1000]
    return str(fix_intent)[:1000]


def _serialize_validation(validation: Any) -> str:
    if validation is None:
        return "none"
    if isinstance(validation, dict):
        return json.dumps(validation, default=str)[:1000]
    if hasattr(validation, "__dict__"):
        return str(validation)[:1000]
    return str(validation)[:1000]


def _serialize_evidence(evidence: EvidenceSummary) -> str:
    return json.dumps(evidence.to_dict(), indent=2)


def _safe_str(v: Any) -> str:
    if isinstance(v, str):
        return v
    return str(v)
