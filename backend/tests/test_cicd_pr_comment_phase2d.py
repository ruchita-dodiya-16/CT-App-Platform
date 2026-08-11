"""Unit tests for Phase 2D cicd-pr-comment (plan §4.3)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.governance.pr_comment_renderer import render_pr_comment


# ---------------------------------------------------------------------------
# pr_comment_renderer.render_pr_comment — per-section coverage
# ---------------------------------------------------------------------------


def _bundle(**blocks):
    template = {
        "work": {},
        "security": {},
        "history": {},
        "ownership": {},
        "operating": {},
        "business": {},
        "compliance": {},
    }
    template.update(blocks)
    return template


def test_header_renders_score_band_and_components():
    out = render_pr_comment(
        _bundle(),
        readiness_score=85,
        readiness_band="green",
        readiness_components=[
            {"name": "plan_checks", "score": 90, "weight": 0.40},
            {"name": "risk", "score": 85, "weight": 0.25},
        ],
    )
    assert "Brain Trust Score" in out
    assert "**85**" in out
    assert "READY" in out
    # Component names are rendered with underscores converted to spaces.
    assert "plan checks" in out or "plan_checks" in out


def test_clean_pr_has_no_blockers_note():
    out = render_pr_comment(_bundle(), readiness_score=92, readiness_band="green")
    assert "No blockers detected" in out


def test_linked_work_section_renders_tickets():
    bundle = _bundle(
        work={
            "tickets": [
                {
                    "atom_id": "tic_1",
                    "summary": "JIRA-100: Implement auth",
                    "payload": {"url": "https://jira/100"},
                }
            ]
        }
    )
    out = render_pr_comment(bundle, readiness_score=85, readiness_band="green")
    assert "Linked work" in out
    assert "JIRA-100" in out
    assert "https://jira/100" in out


def test_threats_section_cites_adrs():
    bundle = _bundle(
        security={
            "threats": [
                {
                    "atom_id": "thr_1",
                    "summary": "SQL injection in /users",
                    "payload": {"severity": "high"},
                }
            ]
        },
        history={
            "adrs": [
                {
                    "atom_id": "adr_42",
                    "summary": "ADR-42: Use parameterized queries",
                    "payload": {"url": "https://adrs/42"},
                }
            ]
        },
    )
    out = render_pr_comment(bundle, readiness_score=70, readiness_band="yellow")
    assert "Threats" in out
    assert "[HIGH]" in out
    assert "ADR-42" in out
    assert "https://adrs/42" in out


def test_supply_chain_section_counts_cves_secrets_licenses():
    bundle = _bundle(
        security={
            "external_intel": [{"atom_id": "cve_1", "summary": "CVE-2024-12345"}],
            "secret_leaks": [{"atom_id": "sec_1", "summary": "AWS key in .env"}],
            "licenses": [{"atom_id": "lic_1", "summary": "GPL-3.0"}],
        }
    )
    out = render_pr_comment(bundle, readiness_score=60, readiness_band="yellow")
    assert "Supply chain" in out
    assert "CVE-2024-12345" in out
    assert "Secrets" in out
    assert "Licenses" in out


def test_tests_section_counts_flaky_and_failed_ci_runs():
    bundle = _bundle(
        operating={
            "ci_runs": [
                {"atom_id": "ci_1", "payload": {"conclusion": "failure"}},
                {"atom_id": "ci_2", "payload": {"status": "success", "flaky": True}},
                {"atom_id": "ci_3", "payload": {"status": "success"}},
            ]
        }
    )
    out = render_pr_comment(bundle, readiness_score=70, readiness_band="yellow")
    assert "Tests" in out
    assert "3 CI run" in out
    assert "1 failed" in out


def test_policy_checks_section_summarises_verifications():
    bundle = _bundle(
        compliance={
            "verifications": [
                {"atom_id": "v1", "payload": {"verdict": "approve"}},
                {"atom_id": "v2", "payload": {"verdict": "block"}},
            ],
            "reviews": [{"atom_id": "r1"}],
        }
    )
    out = render_pr_comment(bundle, readiness_score=60, readiness_band="yellow")
    assert "Policy checks" in out
    assert "approve" in out and "block" in out
    assert "1 review record" in out


def test_performance_section_renders_delta():
    bundle = _bundle(
        operating={
            "performance": [
                {
                    "atom_id": "perf_1",
                    "payload": {
                        "name": "checkout p95",
                        "baseline_ms": 100,
                        "proposed_ms": 120,
                        "delta_pct": 20,
                    },
                }
            ]
        }
    )
    out = render_pr_comment(bundle, readiness_score=60, readiness_band="yellow")
    assert "Performance" in out
    assert "Δ 20%" in out
    assert "checkout p95" in out


def test_cost_section_aggregates_amount_usd():
    bundle = _bundle(
        operating={
            "cost": [
                {"atom_id": "c1", "payload": {"amount_usd": 12.50}},
                {"atom_id": "c2", "payload": {"amount_usd": 7.50}},
            ]
        }
    )
    out = render_pr_comment(bundle, readiness_score=80, readiness_band="green")
    assert "$20.00/mo" in out


def test_design_context_section_renders_rfcs():
    bundle = _bundle(
        history={
            "rfcs": [
                {
                    "atom_id": "rfc_1",
                    "summary": "RFC-7: Auth redesign",
                    "payload": {"url": "https://rfcs/7"},
                }
            ]
        }
    )
    out = render_pr_comment(bundle, readiness_score=80, readiness_band="green")
    assert "Design context" in out
    assert "RFC-7" in out
    assert "https://rfcs/7" in out


def test_renderer_handles_none_bundle_gracefully():
    out = render_pr_comment(None, readiness_score=None, readiness_band=None)
    assert "Brain Trust Score" in out


# ---------------------------------------------------------------------------
# pr_review_bundle bridge — diff_summary + repo are forwarded
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pr_review_bundle_forwards_diff_summary_and_repo(monkeypatch):
    from services.brain_bridge import integrations as bridge

    captured: dict = {}

    class FakeClient:
        def post(self, path, body, *, jwt=None, timeout_s=None):
            captured["path"] = path
            captured["body"] = body

            async def _resolve():
                return {"ok": True}

            return _resolve()

    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: FakeClient())
    # ``flags`` is a frozen dataclass; swap the whole instance.
    enabled = SimpleNamespace(pr_analysis=True)
    monkeypatch.setattr(bridge, "flags", enabled)

    result = await bridge.pr_review_bundle(
        org_id=7,
        pr_id="42",
        change_id="chg_1",
        files=["app/api.py"],
        repo="acme/web",
        diff_summary="diff body",
    )
    assert result == {"ok": True}
    assert captured["body"]["repo"] == "acme/web"
    assert captured["body"]["diff_summary"] == "diff body"
    assert captured["body"]["pr_id"] == "42"


# ---------------------------------------------------------------------------
# GitHub check-run posting (mocked plugin) — Phase 2D #4
# ---------------------------------------------------------------------------


def test_post_pr_analysis_check_run_skips_without_head_sha():
    from tasks.pr_analysis_tasks import _post_pr_analysis_check_run_safe

    with patch("services.governance.advisory_verify._post_github_status_safe") as fake:
        fake.side_effect = AssertionError("should not call without head_sha")
        _post_pr_analysis_check_run_safe(
            org_id=7,
            repo_full_name="acme/web",
            head_sha=None,
            brain_bundle=None,
            pr_result={"findings": []},
        )
        assert not fake.called


def test_readiness_band_from_bundle_uses_findings_when_bundle_empty():
    from tasks.pr_analysis_tasks import _readiness_band_from_bundle

    state, _score, desc = _readiness_band_from_bundle(
        None, {"findings": [{"severity": "critical"}]}
    )
    assert state == "failure"
    assert "blocking" in desc.lower()


def test_readiness_band_from_bundle_uses_bundle_readiness_first():
    from tasks.pr_analysis_tasks import _readiness_band_from_bundle

    state, score, _ = _readiness_band_from_bundle(
        {"extras": {"readiness": {"band": "green", "score": 92}}},
        {"findings": [{"severity": "critical"}]},
    )
    assert state == "success"
    assert score == 92


def test_build_pr_comment_body_renders_from_brain_bundle():
    from tasks.pr_analysis_tasks import _build_pr_comment_body

    brain_bundle = {
        "extras": {
            "readiness": {
                "band": "green",
                "score": 90,
                "components": {"plan_checks": 0.9, "risk": 0.8},
            },
            "bundle": {
                "work": {
                    "tickets": [
                        {"atom_id": "t1", "summary": "Linked ticket"}
                    ]
                },
                "security": {},
                "history": {},
                "ownership": {},
                "operating": {},
                "business": {},
                "compliance": {},
            },
        }
    }
    body = _build_pr_comment_body(brain_bundle, {"findings": []})
    assert body is not None
    assert "Brain Trust Score" in body
    assert "Linked ticket" in body
