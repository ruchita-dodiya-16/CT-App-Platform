"""Production-readiness tests for /v1/metrics/compliance/* envelopes.

Covers the new behaviour added when the dashboard widgets started reporting
"Audit Proof" / "Verification not enabled" copy that confused users:

* When Brain's compliance/coverage returns controls but every control has zero
  records, the summary route reports ``has_evidence=False``,
  ``awaiting_data=True`` and *strips* ``chain_hash`` (no fake audit proof).
* The export route keeps the chain hash but still reports ``awaiting_data``
  so callers can render a disabled "Generate evidence" button.
* When Brain transports succeed but ``agent-actions`` returns no items (or
  Brain returned a 4xx that the bridge collapses to an empty envelope), the
  team / developer routes report ``enabled=true, awaiting_data=true`` with a
  friendly message — *not* the legacy "not enabled for this environment".
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import Response

from api.v1.routes import metrics as metrics_routes


@pytest.mark.asyncio
async def test_compliance_summary_no_evidence_strips_chain_hash(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_coverage(**_kwargs):
        return {
            "framework": "soc2",
            "overall_coverage_pct": 0.0,
            "gap_count": 0,
            "total_controls": 64,
            "fully_compliant_controls": 0,
            "controls": [
                # All controls have zero records → the chain hash is a fake
                # "empty audit chain" Brain hands us by default.
                {"control_id": "CC6.1", "control_name": "Access", "total_records": 0, "gap_count": 0, "gaps": []},
                {"control_id": "CC7.2", "control_name": "Monitoring", "total_records": 0, "gap_count": 0, "gaps": []},
            ],
            "chain_hash": "fake-empty-chain",
            "executive_summary": None,
            "remediation": None,
        }

    monkeypatch.setattr(metrics_routes, "compliance_coverage", fake_coverage)

    response = Response()
    payload = await metrics_routes.get_compliance_summary(
        response=response,
        framework="soc2",
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )

    assert payload["enabled"] is True
    assert payload["has_evidence"] is False
    assert payload["awaiting_data"] is True
    assert payload["chain_hash"] is None
    # We still surface the SOC 2 control count so the UI shows "64 Controls".
    assert payload["total_controls"] == 64


def test_pr_governance_source_status_reads_normalized_deployments():
    payload = {
        "change": {"repo_name": "acme/api", "pr_number": 7},
        "provenance_atoms": [{"agent_id": "cursor"}],
        "policies_applied": [{"atom_id": "pol-1"}],
        "human_reviewers": [{"name": "reviewer"}],
        "deployments": [{"environment": "production", "actor": "deploy-bot"}],
        "chain_hash": "chain",
    }

    sources = metrics_routes._pr_governance_source_status(payload, "chg-1")
    deployment = next(source for source in sources if source["key"] == "deployment_events")
    assert deployment["status"] == "ok"
    assert deployment["detail"] == "1 deployment event(s)"


@pytest.mark.asyncio
async def test_compliance_summary_with_evidence_keeps_chain_hash(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_coverage(**_kwargs):
        return {
            "framework": "soc2",
            "overall_coverage_pct": 92.0,
            "gap_count": 3,
            "total_controls": 64,
            "fully_compliant_controls": 60,
            "controls": [
                {"control_id": "CC6.1", "control_name": "Access", "total_records": 12, "gap_count": 1, "gaps": [{"id": "g"}]},
            ],
            "chain_hash": "real-chain-abc",
            "generated_at": "2026-05-21T18:00:00Z",
        }

    monkeypatch.setattr(metrics_routes, "compliance_coverage", fake_coverage)
    response = Response()
    payload = await metrics_routes.get_compliance_summary(
        response=response,
        framework="soc2",
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["has_evidence"] is True
    assert payload["awaiting_data"] is False
    assert payload["chain_hash"] == "real-chain-abc"
    # New: summary surfaces ``signed_at`` + brand-cased ``framework_label`` so
    # the dashboard never has to do hash truncation or framework casing.
    assert payload["signed_at"] == "2026-05-21T18:00:00Z"
    assert payload["framework_label"] == "SOC 2"


@pytest.mark.asyncio
async def test_compliance_summary_no_evidence_strips_signed_at(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_coverage(**_kwargs):
        return {
            "framework": "iso_27001",
            "overall_coverage_pct": 0.0,
            "total_controls": 5,
            "controls": [
                {"control_id": "A.5.1", "total_records": 0, "gap_count": 0, "gaps": []},
            ],
            "chain_hash": "fake-empty-chain",
            "generated_at": "2026-05-21T18:00:00Z",
        }

    monkeypatch.setattr(metrics_routes, "compliance_coverage", fake_coverage)
    response = Response()
    payload = await metrics_routes.get_compliance_summary(
        response=response,
        framework="iso_27001",
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    # When the framework is "awaiting data" we strip both chain_hash and
    # signed_at — there is no real signature yet, just Brain's empty-chain
    # default.
    assert payload["chain_hash"] is None
    assert payload["signed_at"] is None
    assert payload["framework_label"] == "ISO 27001"


@pytest.mark.asyncio
async def test_compliance_export_reports_awaiting_data_but_keeps_chain(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_export(**_kwargs):
        return {
            "content": {"controls": [{"control_id": "CC6.1", "total_records": 0}]},
            "content_type": "application/json",
            "attestation": {"chain_hash": "export-chain", "signed_at": "2026-05-21T18:30:00Z"},
            "chain_hash": "export-chain",
        }

    monkeypatch.setattr(metrics_routes, "compliance_export", fake_export)
    response = Response()
    payload = await metrics_routes.export_compliance_attestation(
        response=response,
        body={"framework": "soc2", "period": "90d"},
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    # Export is the audit artifact itself → must keep chain hash.
    assert payload["chain_hash"] == "export-chain"
    assert payload["attestation"]["chain_hash"] == "export-chain"
    assert payload["has_evidence"] is False
    assert payload["awaiting_data"] is True
    assert payload["enabled"] is True
    # New: server-side filename + signed_at propagation + brand-cased label.
    assert payload["framework_label"] == "SOC 2"
    assert payload["signed_at"] == "2026-05-21T18:30:00Z"
    assert payload["content_disposition_filename"].startswith(
        "compliance-attestation-soc2-"
    )
    assert payload["content_disposition_filename"].endswith(".json")
    assert payload["format"] == "json"


@pytest.mark.asyncio
async def test_compliance_export_passes_pdf_format_through(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))
    captured: dict = {}

    async def fake_export(**kwargs):
        captured.update(kwargs)
        return {
            "content": "%PDF-binary-stub",
            "content_type": "application/pdf",
            "attestation": {"chain_hash": "pdf-chain"},
        }

    monkeypatch.setattr(metrics_routes, "compliance_export", fake_export)
    response = Response()
    payload = await metrics_routes.export_compliance_attestation(
        response=response,
        body={"framework": "soc2", "period": "90d", "format": "pdf", "narratives": True},
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    # We forwarded ``format=pdf`` to Brain instead of silently coercing to JSON.
    assert captured["format"] == "pdf"
    assert captured["narratives"] is True
    assert payload["format"] == "pdf"
    assert payload["content_disposition_filename"].endswith(".pdf")


@pytest.mark.asyncio
async def test_compliance_export_rejects_unknown_format(monkeypatch):
    """Unknown format strings collapse to json, not blown through to Brain."""
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))
    captured: dict = {}

    async def fake_export(**kwargs):
        captured.update(kwargs)
        return {"content": {"controls": []}, "content_type": "application/json"}

    monkeypatch.setattr(metrics_routes, "compliance_export", fake_export)
    response = Response()
    payload = await metrics_routes.export_compliance_attestation(
        response=response,
        body={"framework": "soc2", "period": "90d", "format": "../etc/passwd"},
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert captured["format"] == "json"
    assert payload["format"] == "json"


@pytest.mark.asyncio
async def test_team_awaiting_data_when_brain_returns_empty(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_actions(**_kwargs):
        # Mirrors the new fetch_agent_actions contract: 4xx from Brain becomes
        # an empty items envelope so the UI reports "awaiting data".
        return {"items": [], "count": 0, "since": None}

    monkeypatch.setattr(metrics_routes, "fetch_agent_actions", fake_actions)

    response = Response()
    payload = await metrics_routes.get_compliance_by_team(
        response=response,
        group_id="team-platform",
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    assert payload["awaiting_data"] is True
    assert payload["items"] == []
    assert payload["ai_change_count"] == 0
    # The configured field stays True so the widget knows the group_id was
    # accepted; awaiting_data drives the empty-state copy.
    assert payload["configured"] is True
    assert "Awaiting AI activity" in payload["message"]


@pytest.mark.asyncio
async def test_team_disabled_when_brain_returns_none(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_actions(**_kwargs):
        return None  # transport-level failure / 5xx

    monkeypatch.setattr(metrics_routes, "fetch_agent_actions", fake_actions)

    response = Response()
    payload = await metrics_routes.get_compliance_by_team(
        response=response,
        group_id="team-platform",
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is False
    assert "not enabled" in payload["message"].lower()


@pytest.mark.asyncio
async def test_developer_oversight_awaiting_data_envelope(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_lineage(**_kwargs):
        return {"items": [], "count": 0, "since": "30d"}

    monkeypatch.setattr(metrics_routes, "fetch_agent_lineage", fake_lineage)

    response = Response()
    payload = await metrics_routes.get_compliance_by_developer(
        response=response,
        user_id="u-1",
        agent_id=None,
        period_days=30,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    assert payload["awaiting_data"] is True
    assert payload["ai_change_count"] == 0
    assert payload["user_id"] == "u-1"


@pytest.mark.asyncio
async def test_compliance_by_pr_404_returns_awaiting_data(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_provenance(**_kwargs):
        return None  # bridge collapses 404 → None

    monkeypatch.setattr(metrics_routes, "fetch_provenance", fake_provenance)
    response = Response()
    payload = await metrics_routes.get_compliance_by_pr(
        response=response,
        change_id="chg-zzz",
        pr_id=None,
        org_id=3,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    assert payload["configured"] is True
    assert payload["awaiting_data"] is True
    assert "No provenance" in payload["message"]
