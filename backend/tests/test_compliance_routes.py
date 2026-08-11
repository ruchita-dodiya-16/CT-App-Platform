from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.v1.routes import compliance as compliance_routes
from api.v1.schemas.compliance import (
    ComplianceAskRequest,
    ComplianceEvidenceRequest,
    ComplianceExportRequest,
)


@pytest.mark.asyncio
async def test_compliance_routes_forward_brain_fields(monkeypatch):
    monkeypatch.setattr(compliance_routes, "_brain_flags", SimpleNamespace(compliance=True, nl_query=True))

    async def evidence(**_kwargs):
        return {
            "bundles": [{"control_id": "CC6.1", "control_name": "Access", "gaps": [{"id": "gap"}]}],
            "chain_hash": "evidence-chain",
            "total_controls": 1,
        }

    async def export(**_kwargs):
        return {
            "content": {"controls": []},
            "content_type": "application/json",
            "attestation": {"chain_hash": "attestation-chain"},
            "chain_of_custody": [{"change_id": "chg-1", "author": "alice"}],
        }

    async def ask(**_kwargs):
        return {
            "answer": "One gap exists.",
            "cypher_used": "MATCH ...",
            "result_count": 1,
            "chain_hash": "ask-chain",
        }

    monkeypatch.setattr(compliance_routes, "compliance_evidence", evidence)
    monkeypatch.setattr(compliance_routes, "compliance_export", export)
    monkeypatch.setattr(compliance_routes, "compliance_ask", ask)

    user = {"raw_token": "token"}
    evidence_response = await compliance_routes.collect_evidence(
        ComplianceEvidenceRequest(framework="soc2", period="90d"),
        org_id=42,
        user=user,
        _ctx=None,
    )
    export_response = await compliance_routes.export_evidence(
        ComplianceExportRequest(framework="soc2", scope="org-wide", period="90d"),
        org_id=42,
        user=user,
        _ctx=None,
    )
    ask_response = await compliance_routes.ask_compliance(
        ComplianceAskRequest(question="Which changes are missing review?"),
        org_id=42,
        user=user,
        _ctx=None,
    )

    assert evidence_response.bundles[0].gaps[0]["id"] == "gap"
    assert evidence_response.chain_hash == "evidence-chain"
    assert export_response.attestation["chain_hash"] == "attestation-chain"
    assert export_response.chain_of_custody[0]["author"] == "alice"
    assert ask_response.cypher_used == "MATCH ..."
    assert ask_response.chain_hash == "ask-chain"


@pytest.mark.asyncio
async def test_verify_chain_route_forwards_brain_payload(monkeypatch):
    """The /v1/compliance/verify-chain proxy should forward verifier output."""
    monkeypatch.setattr(compliance_routes, "_brain_flags", SimpleNamespace(compliance=True, nl_query=False))

    async def fake_verify(*, org_id, jwt=None):
        assert org_id == 42
        return {
            "valid": True,
            "verified_rows": 217,
            "break_count": 0,
            "breaks": [],
            "chain_hash": "after-verify-hash",
            "verified_chain_hash": "head-hash-at-verify",
        }

    monkeypatch.setattr(compliance_routes, "verify_audit_chain", fake_verify)

    user = {"raw_token": "token"}
    response = await compliance_routes.verify_chain(org_id=42, user=user, _ctx=None)
    assert response.valid is True
    assert response.verified_rows == 217
    assert response.break_count == 0
    assert response.chain_hash == "after-verify-hash"
    assert response.verified_chain_hash == "head-hash-at-verify"


@pytest.mark.asyncio
async def test_verify_chain_route_503_when_compliance_disabled(monkeypatch):
    monkeypatch.setattr(compliance_routes, "_brain_flags", SimpleNamespace(compliance=False, nl_query=False))
    user = {"raw_token": "token"}
    with pytest.raises(Exception) as exc_info:
        await compliance_routes.verify_chain(org_id=42, user=user, _ctx=None)
    # FastAPI raises HTTPException with status 503 in this branch.
    assert getattr(exc_info.value, "status_code", None) == 503
