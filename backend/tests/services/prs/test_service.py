from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.prs.contracts import PRSCIGateRequest, PRSPresentationRequest
from services.prs.service import (
    PRSDisabledError,
    PRSServiceError,
    build_change_ref,
    decode_change_ref,
    evaluate_ci_gate,
    get_presentation_for_user,
    list_project_changes_for_user,
    render_pr_comment,
)


def _settings(**overrides):
    base = {
        "PRS_PLATFORM_ENABLED": True,
        "PRS_PLATFORM_UI_ENABLED": True,
        "PRS_PLATFORM_PR_COMMENT_ENABLED": True,
        "PRS_PLATFORM_CI_ENABLED": True,
        "PRS_PLATFORM_MCP_ENABLED": True,
        "PRS_PLATFORM_CI_SCORE_THRESHOLD": 70,
        "PRS_PLATFORM_CI_FAIL_ON_NOT_READY": True,
        "PRS_PLATFORM_TIMEOUT_SECONDS": 5.0,
        "PRS_PLATFORM_SERVICE_SUBJECT": "service:prs",
        "JWT_SECRET": "test-secret",
        "JWT_ALGORITHM": "HS256",
        "BRAIN_API_URL": "http://brain",
        "BRAIN_API_VERIFY_TLS": False,
        "BRAIN_API_USER_JWT_SECRET": "brain-secret",
        "BRAIN_API_USER_JWT_ISSUER": "issuer",
        "BRAIN_API_USER_JWT_AUDIENCE": "aud",
        "BRAIN_API_USER_JWT_TTL_SECONDS": 300,
        "BRAIN_API_USER_JWT_ALGORITHM": "HS256",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.mark.asyncio
async def test_list_project_changes_masks_internal_fields(monkeypatch):
    async def fake_brain_request(*, path, **kwargs):
        assert path == "/v2/projects/proj-1/readiness/changes"
        return {
            "project_id": "proj-1",
            "count": 1,
            "items": [
                {
                    "change_id": "change-123",
                    "snapshot_atom_id": "atom-1",
                    "pr_number": 18,
                    "branch": "feature/prs",
                    "change_score": 82,
                    "band": "warn",
                    "impact_weight": 0.8,
                    "projected_project_score": 77.5,
                    "gate_recommendation": "NEEDS_REVIEW",
                    "top_driver_codes": ["ci_missing_for_change"],
                    "improvement_codes": ["human_review_coverage_low"],
                    "change_status": "open",
                    "last_event_at": "2026-05-20T00:00:00Z",
                }
            ],
        }

    monkeypatch.setattr("services.prs.service._brain_request", fake_brain_request)
    monkeypatch.setattr("services.prs.service._mint_user_brain_jwt", lambda user, settings: "jwt")

    result = await list_project_changes_for_user(
        user={"org_id": 42},
        project_id="proj-1",
        status_filter="open",
        limit=10,
        cursor=None,
        settings=_settings(),
    )

    assert result.count == 1
    item = result.items[0]
    assert item.pr_number == 18
    assert item.top_drivers == ["CI evidence is missing for this change."]
    assert item.improvement_actions == ["Add a focused human review before merge."]
    decoded = decode_change_ref(item.change_ref, settings=_settings())
    assert decoded["change_id"] == "change-123"
    assert decoded["snapshot_atom_id"] == "atom-1"


@pytest.mark.asyncio
async def test_get_presentation_rejects_cross_org_change_ref():
    request = PRSPresentationRequest(
        change_ref=build_change_ref(
            org_id=7,
            project_id="proj-1",
            change_id="change-123",
            snapshot_atom_id=None,
            settings=_settings(),
        )
    )

    with pytest.raises(PRSServiceError) as exc:
        await get_presentation_for_user(
            user={"org_id": 8},
            request=request,
            settings=_settings(),
        )

    assert exc.value.status_code == 403
    assert "organization" in exc.value.detail


@pytest.mark.asyncio
async def test_evaluate_ci_gate_blocks_not_ready(monkeypatch):
    async def fake_load_surface_bundle(**kwargs):
        return (
            {
                "project_id": "proj-1",
                "pr_number": 44,
                "score": 68,
                "band": "blocked",
                "confidence": 0.91,
                "gate_recommendation": "NOT_READY",
            },
            {
                "headline": "PRS blocked (68/100)",
                "summary_paragraph": "The change is missing enough evidence to merge safely.",
                "gate_rationale_human": "A deterministic rule blocked this change.",
                "top_drivers_human": ["CI evidence is missing for this change."],
                "improvement_actions_human": ["Add or restore CI evidence for this change."],
            },
            None,
        )

    monkeypatch.setattr("services.prs.service._load_surface_bundle", fake_load_surface_bundle)
    monkeypatch.setattr("services.prs.service._mint_service_brain_jwt", lambda **kwargs: "jwt")

    result = await evaluate_ci_gate(
        request=PRSCIGateRequest(org_id=42, change_id="change-123"),
        settings=_settings(PRS_PLATFORM_CI_SCORE_THRESHOLD=65),
    )

    assert result.allowed is False
    assert result.score == 68
    assert result.gate_recommendation == "NOT_READY"
    assert "Deterministic verdict is Not Ready." in result.reason


@pytest.mark.asyncio
async def test_render_pr_comment_returns_friendly_markdown(monkeypatch):
    async def fake_load_surface_bundle(**kwargs):
        return (
            {
                "project_id": "proj-1",
                "score": 84,
                "band": "ready",
                "confidence": 0.96,
                "gate_recommendation": "READY",
            },
            {
                "headline": "PRS ready (84/100)",
                "summary_paragraph": "Release evidence is strong for this change.",
                "gate_rationale_human": "Required checks and review coverage are in place.",
                "top_drivers_human": ["Human review coverage is complete."],
                "improvement_actions_human": ["Add or restore CI evidence for this change."],
            },
            {
                "project_score_now": 79.0,
                "project_score_if_merged": 81.0,
                "delta": 2.0,
            },
        )

    monkeypatch.setattr("services.prs.service._load_surface_bundle", fake_load_surface_bundle)
    monkeypatch.setattr("services.prs.service._mint_service_brain_jwt", lambda **kwargs: "jwt")

    rendered = await render_pr_comment(
        org_id=42,
        project_id="proj-1",
        change_id="change-123",
        repo_full_name=None,
        pr_number=None,
        base_branch=None,
        head_sha=None,
        settings=_settings(),
    )

    assert "## Production Readiness Score" in rendered.body
    assert "Top evidence" in rendered.body
    assert "If merged now:" in rendered.body
    assert rendered.summary_line == "84/100 · Ready"


@pytest.mark.asyncio
async def test_render_pr_comment_respects_surface_flag():
    with pytest.raises(PRSDisabledError):
        await render_pr_comment(
            org_id=42,
            project_id="proj-1",
            change_id="change-123",
            repo_full_name=None,
            pr_number=None,
            base_branch=None,
            head_sha=None,
            settings=_settings(PRS_PLATFORM_PR_COMMENT_ENABLED=False),
        )
