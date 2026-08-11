"""Narrative engine — GCR-powered narrative generation for compliance features.

A single engine that powers all five LLM features via specialized prompt
templates and the existing GCR loop.  Every LLM output goes through the
same Generator-Critic-Refiner pipeline with ``verify_citations`` to ensure
zero hallucination.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from brain_assembler.compliance.prompts import PROMPT_REGISTRY
from brain_assembler.config import get_settings
from brain_assembler.quality.gcr_loop import gcr_loop


class NarrativeKind(StrEnum):
    EVIDENCE = "evidence"
    GAP_REMEDIATION = "gap"
    EXECUTIVE_SUMMARY = "executive"
    ANOMALY_EXPLANATION = "anomaly"
    NL_QUERY_ANSWER = "nl_answer"


async def generate_narrative(
    *,
    kind: NarrativeKind,
    org_id: int,
    facts: list[dict[str, Any]],
    allowed_atom_ids: set[str],
    context: dict[str, Any] | None = None,
    max_tokens: int = 800,
) -> tuple[str, dict[str, Any]]:
    """Dispatch to kind-specific prompt, run GCR loop, return (narrative, report).

    Parameters
    ----------
    kind:
        Which narrative type to generate — selects the system prompt.
    org_id:
        Multi-tenant scope passed through to GCR.
    facts:
        Structured facts the generator may cite.  Each item should include
        an ``atom_id`` field where applicable.
    allowed_atom_ids:
        The set of atom IDs the generator is allowed to cite.
    context:
        Extra context dict (e.g. user question, framework, time window).
    max_tokens:
        Token budget for generation.

    Returns
    -------
    tuple[str, dict]
        ``(narrative_text, gcr_report)``
    """
    context = context or {}
    system_prompt = PROMPT_REGISTRY.get(kind.value)
    if system_prompt is None:
        return "", {"ok": False, "error": f"unknown narrative kind: {kind}"}

    user_question = context.get("user_question") or f"Generate {kind.value} narrative"

    narrative, report = await gcr_loop(
        org_id=org_id,
        facts=facts,
        allowed_atom_ids=allowed_atom_ids,
        user_question=user_question,
        max_iters=2,
    )

    report["narrative_kind"] = kind.value
    return narrative, report
