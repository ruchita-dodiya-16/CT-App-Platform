import pytest
from pydantic import ValidationError

from services.mcp_security.llm_contracts import (
    DiffCandidateGeneratorOutput,
    GraphVerifierOutput,
    IntentClassifierOutput,
    PlanCriticOutput,
)


def test_intent_output_rejects_unknown_letter():
    with pytest.raises(ValidationError):
        IntentClassifierOutput.model_validate(
            {
                "task_types": ["crud"],
                "stride_ai_letters": ["UNKNOWN"],
                "trust_boundaries_crossed": ["none"],
                "object_id_in_path": False,
            }
        )


def test_plan_critic_status_complete_rejects_nonempty_missing():
    with pytest.raises(ValidationError):
        PlanCriticOutput.model_validate(
            {
                "status": "complete",
                "missing_controls": ["authn_dependency"],
                "insecure_controls": [],
                "security_findings": [],
                "evidence": {"authn_dependency": "missing"},
            }
        )


def test_plan_critic_status_insecure_requires_insecure_controls():
    with pytest.raises(ValidationError):
        PlanCriticOutput.model_validate(
            {
                "status": "insecure",
                "missing_controls": [],
                "insecure_controls": [],
                "security_findings": ["User-Agent is attacker-controlled."],
                "evidence": {},
            }
        )


def test_plan_critic_rejects_overlap_between_missing_and_insecure():
    with pytest.raises(ValidationError):
        PlanCriticOutput.model_validate(
            {
                "status": "insecure",
                "missing_controls": ["per_object_authz"],
                "insecure_controls": ["per_object_authz"],
                "security_findings": ["test"],
                "evidence": {"per_object_authz": "test"},
            }
        )


def test_diff_candidate_rejects_unknown_category():
    with pytest.raises(ValidationError):
        DiffCandidateGeneratorOutput.model_validate(
            {
                "candidates": [
                    {
                        "category": "unknown_category",
                        "where": "file.py:L1",
                        "rationale_short": "test",
                        "evidence_lines": [1],
                    }
                ]
            }
        )


def test_diff_candidate_where_regex():
    with pytest.raises(ValidationError):
        DiffCandidateGeneratorOutput.model_validate(
            {
                "candidates": [
                    {
                        "category": "broken_object_auth",
                        "where": "invalid_format",
                        "rationale_short": "test",
                        "evidence_lines": [1],
                    }
                ]
            }
        )


def test_diff_candidate_where_range_is_allowed():
    result = DiffCandidateGeneratorOutput.model_validate(
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "main.py:L2-L4",
                    "rationale_short": "test",
                    "evidence_lines": [2, 3, 4],
                }
            ]
        }
    )
    assert result.candidates[0].where == "main.py:L2-L4"


# ── GraphVerifierOutput ─────────────────────────────────────────────────


_GRAPH_VERIFIER_VALID = {
    "verdict": "true_positive",
    "confidence": 0.8,
    "reasoning": "user_id flows from path to SQL without validation.",
    "evidence_nodes": ["function:read_user"],
    "missing_context": [],
    "suggested_fix": "Use parameterised queries.",
}


def test_graph_verifier_happy_path():
    model = GraphVerifierOutput.model_validate(_GRAPH_VERIFIER_VALID)
    assert model.verdict == "true_positive"
    assert model.confidence == 0.8


def test_graph_verifier_rejects_unknown_verdict():
    payload = {**_GRAPH_VERIFIER_VALID, "verdict": "maybe"}
    with pytest.raises(ValidationError):
        GraphVerifierOutput.model_validate(payload)


def test_graph_verifier_rejects_out_of_range_confidence():
    with pytest.raises(ValidationError):
        GraphVerifierOutput.model_validate({**_GRAPH_VERIFIER_VALID, "confidence": 1.5})


def test_graph_verifier_rejects_overlong_reasoning():
    with pytest.raises(ValidationError):
        GraphVerifierOutput.model_validate({**_GRAPH_VERIFIER_VALID, "reasoning": "x" * 1201})


def test_graph_verifier_forbids_extra_fields():
    with pytest.raises(ValidationError):
        GraphVerifierOutput.model_validate({**_GRAPH_VERIFIER_VALID, "extra": "nope"})


def test_graph_verifier_requires_all_fields():
    incomplete = dict(_GRAPH_VERIFIER_VALID)
    incomplete.pop("missing_context")
    with pytest.raises(ValidationError):
        GraphVerifierOutput.model_validate(incomplete)
