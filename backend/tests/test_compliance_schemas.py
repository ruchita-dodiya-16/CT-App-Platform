from __future__ import annotations

from api.v1.schemas.compliance import (
    ComplianceAskResponse,
    ComplianceCoverageResponse,
    ComplianceEvidenceResponse,
    ComplianceExportResponse,
)
from api.v1.schemas.provenance import AgentLineageResponse, ProvenanceLineageResponse


def _validate(model, payload):
    if hasattr(model, "model_validate"):
        return model.model_validate(payload)
    return model.parse_obj(payload)


def test_compliance_evidence_preserves_brain_payload_fields():
    parsed = _validate(
        ComplianceEvidenceResponse,
        {
            "framework": "soc2",
            "scope": None,
            "period": "90d",
            "since": "2026-01-01T00:00:00Z",
            "overall_coverage_pct": 88.5,
            "total_controls": 2,
            "fully_compliant_controls": 1,
            "gap_count": 1,
            "bundles": [
                {
                    "control_id": "CC6.1",
                    "control_name": "Logical access",
                    "severity": "critical",
                    "total_records": 10,
                    "compliant_records": 8,
                    "coverage_pct": 80.0,
                    "gap_count": 1,
                    "gaps": [{"change_id": "chg-1", "reason": "missing review"}],
                    "query_elapsed_ms": 14.2,
                }
            ],
            "chain_hash": "chain-123",
        },
    )
    assert parsed.bundles[0].gaps[0]["change_id"] == "chg-1"
    assert parsed.chain_hash == "chain-123"


def test_compliance_coverage_export_and_ask_preserve_audit_fields():
    coverage = _validate(
        ComplianceCoverageResponse,
        {
            "framework": "soc2",
            "since": "90d",
            "controls": [
                {
                    "control_id": "CC7.2",
                    "control_name": "Monitoring",
                    "coverage_pct": 50.0,
                    "gaps": [{"severity": "high"}],
                    "severity": "high",
                    "total_records": 4,
                    "compliant_records": 2,
                    "gap_count": 2,
                }
            ],
            "remediation": {"next_steps": ["review AI changes"]},
            "chain_hash": "coverage-chain",
        },
    )
    export = _validate(
        ComplianceExportResponse,
        {
            "framework": "soc2",
            "scope": "org-wide",
            "period": "90d",
            "format": "json",
            "content": {"controls": []},
            "content_type": "application/json",
            "attestation": {"chain_hash": "attestation-chain"},
        },
    )
    ask = _validate(
        ComplianceAskResponse,
        {
            "question": "Which changes are missing review?",
            "answer": "Two changes are missing human review.",
            "cypher_used": "MATCH ...",
            "result_count": 2,
            "error": None,
            "chain_hash": "ask-chain",
        },
    )
    assert coverage.controls[0].gaps[0]["severity"] == "high"
    assert export.attestation["chain_hash"] == "attestation-chain"
    assert ask.cypher_used == "MATCH ..."
    assert ask.chain_hash == "ask-chain"


def test_provenance_schemas_preserve_structured_lineage_fields():
    lineage = _validate(
        ProvenanceLineageResponse,
        {
            "change_id": "chg-1",
            "org_id": 42,
            "change": {"id": "chg-1"},
            "provenance_atoms": [{"agent_id": "cursor"}],
            "context_consumed": [{"atom_id": "ctx-1"}],
            "policies_applied": [{"atom_id": "pol-1"}],
            "human_reviewers": [{"email": "reviewer@example.com"}],
            "triggered_by": [{"atom_id": "parent-1"}],
            "context_atom_ids": ["ctx-1"],
            "policy_ids_active": ["pol-1"],
            "precedent_change_ids": ["chg-0"],
            "chain_hash": "lineage-chain",
        },
    )
    agent = _validate(
        AgentLineageResponse,
        {
            "agent_id": "cursor",
            "org_id": 42,
            "since": "90d",
            "items": [{"provenance": {"agent_id": "cursor"}}],
            "count": 1,
            "chain_hash": "agent-chain",
        },
    )
    assert lineage.provenance_atoms[0]["agent_id"] == "cursor"
    assert lineage.chain_hash == "lineage-chain"
    assert agent.items[0]["provenance"]["agent_id"] == "cursor"
