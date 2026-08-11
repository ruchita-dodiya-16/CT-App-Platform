"""Tests for the new ``/v1/metrics/compliance/gaps`` drilldown route.

Covers the projection added when the user reported that "36% / 19 gaps"
on the dashboard offered no way to investigate the gaps. The route is
backed by Brain's ``compliance/coverage`` (executive + remediation forced
on) and projects the response into a stable shape the new gaps page
consumes — controls with ``gap_count == 0`` are filtered out and each gap
is enriched with title/reason/remediation/PR link.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import Response

from api.v1.routes import metrics as metrics_routes


_FAKE_COVERAGE = {
    "framework": "soc2",
    "overall_coverage_pct": 36.0,
    "gap_count": 4,
    "total_controls": 7,
    "fully_compliant_controls": 3,
    "controls": [
        {
            "control_id": "CC6.1",
            "control_name": "Logical Access",
            "severity": "required",
            "coverage_pct": 100.0,
            "total_records": 10,
            "compliant_records": 10,
            "gap_count": 0,
            "gaps": [],
        },
        {
            "control_id": "CC8.1",
            "control_name": "Change Management",
            "severity": "required",
            "coverage_pct": 50.0,
            "total_records": 4,
            "compliant_records": 2,
            "gap_count": 2,
            "gaps": [
                {
                    "gap_id": "gap-1",
                    "title": "Missing human review",
                    "reason": "AI-assisted change merged without reviewer.",
                    "change_id": "chg_01KS2",
                    "pr_number": "188",
                    "repo_name": "cognitivtrust/platform",
                    "remediation": "Add a human reviewer to PR 188 before next deploy.",
                    "first_seen_at": "2026-05-20T10:00:00Z",
                    "severity": "high",
                },
                # Loose Brain shape: just a raw string change_id without title.
                "chg_RAW1",
            ],
        },
        {
            "control_id": "CC7.2",
            "control_name": "Monitoring",
            "severity": "recommended",
            "coverage_pct": 75.0,
            "total_records": 4,
            "compliant_records": 3,
            "gap_count": 1,
            "gaps": [
                {"change_id": "chg_RAW2", "reason": "No alert configured."},
            ],
        },
    ],
    "remediation": {"next_steps": ["Add reviewer to PR 188", "Wire CloudWatch alert"]},
    "executive_summary": "Coverage is below target; add reviews to AI PRs.",
    "chain_hash": "real-chain-xyz",
    "generated_at": "2026-05-21T18:00:00Z",
}


@pytest.mark.asyncio
async def test_compliance_gaps_returns_per_control_projection(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    captured: dict = {}

    async def fake_gaps(**kwargs):
        captured.update(kwargs)
        return _FAKE_COVERAGE

    monkeypatch.setattr(metrics_routes, "compliance_gaps_detail", fake_gaps)

    response = Response()
    payload = await metrics_routes.get_compliance_gaps(
        response=response,
        framework="soc2",
        period_days=90,
        control_id=None,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    assert payload["framework"] == "soc2"
    assert payload["framework_label"] == "SOC 2"
    assert payload["period_days"] == 90
    assert payload["has_evidence"] is True
    assert payload["awaiting_data"] is False
    assert payload["signed_at"] == "2026-05-21T18:00:00Z"
    assert payload["chain_hash"] == "real-chain-xyz"
    # Bridge was called with the requested period.
    assert captured["since"] == "90d"

    # ── Summary block ────────────────────────────────────────────────
    summary = payload["summary"]
    assert summary["overall_coverage_pct"] == pytest.approx(36.0)
    assert summary["controls_with_gaps"] == 2  # CC6.1 filtered out
    assert summary["gap_count"] == 3  # CC8.1: 2 + CC7.2: 1

    # ── Controls projection ──────────────────────────────────────────
    controls = payload["controls"]
    assert [c["control_id"] for c in controls] == ["CC8.1", "CC7.2"], (
        "Controls should sort by gap_count desc, and CC6.1 (zero gaps) must drop"
    )

    cc81 = controls[0]
    assert cc81["control_name"] == "Change Management"
    assert cc81["severity"] == "required"
    assert cc81["coverage_pct"] == pytest.approx(50.0)
    assert cc81["gap_count"] == 2
    # First gap retains its structured fields (incl. coerced PR number).
    g0 = cc81["gaps"][0]
    assert g0["gap_id"] == "gap-1"
    assert g0["title"] == "Missing human review"
    assert g0["reason"] == "AI-assisted change merged without reviewer."
    assert g0["change_id"] == "chg_01KS2"
    assert g0["pr_number"] == 188
    assert g0["repo_name"] == "cognitivtrust/platform"
    assert g0["remediation"] == "Add a human reviewer to PR 188 before next deploy."
    assert g0["severity"] == "high"
    # Second gap was a raw string change_id — we still render *something*.
    g1 = cc81["gaps"][1]
    assert g1["change_id"] == "chg_RAW1"
    assert g1["title"].startswith("Change Management")


@pytest.mark.asyncio
async def test_compliance_gaps_filters_to_single_control(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_gaps(**_kwargs):
        return _FAKE_COVERAGE

    monkeypatch.setattr(metrics_routes, "compliance_gaps_detail", fake_gaps)
    response = Response()
    payload = await metrics_routes.get_compliance_gaps(
        response=response,
        framework="soc2",
        period_days=90,
        control_id="CC7.2",
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    # Only CC7.2 should survive the filter, but has_evidence is computed
    # against the unfiltered set (otherwise filtering would lie about
    # whether the org has any evidence at all).
    assert [c["control_id"] for c in payload["controls"]] == ["CC7.2"]
    assert payload["has_evidence"] is True


@pytest.mark.asyncio
async def test_compliance_gaps_awaiting_data_strips_chain(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_gaps(**_kwargs):
        return {
            "framework": "soc2",
            "overall_coverage_pct": 0.0,
            "controls": [
                {"control_id": "CC6.1", "total_records": 0, "gap_count": 0, "gaps": []},
            ],
            "chain_hash": "fake-empty-chain",
            "generated_at": "2026-05-21T18:00:00Z",
        }

    monkeypatch.setattr(metrics_routes, "compliance_gaps_detail", fake_gaps)
    response = Response()
    payload = await metrics_routes.get_compliance_gaps(
        response=response,
        framework="soc2",
        period_days=90,
        control_id=None,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["has_evidence"] is False
    assert payload["awaiting_data"] is True
    assert payload["chain_hash"] is None
    assert payload["signed_at"] is None
    assert payload["controls"] == []  # zero-gap control filtered out
    assert payload["summary"]["gap_count"] == 0


@pytest.mark.asyncio
async def test_compliance_gaps_disabled_when_brain_returns_none(monkeypatch):
    monkeypatch.setattr(metrics_routes, "_brain_flags", SimpleNamespace(compliance=True))

    async def fake_gaps(**_kwargs):
        return None  # bridge collapsed a 5xx into "Brain offline"

    monkeypatch.setattr(metrics_routes, "compliance_gaps_detail", fake_gaps)
    response = Response()
    payload = await metrics_routes.get_compliance_gaps(
        response=response,
        framework="soc2",
        period_days=90,
        control_id=None,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is False
    assert "not enabled" in payload["message"].lower()
