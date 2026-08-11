"""Atom type vocabulary. THIS is the schema gate — adding a new atom type
requires PR-template review and an ADR if the contract changes."""

from __future__ import annotations

from enum import StrEnum


class AtomType(StrEnum):
    """All atom types in V1. Centralized so schema explosion is impossible."""

    # ------------------------------------------------------------------
    # Code & architecture
    # ------------------------------------------------------------------
    CODE = "code"
    FUNCTION = "function"
    IMPORT = "import"
    REPO = "repo"
    SERVICE = "service"
    DATA_STORE = "data_store"
    TRUST_BOUNDARY = "trust_boundary"
    ARCHITECTURE_RULE = "architecture_rule"

    # ------------------------------------------------------------------
    # Threat universe (8 types — feeds NVD/MITRE/EPSS/CISA-KEV/etc.)
    # ------------------------------------------------------------------
    THREAT = "threat"
    CWE = "cwe"
    MITRE_TECHNIQUE = "mitre_technique"
    MITRE_CAPEC = "mitre_capec"
    MITRE_ATLAS = "mitre_atlas"
    MITRE_D3FEND = "mitre_d3fend"
    EXPLOITABILITY = "exploitability"
    KNOWN_EXPLOITED = "known_exploited"
    ATTACK_PATTERN = "attack_pattern"
    ADVERSARIAL_AI = "adversarial_ai"
    DEFENSIVE_TECHNIQUE = "defensive_technique"

    # ------------------------------------------------------------------
    # Policy & compliance
    # ------------------------------------------------------------------
    POLICY = "policy"
    COMPLIANCE_FRAMEWORK = "compliance_framework"

    # ------------------------------------------------------------------
    # Decision / governance / merge / review
    # ------------------------------------------------------------------
    GOVERNANCE_TRACE = "governance_trace"
    DECISION = "decision"
    REVIEW = "review"
    MERGE = "merge"

    # ------------------------------------------------------------------
    # Person / team / agent
    # ------------------------------------------------------------------
    PERSON = "person"
    TEAM = "team"
    AGENT = "agent"

    # ------------------------------------------------------------------
    # Intent / IDE / discussion
    # ------------------------------------------------------------------
    INTENT = "intent"
    IDE_PROMPT = "ide_prompt"
    DISCUSSION = "discussion"

    # ------------------------------------------------------------------
    # External intel
    # ------------------------------------------------------------------
    EXTERNAL_INTEL = "external_intel"

    # ------------------------------------------------------------------
    # Change umbrella + feedback loop + runtime + addendum verify
    # ------------------------------------------------------------------
    CHANGE = "change"
    FEEDBACK = "feedback"
    INCIDENT = "incident"
    DEPENDENCY = "dependency"
    VERIFICATION = "verification"

    # ------------------------------------------------------------------
    # Provenance & compliance evidence
    # ------------------------------------------------------------------
    PROVENANCE = "provenance"
    COMPLIANCE_EVIDENCE = "compliance_evidence"


# Convenience grouping used by linkers / assembler strategies.
THREAT_LIKE_TYPES: frozenset[AtomType] = frozenset(
    {
        AtomType.THREAT,
        AtomType.CWE,
        AtomType.MITRE_TECHNIQUE,
        AtomType.MITRE_CAPEC,
        AtomType.MITRE_ATLAS,
        AtomType.MITRE_D3FEND,
        AtomType.ATTACK_PATTERN,
        AtomType.ADVERSARIAL_AI,
        AtomType.EXPLOITABILITY,
        AtomType.KNOWN_EXPLOITED,
    }
)

CODE_LIKE_TYPES: frozenset[AtomType] = frozenset(
    {AtomType.CODE, AtomType.FUNCTION, AtomType.IMPORT, AtomType.REPO}
)

ARCHITECTURE_TYPES: frozenset[AtomType] = frozenset(
    {
        AtomType.SERVICE,
        AtomType.DATA_STORE,
        AtomType.TRUST_BOUNDARY,
        AtomType.ARCHITECTURE_RULE,
    }
)
