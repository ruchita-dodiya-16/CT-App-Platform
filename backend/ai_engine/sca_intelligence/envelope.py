# SCA v2.5 - Spec §3 Trust envelope
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from services.sca.models import VerifyDependenciesResult, _rebuild_with_augmentation

LLM_KIND = Literal["advisory", "explanatory", "suggested_remediation", "semantic_assist", "user_assistance"]
CONFIDENCE = Literal["high", "medium", "low"]


class PackageRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    version: str | None = Field(default=None, max_length=255)


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    deterministic_signals_used: list[str] = Field(default_factory=list, max_length=64)
    packages_referenced: list[PackageRef] = Field(default_factory=list, max_length=64)
    advisories_referenced: list[str] = Field(default_factory=list, max_length=64)
    reasoning_inputs: list[str] = Field(default_factory=list, max_length=64)


class LLMAugmentation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: LLM_KIND
    confidence: CONFIDENCE
    text: str = Field(..., max_length=8000)
    provenance: Provenance
    rationale: str = Field(..., max_length=4000)
    model_id: str = Field(..., max_length=128)
    prompt_version: str = Field(..., max_length=64)
    cache_hit: bool = False
    generated_at: str = Field(..., max_length=64)
    redaction_applied: bool = False


class EnvelopeRejection(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def build_allowed_set(result: VerifyDependenciesResult) -> tuple[set[tuple[str, str]], set[str]]:
    pkgs: set[tuple[str, str]] = set()
    advs: set[str] = set()
    for finding in (*result.blocked_packages, *result.risky_packages):
        if finding.ecosystem in {"npm", "pypi"}:
            pkgs.add((finding.ecosystem, finding.name))
        for advisory in finding.advisories:
            advs.add(advisory.id)
    for safer in result.safer_versions:
        pkgs.add((safer.ecosystem, safer.name))
    for alternative in result.safer_alternatives:
        pkgs.add((alternative.ecosystem, alternative.name))
        pkgs.add((alternative.ecosystem, alternative.alternative))
    return pkgs, advs


def validate_envelope(envelope: LLMAugmentation, result: VerifyDependenciesResult) -> None:
    allowed_pkgs, allowed_advs = build_allowed_set(result)
    for ref in envelope.provenance.packages_referenced:
        if (ref.ecosystem, ref.name) not in allowed_pkgs:
            raise EnvelopeRejection(f"package_not_in_provenance:{ref.ecosystem}:{ref.name}")
    for adv in envelope.provenance.advisories_referenced:
        if adv not in allowed_advs:
            raise EnvelopeRejection(f"advisory_not_in_provenance:{adv}")


_rebuild_with_augmentation()
