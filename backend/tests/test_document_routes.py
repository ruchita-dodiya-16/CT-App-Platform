"""Mocked tests for organization document routes — CRUD, upload, delete."""

import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "doc@test.com",
    "user_name": "Doc Tester",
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


client = TestClient(app)


def _patch_rbac():
    """Return context managers that mock the RBAC service to pass permission checks."""
    return (
        patch("services.organization_service.OrganizationService.get_member", return_value=_mock_member),
        patch("services.organization_service.OrganizationService.check_permission", return_value=True),
    )


class TestListDocuments:
    @patch("api.v1.routes.documents.get_db_session")
    def test_list_empty(self, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.list_for_org.return_value = []
                repo_instance.count_for_org.return_value = 0

                r = client.get("/v1/organizations/100/documents")
                assert r.status_code == 200
                data = r.json()
                assert data["documents"] == []
                assert data["total"] == 0

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.documents.get_db_session")
    def test_list_with_category_filter(self, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_doc = MagicMock()
            mock_doc.uploaded_by = None
            mock_doc.to_dict.return_value = {"id": 1, "category": "Policy"}

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.list_for_org.return_value = [mock_doc]
                repo_instance.count_for_org.return_value = 1

                r = client.get("/v1/organizations/100/documents?category=Policy")
                assert r.status_code == 200
                assert len(r.json()["documents"]) == 1

        app.dependency_overrides.pop(get_current_user, None)


class TestUploadDocument:
    @patch("api.v1.routes.documents.get_db_session")
    @patch("api.v1.routes.documents._ensure_workspace")
    def test_upload_success(self, mock_upload_dir, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            import tempfile
            from pathlib import Path

            tmp_dir = tempfile.mkdtemp()
            mock_upload_dir.return_value = Path(tmp_dir)

            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_doc = MagicMock()
            mock_doc.to_dict.return_value = {
                "id": 1,
                "filename": "test.pdf",
                "category": "Policy",
                "size": 11,
                "content_type": "application/pdf",
            }

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.find_by_hash.return_value = None
                repo_instance.create.return_value = mock_doc

                file_content = b"hello world"
                r = client.post(
                    "/v1/organizations/100/documents",
                    files={"file": ("test.pdf", io.BytesIO(file_content), "application/pdf")},
                    data={"category": "Policy"},
                )
                assert r.status_code == 201
                assert r.json()["category"] == "Policy"

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.documents.get_db_session")
    @patch("api.v1.routes.documents._ensure_workspace")
    def test_upload_invalid_category(self, mock_upload_dir, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            import tempfile
            from pathlib import Path

            mock_upload_dir.return_value = Path(tempfile.mkdtemp())

            r = client.post(
                "/v1/organizations/100/documents",
                files={"file": ("test.pdf", io.BytesIO(b"data"), "application/pdf")},
                data={"category": "INVALID"},
            )
            assert r.status_code == 400
            assert "Invalid category" in r.json()["detail"]

        app.dependency_overrides.pop(get_current_user, None)


class TestDeleteDocument:
    @patch("api.v1.routes.documents.get_db_session")
    def test_delete_not_found(self, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.get_for_org.return_value = None

                r = client.delete("/v1/organizations/100/documents/999")
                assert r.status_code == 404

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.documents.get_db_session")
    @patch("os.path.exists", return_value=False)
    def test_delete_success(self, mock_exists, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_doc = MagicMock()
            mock_doc.storage_path = "/tmp/fake.pdf"  # nosec B108

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.get_for_org.return_value = mock_doc

                r = client.delete("/v1/organizations/100/documents/1")
                assert r.status_code == 204
                repo_instance.delete.assert_called_once_with(mock_doc)

        app.dependency_overrides.pop(get_current_user, None)


class TestUpdateDocument:
    @patch("api.v1.routes.documents.get_db_session")
    def test_update_category(self, mock_db_ctx):
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_session = MagicMock()
            mock_db_ctx.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)

            mock_doc = MagicMock()
            mock_doc.to_dict.return_value = {"id": 1, "category": "SOP"}

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                repo_instance = MockRepo.return_value
                repo_instance.get_for_org.return_value = mock_doc

                r = client.patch("/v1/organizations/100/documents/1?category=SOP")
                assert r.status_code == 200
                assert r.json()["category"] == "SOP"

        app.dependency_overrides.pop(get_current_user, None)


class TestProcessDocuments:
    def _db_ctx(self):
        mock_session = MagicMock()
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    @patch("api.v1.routes.documents.get_db_session")
    def test_process_documents_noop(self, mock_db_ctx):
        """Returns 202 with status=noop when no unprocessed docs."""
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_db_ctx.return_value = self._db_ctx()
            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                MockRepo.return_value.list_unprocessed_for_org.return_value = []

                r = client.post("/v1/organizations/100/process-documents")
                assert r.status_code == 202
                data = r.json()
                assert data["status"] == "noop"
                assert data["task_id"] is None

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.documents.get_db_session")
    def test_process_documents_dispatches_celery_task(self, mock_db_ctx, tmp_path):
        """Returns 202 queued with task_id when unprocessed docs exist."""
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_db_ctx.return_value = self._db_ctx()

            # Create real files on disk so _build_processing_sources passes
            f1 = tmp_path / "doc1.pdf"
            f2 = tmp_path / "doc2.txt"
            f1.write_bytes(b"data1")
            f2.write_bytes(b"data2")

            doc1 = MagicMock()
            doc1.storage_path = str(f1)
            doc1.original_filename = "doc1.pdf"
            doc2 = MagicMock()
            doc2.storage_path = str(f2)
            doc2.original_filename = "doc2.txt"

            fake_task = MagicMock()
            fake_task.id = "abc123"

            with (
                patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo,
                patch("tasks.document_tasks.run_policy_engine_for_org") as mock_task,
            ):
                MockRepo.return_value.list_unprocessed_for_org.return_value = [doc1, doc2]
                mock_task.delay.return_value = fake_task

                r = client.post("/v1/organizations/100/process-documents")
                assert r.status_code == 202
                data = r.json()
                assert data["status"] == "queued"
                assert data["task_id"] == "abc123"
                assert data["document_count"] == 2
                mock_task.delay.assert_called_once()

        app.dependency_overrides.pop(get_current_user, None)

    @patch("api.v1.routes.documents.get_db_session")
    def test_process_documents_missing_file_on_disk(self, mock_db_ctx):
        """Returns 409 when a document's file is missing from disk."""
        app.dependency_overrides[get_current_user] = _override_user
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_db_ctx.return_value = self._db_ctx()

            doc = MagicMock()
            doc.storage_path = "/nonexistent/path/missing.pdf"
            doc.original_filename = "missing.pdf"

            with patch("api.v1.routes.documents.OrgDocumentRepository") as MockRepo:
                MockRepo.return_value.list_unprocessed_for_org.return_value = [doc]

                r = client.post("/v1/organizations/100/process-documents")
                assert r.status_code == 409
                assert "missing" in r.json()["detail"].lower()

        app.dependency_overrides.pop(get_current_user, None)


class TestGetProcessingStatus:
    def _setup(self):
        app.dependency_overrides[get_current_user] = _override_user

    def _teardown(self):
        app.dependency_overrides.pop(get_current_user, None)

    def test_status_pending(self):
        """Returns state=PENDING with a queued message."""
        self._setup()
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_result = MagicMock()
            mock_result.state = "PENDING"
            mock_result.result = None

            with patch("api.v1.routes.documents._celery_app") as mock_celery_app:
                mock_celery_app.AsyncResult.return_value = mock_result
                r = client.get("/v1/organizations/100/process-documents/status/task-xyz")
                assert r.status_code == 200
                data = r.json()
                assert data["state"] == "PENDING"
                assert data["task_id"] == "task-xyz"
                assert "message" in data

        self._teardown()

    def test_status_success(self):
        """Returns full result payload when state=SUCCESS."""
        self._setup()
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_result = MagicMock()
            mock_result.state = "SUCCESS"
            mock_result.result = {
                "data": {
                    "status": "processed",
                    "processed_count": 3,
                    "rule_count": 5,
                    "rules_path": "/org/rules.yaml",
                    "processed_at": "2025-01-01T00:00:00",
                }
            }

            with patch("api.v1.routes.documents._celery_app") as mock_celery_app:
                mock_celery_app.AsyncResult.return_value = mock_result
                r = client.get("/v1/organizations/100/process-documents/status/task-abc")
                assert r.status_code == 200
                data = r.json()
                assert data["state"] == "SUCCESS"
                assert data["processed_count"] == 3
                assert data["rule_count"] == 5

        self._teardown()

    def test_status_failure(self):
        """Returns state=FAILURE with error message."""
        self._setup()
        p1, p2 = _patch_rbac()
        with p1, p2:
            mock_result = MagicMock()
            mock_result.state = "FAILURE"
            mock_result.result = Exception("boom")

            with patch("api.v1.routes.documents._celery_app") as mock_celery_app:
                mock_celery_app.AsyncResult.return_value = mock_result
                r = client.get("/v1/organizations/100/process-documents/status/task-fail")
                assert r.status_code == 200
                data = r.json()
                assert data["state"] == "FAILURE"
                assert data["error"] == "boom"

        self._teardown()
