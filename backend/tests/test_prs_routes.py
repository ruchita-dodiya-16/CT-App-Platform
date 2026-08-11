from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import app
from services.prs.contracts import PRSMcpReadinessRequest, PRSPublicProjectSummaryResponse
from services.prs.service import PRSNotFoundError, PRSServiceError, render_mcp_readiness, run_sync
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "prs@test.com",
    "user_name": "PRS Tester",
    "roles": [],
    "org_id": 4242,
    "org_role": "owner",
}


class _FakeMember:
    role = "owner"
    is_active = True


def _override_user():
    return FAKE_USER

client = TestClient(app)


def test_prs_project_summary_happy_path():
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        app.dependency_overrides[get_current_user] = _override_user
        with patch(
            "api.v1.routes.prs.get_project_summary_for_user",
            return_value=PRSPublicProjectSummaryResponse(
                project_id="proj-1",
                org_id=4242,
                window="14d",
                project_score=80.5,
                open_pr_exposure=12.0,
                worst_if_merged=75.0,
                band_distribution={"ready": 2},
                gate_recommendation_distribution={"READY": 2},
            ),
        ):
            response = client.get("/v1/prs/projects/proj-1/summary")
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200
    assert response.json()["project_id"] == "proj-1"
    assert response.json()["project_score"] == 80.5


def test_prs_ci_gate_forbidden_on_org_mismatch():
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        app.dependency_overrides[get_current_user] = _override_user
        response = client.post("/v1/prs/ci/gate", json={"org_id": 99, "change_id": "change-123"})
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 403
    assert "organization" in response.json()["detail"]


def test_prs_presentation_translates_service_errors():
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        app.dependency_overrides[get_current_user] = _override_user
        with patch(
            "api.v1.routes.prs.get_presentation_for_user",
            side_effect=PRSServiceError("invalid change reference", status_code=400),
        ):
            response = client.post("/v1/prs/presentation", json={"change_ref": "bad-token"})
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid change reference"


def test_prs_mcp_readiness_happy_path():
    with (
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        patch("services.organization_service.OrganizationService.get_member", return_value=_FakeMember()),
    ):
        app.dependency_overrides[get_current_user] = _override_user
        with patch(
            "api.v1.routes.prs.render_mcp_readiness",
            return_value={
                "project_id": "proj-1",
                "pr_number": 18,
                "branch": "main",
                "score": 81,
                "band": "ready",
                "confidence": 0.9,
                "gate_recommendation": "READY",
                "summary": "Release evidence is strong.",
                "gate_rationale": "Checks are passing.",
                "top_drivers": ["Human review coverage is complete."],
                "improvement_actions": [],
                "if_merged": None,
            },
        ):
            response = client.post("/v1/prs/mcp/readiness", json={"org_id": 4242, "change_id": "change-123"})
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200
    assert response.json()["score"] == 81


def test_prs_mcp_readiness_missing_artifact_returns_awaiting_data():
    with (
        patch("services.prs.service._ensure_enabled", return_value=None),
        patch("services.prs.service._mint_service_brain_jwt", return_value="token"),
        patch("services.prs.service._load_surface_bundle", side_effect=PRSNotFoundError("PRS artifact not found")),
    ):
        response = run_sync(
            render_mcp_readiness(
                request=PRSMcpReadinessRequest(
                    org_id=4242,
                    project_id="proj-1",
                    repo_full_name="octo/repo",
                    pr_number=17,
                    base_branch="main",
                    head_sha="abc1234",
                )
            )
        )

    assert response.status == "awaiting_data"
    assert response.awaiting_data is True
    assert response.score == 0
    assert response.pr_number == 17
