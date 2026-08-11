"""Framework-to-graph-query mapping registry.

Each ControlMapping defines:
- Which compliance framework/control it satisfies
- A parameterized Cypher query (with $org_id and $since_iso) that collects evidence
- A Jinja2 evidence_template for human-readable narrative
- Metadata for attestation workflow (severity, attestation_type)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ControlMapping:
    framework: Literal["soc2", "iso_27001", "eu_ai_act"]
    control_id: str
    control_name: str
    description: str
    cypher_query: str
    required_fields: list[str]
    evidence_template: str
    severity: Literal["required", "recommended"]
    attestation_type: Literal["automated", "human_review_needed"]


# ---------------------------------------------------------------------------
# SOC 2 Type II — Trust Service Criteria
# ---------------------------------------------------------------------------

_SOC2_CC6_1 = ControlMapping(
    framework="soc2",
    control_id="CC6.1",
    control_name="Logical Access Controls",
    description="Logical access to information assets is restricted through authentication and authorization mechanisms.",
    cypher_query="""
        MATCH (a:AuditLogEntry)
        WHERE a.org_id = $org_id AND datetime(toString(a.created_at)) >= datetime($since_iso)
          AND a.surface IN ['ingest', 'verify', 'feedback', 'agent_action']
        RETURN a.actor AS actor, a.surface AS surface,
               a.created_at AS timestamp, a.request_id AS request_id
        ORDER BY a.created_at DESC
        LIMIT 200
    """,
    required_fields=["actor", "surface", "timestamp"],
    evidence_template=(
        "Access event: {{ actor }} performed {{ surface }} at {{ timestamp }} (request {{ request_id }})."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC7_2 = ControlMapping(
    framework="soc2",
    control_id="CC7.2",
    control_name="Monitoring Activities",
    description="The entity monitors system components for anomalies and evaluates them to determine if they represent security events.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(ag:AgentAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id, ag.atom_id AS agent_id,
               ag.agent_kind AS agent_kind,
               v.verdict AS verdict, v.score AS score,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "agent_id", "verdict"],
    evidence_template=(
        "Agent {{ agent_id }} ({{ agent_kind }}) produced change {{ change_id }}. "
        "Verification verdict: {{ verdict }} (score {{ score }})."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC8_1 = ControlMapping(
    framework="soc2",
    control_id="CC8.1",
    control_name="Change Management",
    description="Changes to infrastructure and software are authorized, designed, developed, configured, documented, tested, approved, and implemented.",
    cypher_query="""
        MATCH (c:ChangeAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_DECISION]->(d:DecisionAtom)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        OPTIONAL MATCH (c)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        OPTIONAL MATCH (c)<-[:MERGED]-(m:MergeAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id, c.title AS title,
               d.atom_id AS decision_id, d.verdict AS decision_verdict,
               r.atom_id AS review_id, r.reviewer AS reviewer, r.is_human AS is_human_review,
               v.atom_id AS verification_id, v.verdict AS verification_verdict,
               m.atom_id AS merge_id,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "decision_id", "review_id", "verification_id"],
    evidence_template=(
        "Change {{ change_id }} ({{ title }}): decision={{ decision_verdict }}, "
        "review by {{ reviewer }} (human={{ is_human_review }}), "
        "verification={{ verification_verdict }}, merge={{ merge_id }}."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_PI1_1 = ControlMapping(
    framework="soc2",
    control_id="PI1.1",
    control_name="Processing Integrity",
    description="The entity uses processing integrity controls to ensure that system processing is complete, accurate, timely, and authorized.",
    cypher_query="""
        MATCH (v:VerificationAtom)
        WHERE v.org_id = $org_id AND v.superseded_by IS NULL
          AND datetime(toString(v.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (v)<-[:HAS_VERIFICATION]-(c:ChangeAtom)
        OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(gt:GovernanceTraceAtom)
        RETURN v.atom_id AS verification_id, v.verdict AS verdict, v.score AS score,
               coalesce(c.id, c.atom_id) AS change_id,
               gt.atom_id AS governance_trace_id, gt.pass_rate AS pass_rate,
               v.created_at AS timestamp
        ORDER BY v.created_at DESC
        LIMIT 200
    """,
    required_fields=["verification_id", "verdict", "score"],
    evidence_template=(
        "Verification {{ verification_id }} for change {{ change_id }}: "
        "verdict={{ verdict }}, score={{ score }}, governance pass_rate={{ pass_rate }}."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC2_1 = ControlMapping(
    framework="soc2",
    control_id="CC2.1",
    control_name="Information Communication",
    description="The entity obtains or generates and uses relevant, quality information to support the functioning of internal control.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:CONSUMED_CONTEXT]->(ctx)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        RETURN coalesce(c.id, c.atom_id) AS change_id, ctx.atom_id AS context_atom_id,
               labels(ctx)[0] AS context_type, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "context_atom_id", "context_type"],
    evidence_template=(
        "Change {{ change_id }} consumed context atom {{ context_atom_id }} (type: {{ context_type }})."
    ),
    severity="recommended",
    attestation_type="automated",
)

_SOC2_CC3_1 = ControlMapping(
    framework="soc2",
    control_id="CC3.1",
    control_name="Risk Assessment",
    description="The entity identifies, analyzes, and manages risks to achieve its objectives.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND v.verdict = 'block'
        OPTIONAL MATCH (c)-[:CAUSED_INCIDENT]->(i)
        RETURN coalesce(c.id, c.atom_id) AS change_id, v.atom_id AS verification_id,
               v.score AS risk_score, v.reasons AS reasons,
               i.atom_id AS incident_id, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "verification_id", "risk_score"],
    evidence_template=(
        "Risk detected: change {{ change_id }} blocked (score {{ risk_score }}). "
        "Reasons: {{ reasons }}. Incident: {{ incident_id | default('none') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC3_4 = ControlMapping(
    framework="soc2",
    control_id="CC3.4",
    control_name="Fraud Risk Factors",
    description="The entity identifies and assesses changes in the business that could significantly affect the system of internal control.",
    cypher_query="""
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id AND p.superseded_by IS NULL
          AND datetime(toString(p.created_at)) >= datetime($since_iso)
          AND p.superseded_by IS NULL
        OPTIONAL MATCH (p)<-[:APPLIED_POLICY]-(prov:ProvenanceAtom)
        RETURN p.atom_id AS policy_id, p.name AS policy_name,
               p.version AS policy_version,
               count(prov) AS times_applied, p.created_at AS timestamp
        ORDER BY p.created_at DESC
        LIMIT 200
    """,
    required_fields=["policy_id", "policy_name", "times_applied"],
    evidence_template=(
        "Policy {{ policy_id }} ({{ policy_name }} v{{ policy_version }}) applied {{ times_applied }} times in period."
    ),
    severity="recommended",
    attestation_type="automated",
)

_SOC2_CC5_2 = ControlMapping(
    framework="soc2",
    control_id="CC5.2",
    control_name="Control Activities",
    description="The entity deploys control activities through policies and procedures.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_PLAN_CHECK]->(gt:GovernanceTraceAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        RETURN coalesce(c.id, c.atom_id) AS change_id, gt.atom_id AS trace_id,
               gt.policy_id AS policy_id, gt.result AS result,
               gt.pass_rate AS pass_rate, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "trace_id", "result"],
    evidence_template=(
        "Governance check {{ trace_id }} on change {{ change_id }}: "
        "policy={{ policy_id }}, result={{ result }}, pass_rate={{ pass_rate }}."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC6_2 = ControlMapping(
    framework="soc2",
    control_id="CC6.2",
    control_name="Authentication Mechanisms",
    description="Prior to issuing system credentials and granting system access, the entity verifies the identity of the user.",
    cypher_query="""
        MATCH (a:AuditLogEntry)
        WHERE a.org_id = $org_id AND datetime(toString(a.created_at)) >= datetime($since_iso)
          AND a.surface = 'auth'
        RETURN a.actor AS actor, a.payload_hash AS payload_hash,
               a.created_at AS timestamp, a.request_id AS request_id
        ORDER BY a.created_at DESC
        LIMIT 200
    """,
    required_fields=["actor", "timestamp"],
    evidence_template=("Authentication event: {{ actor }} at {{ timestamp }} (request {{ request_id }})."),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC7_3 = ControlMapping(
    framework="soc2",
    control_id="CC7.3",
    control_name="Change Detection",
    description="The entity evaluates identified events to determine whether they represent potential incidents.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND v.verdict IN ['block', 'warn']
        RETURN coalesce(c.id, c.atom_id) AS change_id, v.atom_id AS verification_id,
               v.verdict AS verdict, v.score AS score,
               v.reasons AS reasons, c.created_at AS timestamp
        ORDER BY v.score ASC
        LIMIT 200
    """,
    required_fields=["change_id", "verification_id", "verdict"],
    evidence_template=(
        "Change detection: {{ change_id }} flagged ({{ verdict }}, score={{ score }}). Reasons: {{ reasons }}."
    ),
    severity="required",
    attestation_type="automated",
)

_SOC2_CC9_1 = ControlMapping(
    framework="soc2",
    control_id="CC9.1",
    control_name="Risk Mitigation",
    description="The entity identifies, selects, and develops risk mitigation activities.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND v.verdict = 'block'
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE r.is_human = true
        RETURN coalesce(c.id, c.atom_id) AS change_id, v.verdict AS initial_verdict,
               r.atom_id AS review_id, r.reviewer AS reviewer,
               r.verdict AS review_verdict, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "initial_verdict"],
    evidence_template=(
        "Risk mitigation: change {{ change_id }} initially blocked, "
        "human review by {{ reviewer }}: {{ review_verdict }}."
    ),
    severity="recommended",
    attestation_type="human_review_needed",
)

# ---------------------------------------------------------------------------
# ISO 27001:2022 — Annex A Controls
# ---------------------------------------------------------------------------

_ISO_A5_23 = ControlMapping(
    framework="iso_27001",
    control_id="A.5.23",
    control_name="Information Security for Cloud Services",
    description="Processes for acquisition, use, management, and exit from cloud services shall be established.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
        RETURN prov.atom_id AS provenance_id, prov.agent_id AS agent_id,
               prov.agent_kind AS agent_kind, prov.trigger AS trigger,
               prov.model_id AS model_id, prov.output_kind AS output_kind,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "agent_id", "model_id"],
    evidence_template=(
        "Agent action: {{ agent_id }} ({{ agent_kind }}) used model {{ model_id }}, "
        "trigger={{ trigger }}, output={{ output_kind }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A8_9 = ControlMapping(
    framework="iso_27001",
    control_id="A.8.9",
    control_name="Configuration Management",
    description="Configurations, including security configurations, of hardware, software, services and networks shall be established, documented, implemented, monitored, and reviewed.",
    cypher_query="""
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id AND p.superseded_by IS NULL
          AND datetime(toString(p.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (p)-[:REPLACED_BY]->(successor:PolicyAtom)
        RETURN p.atom_id AS policy_id, p.name AS policy_name,
               p.version AS version, p.created_at AS created_at,
               successor.atom_id AS superseded_by,
               successor.version AS successor_version
        ORDER BY p.created_at DESC
        LIMIT 200
    """,
    required_fields=["policy_id", "policy_name", "version"],
    evidence_template=(
        "Policy configuration: {{ policy_name }} v{{ version }} "
        "({{ policy_id }}), superseded_by={{ superseded_by | default('active') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A8_16 = ControlMapping(
    framework="iso_27001",
    control_id="A.8.16",
    control_name="Monitoring Activities",
    description="Networks, systems, and applications shall be monitored for anomalous behavior and appropriate actions taken to evaluate potential information security incidents.",
    cypher_query="""
        MATCH (v:VerificationAtom)
        WHERE v.org_id = $org_id AND v.superseded_by IS NULL
          AND datetime(toString(v.created_at)) >= datetime($since_iso)
        RETURN v.verdict AS verdict, count(*) AS count
        UNION ALL
        MATCH (v:VerificationAtom)
        WHERE v.org_id = $org_id AND v.superseded_by IS NULL
          AND datetime(toString(v.created_at)) >= datetime($since_iso)
        RETURN 'total' AS verdict, count(*) AS count
    """,
    required_fields=["verdict", "count"],
    evidence_template=("Monitoring summary: {{ verdict }}={{ count }}."),
    severity="required",
    attestation_type="automated",
)

_ISO_A8_32 = ControlMapping(
    framework="iso_27001",
    control_id="A.8.32",
    control_name="Change Management",
    description="Changes to information processing facilities and information systems shall be subject to change management procedures.",
    cypher_query="""
        MATCH (c:ChangeAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        OPTIONAL MATCH (c)-[:PRODUCED_BY_AGENT]->(ag:AgentAtom)
        OPTIONAL MATCH (c)<-[:PRODUCED_OUTPUT]-(prov:ProvenanceAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id, c.title AS title,
               v.verdict AS verification_verdict, v.score AS verification_score,
               r.reviewer AS reviewer, r.is_human AS is_human,
               ag.agent_kind AS agent_kind,
               prov.atom_id AS provenance_id,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "verification_verdict", "reviewer"],
    evidence_template=(
        "Change {{ change_id }} ({{ title }}): verified={{ verification_verdict }}, "
        "reviewer={{ reviewer }} (human={{ is_human }}), agent={{ agent_kind }}, "
        "provenance={{ provenance_id | default('none') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A5_1 = ControlMapping(
    framework="iso_27001",
    control_id="A.5.1",
    control_name="Policies for Information Security",
    description="Information security policy and topic-specific policies shall be defined, approved by management, published, communicated, and reviewed at planned intervals.",
    cypher_query="""
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id AND p.superseded_by IS NULL
        RETURN p.atom_id AS policy_id, p.name AS policy_name,
               p.version AS version, p.created_at AS created_at,
               p.description AS description
        ORDER BY p.created_at DESC
        LIMIT 200
    """,
    required_fields=["policy_id", "policy_name", "version"],
    evidence_template=("Active policy: {{ policy_name }} v{{ version }} ({{ policy_id }}), created {{ created_at }}."),
    severity="required",
    attestation_type="human_review_needed",
)

_ISO_A5_3 = ControlMapping(
    framework="iso_27001",
    control_id="A.5.3",
    control_name="Segregation of Duties",
    description="Conflicting duties and conflicting areas of responsibility shall be segregated.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(ag:AgentAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE r.is_human = true AND r.reviewer <> ag.agent_id
        RETURN coalesce(c.id, c.atom_id) AS change_id, ag.agent_id AS producer,
               r.reviewer AS reviewer,
               CASE WHEN r IS NOT NULL THEN true ELSE false END AS segregated,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "producer", "segregated"],
    evidence_template=(
        "Change {{ change_id }}: produced by {{ producer }}, "
        "reviewed by {{ reviewer | default('none') }}, segregated={{ segregated }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A8_25 = ControlMapping(
    framework="iso_27001",
    control_id="A.8.25",
    control_name="Secure Development Life Cycle",
    description="Rules for the secure development of software and systems shall be established and applied.",
    cypher_query="""
        MATCH (c:ChangeAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(gt:GovernanceTraceAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id,
               CASE WHEN v IS NOT NULL THEN true ELSE false END AS has_verification,
               CASE WHEN gt IS NOT NULL THEN true ELSE false END AS has_governance_check,
               v.verdict AS verdict, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "has_verification", "has_governance_check"],
    evidence_template=(
        "SDLC check: change {{ change_id }}, "
        "verification={{ has_verification }}, governance={{ has_governance_check }}, "
        "verdict={{ verdict | default('none') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A8_28 = ControlMapping(
    framework="iso_27001",
    control_id="A.8.28",
    control_name="Secure Coding",
    description="Secure coding principles shall be applied to software development.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND v.verdict IN ['approve', 'block', 'warn']
        RETURN coalesce(c.id, c.atom_id) AS change_id, v.atom_id AS verification_id,
               v.verdict AS verdict, v.score AS score,
               v.reasons AS reasons, c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "verification_id", "verdict"],
    evidence_template=(
        "Secure coding verification for {{ change_id }}: {{ verdict }} (score={{ score }}). Findings: {{ reasons }}."
    ),
    severity="required",
    attestation_type="automated",
)

_ISO_A5_26 = ControlMapping(
    framework="iso_27001",
    control_id="A.5.26",
    control_name="Response to Information Security Incidents",
    description="Information security incidents shall be responded to in accordance with the documented procedures.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:CAUSED_INCIDENT]->(i)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:PRODUCED_BY_AGENT]->(ag:AgentAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id, i.atom_id AS incident_id,
               ag.agent_kind AS agent_kind,
               c.created_at AS change_timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "incident_id"],
    evidence_template=(
        "Incident response: change {{ change_id }} caused incident {{ incident_id }}, "
        "produced by agent {{ agent_kind | default('unknown') }}."
    ),
    severity="required",
    attestation_type="human_review_needed",
)

_ISO_A5_36 = ControlMapping(
    framework="iso_27001",
    control_id="A.5.36",
    control_name="Compliance with Policies and Standards",
    description="Compliance with the organization's information security policy, topic-specific policies, rules, and standards shall be regularly reviewed.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_PLAN_CHECK]->(gt:GovernanceTraceAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        RETURN coalesce(c.id, c.atom_id) AS change_id, gt.result AS result, count(*) AS count
    """,
    required_fields=["result", "count"],
    evidence_template=("Policy compliance summary: result={{ result }}, count={{ count }}."),
    severity="required",
    attestation_type="automated",
)

# ---------------------------------------------------------------------------
# EU AI Act — Articles 12-14
# ---------------------------------------------------------------------------

_EU_ART_12 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.12",
    control_name="Record-Keeping",
    description="High-risk AI systems shall technically allow for the automatic recording of events (logs) over the lifetime of the system.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
        RETURN prov.atom_id AS provenance_id, prov.agent_id AS agent_id,
               prov.trigger AS trigger, prov.output_kind AS output_kind,
               prov.prompt_template_hash AS prompt_hash,
               prov.model_id AS model_id,
               prov.input_tokens AS input_tokens,
               prov.output_tokens AS output_tokens,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "agent_id", "model_id", "trigger"],
    evidence_template=(
        "AI record: {{ agent_id }} (model={{ model_id }}) triggered by {{ trigger }}, "
        "output={{ output_kind }}, prompt_hash={{ prompt_hash }}, "
        "tokens={{ input_tokens }}in/{{ output_tokens }}out."
    ),
    severity="required",
    attestation_type="automated",
)

_EU_ART_12_2 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.12.2",
    control_name="Log Retention and Integrity",
    description="Logging capabilities shall enable a level of traceability appropriate to the intended purpose of the AI system.",
    cypher_query="""
        MATCH (a:AuditLogEntry)
        WHERE a.org_id = $org_id AND datetime(toString(a.created_at)) >= datetime($since_iso)
        RETURN a.chain_hash AS chain_hash, a.signature AS signature,
               a.prev_hash AS prev_hash, a.created_at AS timestamp,
               a.surface AS surface
        ORDER BY a.created_at DESC
        LIMIT 200
    """,
    required_fields=["chain_hash", "signature", "prev_hash"],
    evidence_template=("Tamper-evident log: chain_hash={{ chain_hash }}, prev={{ prev_hash }}, surface={{ surface }}."),
    severity="required",
    attestation_type="automated",
)

_EU_ART_12_3 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.12.3",
    control_name="Cost and Performance Logging",
    description="AI system logs shall include performance metrics including latency, token usage, and cost per action.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
        RETURN prov.change_id AS change_id,
               prov.atom_id AS provenance_id, prov.agent_id AS agent_id,
               prov.latency_ms AS latency_ms,
               prov.input_tokens AS input_tokens,
               prov.output_tokens AS output_tokens,
               prov.cost_usd AS cost_usd,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "latency_ms", "cost_usd"],
    evidence_template=(
        "Performance log: {{ provenance_id }} ({{ agent_id }}): "
        "latency={{ latency_ms }}ms, tokens={{ input_tokens }}+{{ output_tokens }}, "
        "cost=${{ cost_usd }}."
    ),
    severity="recommended",
    attestation_type="automated",
)

_EU_ART_13 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.13",
    control_name="Transparency and Provision of Information",
    description="High-risk AI systems shall be designed and developed in such a way to ensure that their operation is sufficiently transparent to enable users to interpret the system's output.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_VERIFICATION]->(v:VerificationAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (v)-[:CONSUMED_CONTEXT]->(ctx)
        RETURN coalesce(c.id, c.atom_id) AS change_id, v.atom_id AS verification_id,
               v.verdict AS verdict, v.explain_narrative AS explanation,
               collect(ctx.atom_id) AS context_atoms_cited,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "verification_id", "verdict", "explanation"],
    evidence_template=(
        "Transparency: change {{ change_id }} verified ({{ verdict }}). "
        "Explanation provided: {{ explanation | truncate(120) }}. "
        "Context cited: {{ context_atoms_cited | join(', ') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_EU_ART_13_2 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.13.2",
    control_name="Model and Prompt Transparency",
    description="The AI system must disclose the model, prompt template version, and retrieval strategy used for each decision.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
        RETURN prov.atom_id AS provenance_id,
               prov.model_id AS model_id,
               prov.prompt_template_version AS prompt_version,
               prov.retrieval_strategy AS retrieval_strategy,
               prov.agent_kind AS agent_kind,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "model_id", "prompt_version"],
    evidence_template=(
        "Model transparency: {{ provenance_id }} used {{ model_id }}, "
        "prompt v{{ prompt_version }}, strategy={{ retrieval_strategy | default('none') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_EU_ART_13_3 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.13.3",
    control_name="Context Provenance",
    description="Users must be able to trace which context was consumed to produce each AI output.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)-[:CONSUMED_CONTEXT]->(ctx)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
        RETURN prov.atom_id AS provenance_id, prov.agent_id AS agent_id,
               collect(ctx.atom_id) AS context_atom_ids,
               count(ctx) AS context_count,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "context_atom_ids", "context_count"],
    evidence_template=(
        "Context provenance: {{ provenance_id }} consumed {{ context_count }} atoms: "
        "{{ context_atom_ids | join(', ') }}."
    ),
    severity="required",
    attestation_type="automated",
)

_EU_ART_14 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.14",
    control_name="Human Oversight",
    description="High-risk AI systems shall be designed and developed so as to be effectively overseen by natural persons during the period in which the AI system is in use.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(ag:AgentAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE r.is_human = true
        OPTIONAL MATCH (c)<-[:PRODUCED_OUTPUT]-(prov:ProvenanceAtom)
        RETURN coalesce(c.id, c.atom_id) AS change_id, ag.agent_kind AS agent_kind,
               r.atom_id AS review_id, r.reviewer AS reviewer,
               r.review_duration_ms AS review_duration_ms,
               prov.oversight_model AS oversight_model,
               prov.human_verdict AS human_verdict,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "agent_kind", "oversight_model"],
    evidence_template=(
        "Human oversight: change {{ change_id }} (agent={{ agent_kind }}), "
        "oversight_model={{ oversight_model }}, reviewer={{ reviewer | default('none') }}, "
        "verdict={{ human_verdict | default('pending') }}, "
        "review_duration={{ review_duration_ms | default('N/A') }}ms."
    ),
    severity="required",
    attestation_type="human_review_needed",
)

