"""Mocked tests for project external link routes."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "link@test.com",
    "user_name": "Link Tester",
    "roles": [],
    "org_id": 100,
    "org_role": "owner",
    "is_active": True,
}

_mock_member = MagicMock(
    id=10,
    user_id=1,
    role="owner",
    is_active=True,
    organization_id=100,
)


def _override_user():
    return FAKE_USER


def _patch_rbac():
    return (
        patch("services.organization_service.OrganizationService.get_member", return_value=_mock_member),
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
    )


client = TestClient(app)


class TestListExternalLinks:
    @patch("api.v1.routes.project_links.get_db_session")
    @patch("api.v1.routes.project_links._get_project_or_404")
    def test_list_empty(self, mock_get_project, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            with patch("api.v1.routes.project_links.ProjectExternalLinkRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.list_for_project.return_value = []

                r = client.get("/v1/projects/5/external-links")
                assert r.status_code == 200
                assert r.json()["links"] == []
                assert r.json()["count"] == 0

        app.dependency_overrides.pop(get_current_user, None)


class TestCreateExternalLink:
    @patch("api.v1.routes.project_links.get_db_session")
    @patch("api.v1.routes.project_links._get_project_or_404")
    def test_create_success(self, mock_get_project, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_link = MagicMock()
            mock_link.to_dict.return_value = {
                "id": 1,
                "name": "Figma Design",
                "url": "https://figma.com/abc",
                "doc_type": "Design/Figma",
                "project_id": 5,
            }

            with patch("api.v1.routes.project_links.ProjectExternalLinkRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.create.return_value = mock_link

                r = client.post(
                    "/v1/projects/5/external-links",
                    json={"name": "Figma Design", "url": "https://figma.com/abc", "doc_type": "Design/Figma"},
                )
                assert r.status_code == 201
                assert r.json()["name"] == "Figma Design"

        app.dependency_overrides.pop(get_current_user, None)


class TestDeleteExternalLink:
    @patch("api.v1.routes.project_links.get_db_session")
    @patch("api.v1.routes.project_links._get_project_or_404")
    def test_delete_not_found(self, mock_get_project, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            with patch("api.v1.routes.project_links.ProjectExternalLinkRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.get_for_project.return_value = None

                r = client.delete("/v1/projects/5/external-links/99")
                assert r.status_code == 404

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.project_links.get_db_session")
    @patch("api.v1.routes.project_links._get_project_or_404")
    def test_delete_success(self, mock_get_project, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_link = MagicMock()

            with patch("api.v1.routes.project_links.ProjectExternalLinkRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.get_for_project.return_value = mock_link

                r = client.delete("/v1/projects/5/external-links/1")
                assert r.status_code == 204
                repo_instance.delete.assert_called_once_with(mock_link)

        app.dependency_overrides.pop(get_current_user, None)
