# SCA v2.5 - Spec §12 REST API schemas
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from services.sca.models import VerifyDependenciesResult


class PackageRefModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    version: str | None = Field(default=None, max_length=255)


class ProvenanceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deterministic_signals_used: list[str] = Field(default_factory=list, max_length=64)
    packages_referenced: list[PackageRefModel] = Field(default_factory=list, max_length=64)
    advisories_referenced: list[str] = Field(default_factory=list, max_length=64)
    reasoning_inputs: list[str] = Field(default_factory=list, max_length=64)


class LLMAugmentationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["advisory", "explanatory", "suggested_remediation", "semantic_assist", "user_assistance"]
    confidence: Literal["high", "medium", "low"]
    text: str = Field(..., max_length=8000)
    provenance: ProvenanceModel
    rationale: str = Field(..., max_length=4000)
    model_id: str = Field(..., max_length=128)
    prompt_version: str = Field(..., max_length=64)
    cache_hit: bool = False
    generated_at: str = Field(..., max_length=64)
    redaction_applied: bool = False


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(..., max_length=255)
    audience: Literal["developer", "executive"] = "developer"
    run_id: str | None = Field(default=None, max_length=64)
    deterministic_result: VerifyDependenciesResult


class RemediateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    max_candidates: int = Field(default=5, ge=1, le=5)
    deterministic_result: VerifyDependenciesResult


class SemanticReachabilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str
    deterministic_result: VerifyDependenciesResult


class CopilotScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int
    repo: str | None = None
    run_id: str | None = None


class CopilotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(..., max_length=128)
    question: str = Field(..., max_length=4000)
    scope: CopilotScope
    deterministic_result: VerifyDependenciesResult


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invocation_id: int | None = None
    finding_id: str | None = None
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=2000)