_EU_ART_14_2 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.14.2",
    control_name="Rubber-Stamp Detection",
    description="Human oversight shall be meaningful and not merely perfunctory. Reviews under 30 seconds are flagged.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND r.is_human = true
          AND r.review_duration_ms < 30000
        RETURN coalesce(c.id, c.atom_id) AS change_id, r.atom_id AS review_id,
               r.reviewer AS reviewer,
               r.review_duration_ms AS review_duration_ms,
               c.created_at AS timestamp
        ORDER BY r.review_duration_ms ASC
        LIMIT 200
    """,
    required_fields=["change_id", "review_id", "review_duration_ms"],
    evidence_template=(
        "Rubber-stamp risk: change {{ change_id }} reviewed by {{ reviewer }} "
        "in {{ review_duration_ms }}ms (< 30s threshold)."
    ),
    severity="required",
    attestation_type="human_review_needed",
)

_EU_ART_14_3 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.14.3",
    control_name="Override Capability",
    description="Human overseers shall be able to override or reverse AI system output.",
    cypher_query="""
        MATCH (c:ChangeAtom)-[:HAS_REVIEW]->(r:ReviewAtom)
        WHERE c.org_id = $org_id AND c.superseded_by IS NULL
          AND datetime(toString(c.created_at)) >= datetime($since_iso)
          AND r.is_human = true
          AND r.verdict IN ['rejected', 'modified']
        RETURN coalesce(c.id, c.atom_id) AS change_id, r.atom_id AS review_id,
               r.reviewer AS reviewer, r.verdict AS verdict,
               c.created_at AS timestamp
        ORDER BY c.created_at DESC
        LIMIT 200
    """,
    required_fields=["change_id", "review_id", "verdict"],
    evidence_template=("Human override: {{ reviewer }} {{ verdict }} change {{ change_id }}."),
    severity="required",
    attestation_type="automated",
)

_EU_ART_14_4 = ControlMapping(
    framework="eu_ai_act",
    control_id="Art.14.4",
    control_name="Autonomous Action Tracking",
    description="Where AI systems operate autonomously, all such actions must be logged with the oversight model classification.",
    cypher_query="""
        MATCH (prov:ProvenanceAtom)
        WHERE prov.org_id = $org_id AND datetime(toString(prov.created_at)) >= datetime($since_iso)
          AND prov.oversight_model = 'autonomous'
        OPTIONAL MATCH (prov)-[:PRODUCED_OUTPUT]->(out)
        RETURN prov.atom_id AS provenance_id, prov.agent_id AS agent_id,
               prov.output_kind AS output_kind,
               out.atom_id AS output_atom_id,
               prov.created_at AS timestamp
        ORDER BY prov.created_at DESC
        LIMIT 200
    """,
    required_fields=["provenance_id", "agent_id", "output_kind"],
    evidence_template=(
        "Autonomous action: {{ agent_id }} ({{ provenance_id }}) produced "
        "{{ output_kind }} -> {{ output_atom_id | default('N/A') }}."
    ),
    severity="required",
    attestation_type="human_review_needed",
)

# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

CONTROL_REGISTRY: list[ControlMapping] = [
    # SOC 2
    _SOC2_CC6_1,
    _SOC2_CC6_2,
    _SOC2_CC7_2,
    _SOC2_CC7_3,
    _SOC2_CC8_1,
    _SOC2_CC2_1,
    _SOC2_CC3_1,
    _SOC2_CC3_4,
    _SOC2_CC5_2,
    _SOC2_CC9_1,
    _SOC2_PI1_1,
    # ISO 27001
    _ISO_A5_1,
    _ISO_A5_3,
    _ISO_A5_23,
    _ISO_A5_26,
    _ISO_A5_36,
    _ISO_A8_9,
    _ISO_A8_16,
    _ISO_A8_25,
    _ISO_A8_28,
    _ISO_A8_32,
    # EU AI Act
    _EU_ART_12,
    _EU_ART_12_2,
    _EU_ART_12_3,
    _EU_ART_13,
    _EU_ART_13_2,
    _EU_ART_13_3,
    _EU_ART_14,
    _EU_ART_14_2,
    _EU_ART_14_3,
    _EU_ART_14_4,
]


def get_mappings(framework: str) -> list[ControlMapping]:
    """Return all control mappings for a given framework."""
    return [m for m in CONTROL_REGISTRY if m.framework == framework]


def get_mapping(framework: str, control_id: str) -> ControlMapping | None:
    """Return a specific control mapping by framework + control_id, or None."""
    for m in CONTROL_REGISTRY:
        if m.framework == framework and m.control_id == control_id:
            return m
    return None
