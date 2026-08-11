"""Readiness explain strategy."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from brain_assembler.pii import get_redactor
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from pydantic import BaseModel, ConfigDict, Field

from brain_assembler.clients import LiteLLM, litellm
from brain_assembler.quality import gcr_loop, hallucination_verifier
from prometheus_client import REGISTRY as _DEFAULT_REGISTRY
from prometheus_client import Counter as _Counter
from prometheus_client import Histogram as _Histogram


def _explainer_counter(name: str, doc: str, labels: tuple[str, ...]) -> _Counter:
    try:
        return _Counter(name, doc, labelnames=labels, registry=_DEFAULT_REGISTRY)
    except ValueError:
        return _DEFAULT_REGISTRY._names_to_collectors[name]  # type: ignore[no-any-return,attr-defined]


def _explainer_hist_ms(name: str, doc: str, labels: tuple[str, ...]) -> _Histogram:
    try:
        return _Histogram(
            name,
            doc,
            labelnames=labels,
            buckets=(10, 25, 50, 100, 200, 500, 1000, 2000, 5000),
            registry=_DEFAULT_REGISTRY,
        )
    except ValueError:
        return _DEFAULT_REGISTRY._names_to_collectors[name]  # type: ignore[no-any-return,attr-defined]


BRAIN_PRS_EXPLAINER_RUN_TOTAL = _explainer_counter(
    "brain_prs_explainer_run_total",
    "PRS explainer runs",
    ("org_id", "status"),
)
BRAIN_PRS_EXPLAINER_RUN_LATENCY_MS = _explainer_hist_ms(
    "brain_prs_explainer_run_latency_ms",
    "PRS explainer latency in ms",
    ("org_id", "status"),
)
BRAIN_PRS_EXPLAINER_FALLBACK_TOTAL = _explainer_counter(
    "brain_prs_explainer_fallback_total",
    "PRS explainer fallback count",
    ("reason",),
)
BRAIN_PRS_EXPLAINER_REDACTOR_ERROR_TOTAL = _explainer_counter(
    "brain_prs_explainer_redactor_error_total",
    "PRS explainer redactor failures",
    (),
)

TargetSurface = Literal["ui", "pr_comment", "slack", "ci_check", "mcp_tool"]
GateRec = Literal["READY", "NEEDS_REVIEW", "NOT_READY"]


class ReasonCodeFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    component: str
    placeholder_subject: str | None = None


class ImprovementCodeFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    placeholder_subject: str | None = None


class IfMergedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_score_now: float
    project_score_if_merged: float
    delta: float


class PRSExplainInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    org_id: int
    change_id: str | None = Field(default=None, min_length=1, max_length=128)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    band: Literal["ready", "warn", "blocked"]
    score: int = Field(ge=0, le=100)
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: GateRec
    drivers: list[ReasonCodeFact] = Field(default_factory=list, max_length=10)
    improvements: list[ImprovementCodeFact] = Field(default_factory=list, max_length=10)
    if_merged: IfMergedBlock | None = None
    evidence_completeness: float = Field(ge=0.0, le=1.0)
    target_surface: TargetSurface = "ui"
    length_budget_chars: int = 2000


class PRSExplainOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    headline: str | None = None
    summary_paragraph: str | None = None
    top_drivers_human: list[str] = Field(default_factory=list, max_length=3)
    improvement_actions_human: list[str] = Field(default_factory=list, max_length=3)
    gate_rationale_human: str | None = None
    evidence_completeness_human: str | None = None
    cited_reason_codes: list[str] = Field(default_factory=list)
    cited_improvement_codes: list[str] = Field(default_factory=list)
    degraded: bool = False


class ReadinessExplainInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int
    change_id: str
    snapshot: ReadinessSnapshotPayload


class ReadinessExplainOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    narrative: str | None = Field(default=None, max_length=1000)
    top_reasons: list[str] = Field(default_factory=list, max_length=5)
    cited_atom_ids: list[str] = Field(default_factory=list)
    degraded: bool = False
    degraded_reason: str | None = None


def get_llm_client() -> LiteLLM:
    return litellm()


def degraded_null_narrative(
    inp: ReadinessExplainInput,
    *,
    reason: str,
) -> ReadinessExplainOutput:
    return ReadinessExplainOutput(
        narrative=None,
        top_reasons=[item.evidence[:120] for item in inp.snapshot.reasons[:5]],
        cited_atom_ids=[],
        degraded=True,
        degraded_reason=reason,
    )


def _prompt_template() -> str:
    return Path(__file__).resolve().parents[1].joinpath("prompts", "readiness_explain.md").read_text(encoding="utf-8")


def _flag_value(flags: Any, name: str, default: Any) -> Any:
    if flags is None:
        return default
    return getattr(flags, name, default)


def _json_safe_payload(inp: PRSExplainInput) -> dict[str, Any]:
    return inp.model_dump(mode="json")


# Human-readable prose for deterministic readiness reason codes. Used by the
# fallback path so the UI never surfaces raw codes like "ci_missing_for_change"
# when the LLM explainer is unavailable/degraded.
_REASON_CODE_PROSE: dict[str, str] = {
    "agent_low_track_record": "The authoring agent has a limited track record on this codebase.",
    "service_high_blast_radius": "This change touches a high-blast-radius service.",
    "human_review_coverage_low": "Human review coverage for this change is low.",
    "repeated_antipattern_detected": "A previously seen anti-pattern was detected again.",
    "rollback_history_in_window": "Similar changes were rolled back recently.",
    "policy_violation": "The change violates an active governance policy.",
    "introduces_known_risk": "The change introduces a known security risk.",
    "kev_match": "A dependency matches a known exploited vulnerability (KEV).",
    "ci_failed_overriding_priors": "CI failed, overriding otherwise positive signals.",
    "ci_missing_for_change": "No CI results are linked to this change yet.",
    "ci_not_configured": "CI is not configured for this repository.",
    "service_criticality_missing": "Service criticality has not been set for the affected service.",
    "novel_change_low_precedent_evidence": "This is a novel change with little precedent evidence.",
    "novel_org_priors_in_use": "Org-wide priors are being used because local precedent is sparse.",
    "massive_refactor_blast_radius": "This is a large refactor with a wide blast radius.",
    "infra_only_pr": "This change only touches infrastructure code.",
    "tier0_autonomous_block": "A tier-0 autonomous action was blocked pending human oversight.",
    "low_confidence_blocked": "The change was blocked due to low confidence in the available signals.",
    "contradiction_detected": "Conflicting evidence was detected for this change.",
    "ai_generated_no_track_record": "AI-generated change from an automation without a track record here.",
    "ci_pass_rate_high": "CI has a strong recent pass rate for this change.",
    "precedent_clean_high": "Highly similar prior changes shipped cleanly.",
    "policy_pass_high": "All applicable governance policies pass.",
    "human_review_complete": "Human review has been completed.",
    "agent_track_record_high": "The authoring agent has a strong track record here.",
    "hotfix_override_warn": "A hotfix override is in effect — proceed with caution.",
}


def _humanize_reason_code(code: str) -> str:
    """Map a deterministic reason code to a readable sentence.

    Falls back to a title-cased version of the code so a newly added code never
    leaks as raw snake_case to the UI.
    """
    prose = _REASON_CODE_PROSE.get(code)
    if prose:
        return prose
    return code.replace("_", " ").strip().capitalize()


def _gate_rationale_template(gate_recommendation: GateRec) -> str:
    templates = {
        "READY": "Deterministic checks indicate the change can proceed without additional review.",
        "NEEDS_REVIEW": "Deterministic checks indicate follow-up review is still needed before merge or release.",
        "NOT_READY": "Deterministic checks indicate the change should not merge or release yet.",
    }
    return templates[gate_recommendation]


def _fallback_output(inp: PRSExplainInput, *, reason: str) -> PRSExplainOutput:
    BRAIN_PRS_EXPLAINER_FALLBACK_TOTAL.labels(reason).inc()
    return PRSExplainOutput(
        headline=f"PRS {inp.band} ({inp.score}/100)",
        summary_paragraph=f"Deterministic readiness facts place this change at {inp.score}/100 with a {inp.gate_recommendation} verdict.",
        top_drivers_human=[_humanize_reason_code(fact.code) for fact in inp.drivers[:3]],
        improvement_actions_human=[_humanize_reason_code(fact.code) for fact in inp.improvements[:3]],
        gate_rationale_human=_gate_rationale_template(inp.gate_recommendation),
        evidence_completeness_human=f"Evidence {round(inp.evidence_completeness * 100)}% complete",
        cited_reason_codes=[],
        cited_improvement_codes=[],
        degraded=True,
    )


def _parse_json_block(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.startswith("```")]
        text = "\n".join(lines).strip()
    return json.loads(text)


def _build_messages(redacted_payload: dict[str, Any], *, correction_suffix: str = "") -> list[dict[str, str]]:
    prompt = _prompt_template().replace("{{ evidence }}", json.dumps(redacted_payload, sort_keys=True, default=str))
    if correction_suffix:
        prompt = f"{prompt}\n\n{correction_suffix}"
    return [
        {
            "role": "system",
            "content": "Translate the supplied deterministic facts into human-readable text. You may not add facts. You may not infer new severities. You may not name internal services unless a placeholder label is provided. You may not change the verdict (READY / NEEDS_REVIEW / NOT_READY) - it is supplied by the caller and reproduced as-is.",
        },
        {"role": "user", "content": prompt},
    ]


def _citation_safe(inp: PRSExplainInput, out: PRSExplainOutput) -> bool:
    reason_codes = {item.code for item in inp.drivers}
    improvement_codes = {item.code for item in inp.improvements}
    return set(out.cited_reason_codes).issubset(reason_codes) and set(out.cited_improvement_codes).issubset(improvement_codes)


async def explain_prs(
    inp: PRSExplainInput,
    *,
    llm: LiteLLM | None = None,
    flags: Any = None,
    now_fn: Any = None,
) -> PRSExplainOutput:
    started = asyncio.get_running_loop().time()
    client = llm or get_llm_client()
    if not _flag_value(flags, "PRS_LLM_EXPLAIN_ENABLED", False):
        return _fallback_output(inp, reason="disabled")

    try:
        redacted_payload, _ = get_redactor().redact_payload(_json_safe_payload(inp))
    except Exception:
        BRAIN_PRS_EXPLAINER_REDACTOR_ERROR_TOTAL.inc()
        return _fallback_output(inp, reason="redactor")

    max_tokens = int(_flag_value(flags, "PRS_LLM_MAX_TOKENS", 800))
    timeout_ms = int(_flag_value(flags, "PRS_LLM_TIMEOUT_MS", 15000))
    retry_budget = int(_flag_value(flags, "PRS_LLM_RETRY_BUDGET", 1))
    model = _flag_value(flags, "PRS_LLM_MODEL", None) or "brain-generator"
    allowed_atom_ids = {f"chg_{item.code.upper()[:20]}" for item in inp.drivers[:5]} or {"chg_PLACEHOLDER0000000000"}

    last_reason = "validation"
    for attempt in range(retry_budget + 1):
        correction_suffix = ""
        if attempt:
            correction_suffix = (
                "Return strict JSON only. Keep cited_reason_codes within the provided driver codes and "
                "cited_improvement_codes within the provided improvement codes."
            )
        try:
            with _patched_litellm(client):
                raw_text, report = await asyncio.wait_for(
                    gcr_loop(
                        org_id=inp.org_id,
                        facts=[
                            {
                                "atom_id": atom_id,
                                "summary": json.dumps(redacted_payload, sort_keys=True, default=str),
                            }
                            for atom_id in sorted(allowed_atom_ids)
                        ],
                        allowed_atom_ids=allowed_atom_ids,
                        user_question=_build_messages(redacted_payload, correction_suffix=correction_suffix)[1]["content"],
                        max_iters=1,
                    ),
                    timeout=timeout_ms / 1000,
                )
            if not raw_text or not report.get("ok"):
                last_reason = "grounding"
                continue
            verify = await hallucination_verifier.verify_citations(
                org_id=inp.org_id,
                narrative=raw_text,
                allowed_atom_ids=allowed_atom_ids,
            )
            if not verify.get("ok"):
                last_reason = "citation"
                continue
            candidate = PRSExplainOutput.model_validate(_parse_json_block(raw_text))
            if not _citation_safe(inp, candidate):
                last_reason = "citation"
                continue
            BRAIN_PRS_EXPLAINER_RUN_TOTAL.labels(str(inp.org_id), "ok").inc()
            BRAIN_PRS_EXPLAINER_RUN_LATENCY_MS.labels(str(inp.org_id), "ok").observe((asyncio.get_running_loop().time() - started) * 1000.0)
            return candidate
        except asyncio.TimeoutError:
            last_reason = "timeout"
        except Exception:
            last_reason = "provider_error"
    BRAIN_PRS_EXPLAINER_RUN_TOTAL.labels(str(inp.org_id), "fallback").inc()
    BRAIN_PRS_EXPLAINER_RUN_LATENCY_MS.labels(str(inp.org_id), "fallback").observe((asyncio.get_running_loop().time() - started) * 1000.0)
    return _fallback_output(inp, reason=last_reason)


@contextmanager
def _patched_litellm(client: LiteLLM):
    import sys
    gcr_mod = sys.modules["brain_assembler.quality.gcr_loop"]
    original = gcr_mod.litellm
    gcr_mod.litellm = lambda: client
    try:
        yield
    finally:
        gcr_mod.litellm = original


async def run(
    inp: ReadinessExplainInput,
    *,
    llm_client: LiteLLM | None = None,
) -> ReadinessExplainOutput:
    client = llm_client or get_llm_client()
    redactor = get_redactor()
    facts = {
        "reasons": [item.model_dump(mode="json") for item in inp.snapshot.reasons[:5]],
        "precedents": [item.model_dump(mode="json") for item in inp.snapshot.precedents[:5]],
        "evidence_atom_ids": inp.snapshot.evidence_atom_ids,
    }
    redacted_facts, _ = redactor.redact_payload(facts)
    prompt = _prompt_template().replace(
        "{{ evidence }}",
        json.dumps(redacted_facts, sort_keys=True, default=str),
    )
    user_question = prompt
    try:
        with _patched_litellm(client):
            narrative, report = await gcr_loop(
                org_id=inp.org_id,
                facts=[
                    {"atom_id": atom_id, "summary": json.dumps(redacted_facts, default=str)}
                    for atom_id in inp.snapshot.evidence_atom_ids[:5]
                ],
                allowed_atom_ids=set(inp.snapshot.evidence_atom_ids),
                user_question=user_question,
                max_iters=2,
            )
    except TimeoutError:
        return degraded_null_narrative(inp, reason="llm_timeout")
    except Exception:
        return degraded_null_narrative(inp, reason="llm_unavailable")

    if not narrative or not report.get("ok"):
        return degraded_null_narrative(inp, reason="llm_grounding_failed")

    verify = await hallucination_verifier.verify_citations(
        org_id=inp.org_id,
        narrative=narrative,
        allowed_atom_ids=set(inp.snapshot.evidence_atom_ids),
    )
    if not verify.get("ok"):
        return degraded_null_narrative(inp, reason="llm_grounding_failed")

    return ReadinessExplainOutput(
        narrative=narrative[:1000],
        top_reasons=[item.evidence[:120] for item in inp.snapshot.reasons[:5]],
        cited_atom_ids=list(verify.get("cited_atoms") or []),
        degraded=False,
        degraded_reason=None,
    )


async def build(req: Any) -> dict[str, Any]:
    inp = ReadinessExplainInput(
        org_id=req.org_id,
        change_id=req.inputs["change_id"],
        snapshot=req.inputs["snapshot"],
    )
    return (await run(inp)).model_dump(mode="json")
