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
    READINESS_SNAPSHOT = "readiness_snapshot"

    # ------------------------------------------------------------------
    # Provenance & compliance evidence
    # ------------------------------------------------------------------
    PROVENANCE = "provenance"
    COMPLIANCE_EVIDENCE = "compliance_evidence"

    # ==================================================================
    # Strategy doc atoms — appended at end to keep prior ordering stable.
    # New entries are STRING values; appending here is safe for any
    # downstream code that pickles/serialises by member name.
    # See brain-context-contract plan §3.1.
    # ==================================================================

    # ------------------------------------------------------------------
    # Work (Jira / Linear / Asana / GitHub-issues / OKR / Roadmap)
    # ------------------------------------------------------------------
    TICKET = "ticket"
    EPIC = "epic"
    SPRINT = "sprint"
    OKR = "okr"
    ROADMAP_ITEM = "roadmap_item"

    # ------------------------------------------------------------------
    # Operations (deploy, release, CI, runtime, perf, capacity, flag, etc.)
    # ------------------------------------------------------------------
    DEPLOY = "deploy"
    RELEASE = "release"
    ROLLBACK = "rollback"
    CANARY = "canary"
    BUILD_ARTIFACT = "build_artifact"
    CI_RUN = "ci_run"
    RUNTIME_ERROR = "runtime_error"
    ALERT = "alert"
    SLO_BUDGET = "slo_budget"
    PERFORMANCE = "performance"
    CAPACITY = "capacity"
    FEATURE_FLAG = "feature_flag"
    POSTMORTEM = "postmortem"
    RUNBOOK = "runbook"
    COST = "cost"
    TIME_WINDOW = "time_window"
    ON_CALL = "on_call"

    # ------------------------------------------------------------------
    # Knowledge (docs, ADR, RFC, patterns, library recs)
    # ------------------------------------------------------------------
    DOCUMENT = "document"
    RFC = "rfc"
    ADR = "adr"
    MEETING_DECISION = "meeting_decision"
    PATTERN = "pattern"
    ANTIPATTERN = "antipattern"
    LIBRARY_RECOMMENDATION = "library_recommendation"

    # ------------------------------------------------------------------
    # Business (customer, commitment, impact, metric)
    # ------------------------------------------------------------------
    CUSTOMER = "customer"
    CUSTOMER_IMPACT = "customer_impact"
    COMMITMENT = "commitment"
    BUSINESS_METRIC = "business_metric"

    # ------------------------------------------------------------------
    # Risk & compliance extensions
    # ------------------------------------------------------------------
    SECRET_LEAK = "secret_leak"
    LICENSE = "license"
    SBOM = "sbom"
    DATA_CLASSIFICATION = "data_classification"
    POLICY_EXCEPTION = "policy_exception"

    # ------------------------------------------------------------------
    # Access & presence (TTLs enforced at the topic + writer layer)
    # ------------------------------------------------------------------
    ACCESS_GRANT = "access_grant"
    JIT_ACCESS = "jit_access"
    PERMISSION_REQUEST = "permission_request"
    LIVE_ACTIVITY = "live_activity"  # TTL ~30 min
    PRESENCE = "presence"  # ephemeral

    # ------------------------------------------------------------------
    # Identity (derived; nightly batch)
    # ------------------------------------------------------------------
    EXPERTISE = "expertise"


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
