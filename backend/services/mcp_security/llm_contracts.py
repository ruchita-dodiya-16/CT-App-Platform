from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

_WHERE_RE = re.compile(r"^[A-Za-z0-9_./\\-]+:L\d+(?:-L\d+)?$")


class IntentClassifierOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    task_types: list[
        Literal["crud", "state_change", "external_http", "file_io", "auth", "llm_agent", "microservices", "read_only"]
    ]
    stride_ai_letters: list[Literal["S", "T", "R", "I", "D", "E", "PI", "MP", "CC", "HV"]]
    trust_boundaries_crossed: list[
        Literal["user→backend", "frontend→backend", "service→service", "backend→external", "none"]
    ]
    object_id_in_path: bool


class PlanCriticEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlanCriticOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["complete", "incomplete", "insecure"]
    missing_controls: list[str]
    insecure_controls: list[str]
    security_findings: list[str]
    evidence: dict[str, str]

    @model_validator(mode="after")
    def _consistency(self) -> "PlanCriticOutput":
        overlap = set(self.missing_controls).intersection(self.insecure_controls)
        if overlap:
            raise ValueError("missing_controls and insecure_controls must not overlap")
        if self.status == "complete" and (self.missing_controls or self.insecure_controls):
            raise ValueError("status=complete requires empty missing_controls and insecure_controls")
        if self.status == "incomplete" and not self.missing_controls:
            raise ValueError("status=incomplete requires non-empty missing_controls")
        if self.insecure_controls and self.status != "insecure":
            raise ValueError("insecure_controls require status=insecure")
        if self.status == "insecure" and not self.insecure_controls:
            raise ValueError("status=insecure requires non-empty insecure_controls")
        if self.status == "insecure" and not self.security_findings:
            raise ValueError("status=insecure requires non-empty security_findings")
        return self


class DiffCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    category: Literal[
        "broken_object_auth",
        "missing_state_precondition",
        "input_tampering",
        "race_condition",
        "workflow_bypass",
        "ssrf",
        "secrets_in_code",
        "cors_misconfig",
        "csrf_missing",
        "prompt_injection",
        "context_confusion",
        "rate_limit_missing",
        "idempotency_missing",
        "insecure_logging",
        "weak_crypto",
        "client_trusted_calc",
    ]
    where: str
    rationale_short: str
    evidence_lines: list[int]

    @field_validator("where")
    @classmethod
    def _where_regex(cls, value: str) -> str:
        if not _WHERE_RE.fullmatch(value):
            raise ValueError("where must match <file>:L<line> or <file>:L<start>-L<end>")
        return value


class DiffCandidateGeneratorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidates: list[DiffCandidate]


class GraphVerifierOutput(BaseModel):
    """Strict verdict contract for the per-finding graph verifier LLM.

    The secure_graph_verifier agent receives a single candidate graph
    finding + its subgraph slice and must return this object unchanged.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: Literal["true_positive", "false_positive", "uncertain"]
    confidence: float
    reasoning: str
    evidence_nodes: list[str]
    missing_context: list[str]
    suggested_fix: str

    @field_validator("confidence")
    @classmethod
    def _confidence_range(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        return value

    @field_validator("reasoning")
    @classmethod
    def _reasoning_length(cls, value: str) -> str:
        if len(value) > 1200:
            raise ValueError("reasoning must be at most 1200 chars")
        return value

    @field_validator("suggested_fix")
    @classmethod
    def _fix_length(cls, value: str) -> str:
        if len(value) > 600:
            raise ValueError("suggested_fix must be at most 600 chars")
        return value

    @model_validator(mode="after")
    def _consistency(self) -> "GraphVerifierOutput":
        if self.verdict == "uncertain" and not self.missing_context:
            raise ValueError(
                "verdict=uncertain requires at least one missing_context item",
            )
        return self
