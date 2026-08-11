"""Threat-universe atoms — Threat / CWE / MITRE_TECHNIQUE / CAPEC / ATLAS /
D3FEND / Exploitability / KnownExploited / AttackPattern / AdversarialAI /
DefensiveTechnique. One file, all subclasses, narrow Pydantic payloads."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType

Severity = Literal["info", "low", "medium", "high", "critical"]


class ThreatPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    severity: Severity = "medium"
    cwe_id: str | None = None
    mitre_technique_id: str | None = None
    affected_repo: str | None = None
    affected_path: str | None = None
    summary: str
    suggested_remediation: str | None = None


class ThreatAtom(BaseAtom):
    type: Literal[AtomType.THREAT] = AtomType.THREAT
    payload: ThreatPayload  # type: ignore[assignment]


class CWEPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    cwe_id: str  # e.g. "CWE-89"
    name: str
    abstraction: Literal["Pillar", "Class", "Base", "Variant", "Compound", "Other"] = "Base"
    summary: str
    likelihood_of_exploit: Literal["Low", "Medium", "High", "Unknown"] = "Unknown"


class CWEAtom(BaseAtom):
    type: Literal[AtomType.CWE] = AtomType.CWE
    payload: CWEPayload  # type: ignore[assignment]


class MitreTechniquePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    technique_id: str  # e.g. "T1190"
    name: str
    tactic: list[str]
    summary: str
    platforms: list[str] = Field(default_factory=list)
    is_subtechnique: bool = False


class MitreTechniqueAtom(BaseAtom):
    type: Literal[AtomType.MITRE_TECHNIQUE] = AtomType.MITRE_TECHNIQUE
    payload: MitreTechniquePayload  # type: ignore[assignment]


class AttackPatternPayload(BaseModel):
    """CAPEC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capec_id: str
    name: str
    likelihood: Literal["Low", "Medium", "High", "Unknown"] = "Unknown"
    typical_severity: Severity = "medium"
    summary: str
    related_cwes: list[str] = Field(default_factory=list)


class AttackPatternAtom(BaseAtom):
    type: Literal[AtomType.ATTACK_PATTERN] = AtomType.ATTACK_PATTERN
    payload: AttackPatternPayload  # type: ignore[assignment]


class AdversarialAIPayload(BaseModel):
    """MITRE ATLAS — adversarial-ML / LLM threat."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    atlas_id: str
    name: str
    tactic: list[str]
    summary: str
    techniques: list[str] = Field(default_factory=list)


class AdversarialAIAtom(BaseAtom):
    type: Literal[AtomType.ADVERSARIAL_AI] = AtomType.ADVERSARIAL_AI
    payload: AdversarialAIPayload  # type: ignore[assignment]


class DefensiveTechniquePayload(BaseModel):
    """MITRE D3FEND."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    d3fend_id: str
    name: str
    summary: str
    counters: list[str] = Field(default_factory=list)  # MITRE technique IDs countered


class DefensiveTechniqueAtom(BaseAtom):
    type: Literal[AtomType.DEFENSIVE_TECHNIQUE] = AtomType.DEFENSIVE_TECHNIQUE
    payload: DefensiveTechniquePayload  # type: ignore[assignment]


class ExploitabilityPayload(BaseModel):
    """EPSS — Exploit Prediction Scoring System."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cve_id: str
    epss_score: Annotated[float, Field(ge=0.0, le=1.0)]
    percentile: Annotated[float, Field(ge=0.0, le=1.0)]
    score_date: str  # ISO date


class ExploitabilityAtom(BaseAtom):
    type: Literal[AtomType.EXPLOITABILITY] = AtomType.EXPLOITABILITY
    payload: ExploitabilityPayload  # type: ignore[assignment]


class KnownExploitedPayload(BaseModel):
    """CISA Known Exploited Vulnerabilities catalogue."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cve_id: str
    vendor: str
    product: str
    vulnerability_name: str
    date_added: str
    short_description: str
    required_action: str
    due_date: str | None = None
    ransomware_use: bool = False


class KnownExploitedAtom(BaseAtom):
    type: Literal[AtomType.KNOWN_EXPLOITED] = AtomType.KNOWN_EXPLOITED
    payload: KnownExploitedPayload  # type: ignore[assignment]


__all__ = [
    "AdversarialAIAtom",
    "AdversarialAIPayload",
    "AttackPatternAtom",
    "AttackPatternPayload",
    "CWEAtom",
    "CWEPayload",
    "DefensiveTechniqueAtom",
    "DefensiveTechniquePayload",
    "ExploitabilityAtom",
    "ExploitabilityPayload",
    "KnownExploitedAtom",
    "KnownExploitedPayload",
    "MitreTechniqueAtom",
    "MitreTechniquePayload",
    "Severity",
    "ThreatAtom",
    "ThreatPayload",
]
