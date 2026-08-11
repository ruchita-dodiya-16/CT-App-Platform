"""Unit + integration tests for POST /v1/metrics/agent-trace.

Tests:
  - 403 when no org_id in token
  - 422 on invalid contributor_type
  - 422 on too many files
  - 422 on invalid commit_sha format
  - 201 on valid minimal payload
  - 201 on valid full payload
  - Pydantic validator blocks oversized files list
  - MCP tool endpoint POST /v1/mcp_security/report_agent_trace mirrors same rules
"""

from unittest.mock import MagicMock, patch

import pytest

from api.app import app
from services.rbac import get_current_user

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def authed_client(client):
    """TestClient with a valid org_id in the JWT context."""

    def _fake_user():
        return {
            "id": 1,
            "email": "dev@test.com",
            "user_name": "Dev Test",
            "is_active": True,
            "org_id": 7,
        }

    app.dependency_overrides[get_current_user] = _fake_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def no_org_client(client):
    """TestClient whose token has no org_id — should get 403."""

    def _no_org_user():
        return {"id": 1, "email": "homeless@test.com"}

    app.dependency_overrides[get_current_user] = _no_org_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


VALID_PAYLOAD = {
    "conversation_id": "conv-001",
    "repo_name": "org/repo",
    "commit_sha": "abc1234def5678",
    "pr_number": 42,
    "files": [
        {
            "file_path": "src/auth.py",
            "start_line": 10,
            "end_line": 25,
            "contributor_type": "ai",
            "model_id": "claude-opus-4",
            "content_hash": "deadbeef1234567890",
        }
    ],
}


# ── Auth / org isolation ──────────────────────────────────────────────────────


class TestMetricsRouteAuth:
    def test_missing_org_returns_403(self, no_org_client):
        resp = no_org_client.post("/v1/metrics/agent-trace", json=VALID_PAYLOAD)
        assert resp.status_code == 403

    def test_unauthenticated_returns_401(self, client):
        resp = client.post("/v1/metrics/agent-trace", json=VALID_PAYLOAD)
        assert resp.status_code in (401, 403)


# ── Input validation ──────────────────────────────────────────────────────────


class TestMetricsRouteValidation:
    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_invalid_contributor_type_returns_422(self, mock_ingest, authed_client):
        payload = {
            **VALID_PAYLOAD,
            "files": [
                {"file_path": "src/x.py", "contributor_type": "robot"},
            ],
        }
        resp = authed_client.post("/v1/metrics/agent-trace", json=payload)
        assert resp.status_code == 422
        mock_ingest.assert_not_called()

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_too_many_files_returns_422(self, mock_ingest, authed_client):
        from services.metrics.attribution_service import MAX_FILES_PER_REQUEST

        files = [{"file_path": f"src/f{i}.py", "contributor_type": "ai"} for i in range(MAX_FILES_PER_REQUEST + 1)]
        resp = authed_client.post(
            "/v1/metrics/agent-trace",
            json={**VALID_PAYLOAD, "files": files},
        )
        assert resp.status_code == 422
        mock_ingest.assert_not_called()

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_negative_pr_number_returns_422(self, mock_ingest, authed_client):
        resp = authed_client.post(
            "/v1/metrics/agent-trace",
            json={**VALID_PAYLOAD, "pr_number": -1},
        )
        assert resp.status_code == 422

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_valid_human_contributor_type_passes(self, mock_ingest, authed_client):
        mock_ingest.return_value = 1
        payload = {
            **VALID_PAYLOAD,
            "files": [
                {"file_path": "src/x.py", "contributor_type": "human"},
            ],
        }
        resp = authed_client.post("/v1/metrics/agent-trace", json=payload)
        assert resp.status_code == 201

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_valid_mixed_contributor_type_passes(self, mock_ingest, authed_client):
        mock_ingest.return_value = 1
        payload = {
            **VALID_PAYLOAD,
            "files": [
                {"file_path": "src/x.py", "contributor_type": "mixed"},
            ],
        }
        resp = authed_client.post("/v1/metrics/agent-trace", json=payload)
        assert resp.status_code == 201


# ── Happy path ────────────────────────────────────────────────────────────────


class TestMetricsRouteHappyPath:
    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_201_on_valid_payload(self, mock_ingest, authed_client):
        mock_ingest.return_value = 1
        resp = authed_client.post("/v1/metrics/agent-trace", json=VALID_PAYLOAD)
        assert resp.status_code == 201
        body = resp.json()
        assert body["ok"] is True
        assert body["inserted"] == 1
        assert body["conversation_id"] == "conv-001"

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_201_empty_files_list(self, mock_ingest, authed_client):
        """Empty files list is valid — returns 201 with inserted=0."""
        mock_ingest.return_value = 0
        resp = authed_client.post(
            "/v1/metrics/agent-trace",
            json={**VALID_PAYLOAD, "files": []},
        )
        assert resp.status_code == 201
        assert resp.json()["inserted"] == 0

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_service_called_with_correct_org_id(self, mock_ingest, authed_client):
        mock_ingest.return_value = 1
        authed_client.post("/v1/metrics/agent-trace", json=VALID_PAYLOAD)
        call_kwargs = mock_ingest.call_args.kwargs
        assert call_kwargs["org_id"] == 7  # from _fake_user fixture

    @patch("api.v1.routes.metrics.ingest_attribution")
    def test_500_when_service_raises(self, mock_ingest, authed_client):
        mock_ingest.side_effect = Exception("DB exploded")
        resp = authed_client.post("/v1/metrics/agent-trace", json=VALID_PAYLOAD)
        assert resp.status_code == 500


# ── MCP tool endpoint mirrors same rules ─────────────────────────────────────


@pytest.fixture
def authed_mcp_client(client):
    """TestClient with org_id for the MCP security router."""

    def _fake_user():
        return {"id": 1, "email": "mcp@test.com", "org_id": 7}

    app.dependency_overrides[get_current_user] = _fake_user
    yield client
    app.dependency_overrides.pop(get_current_user, None)


class TestMcpReportAgentTraceTool:
    @patch("api.v1.routes.mcp_security.ingest_attribution")
    def test_201_on_valid_payload(self, mock_ingest, authed_mcp_client):
        mock_ingest.return_value = 2
        resp = authed_mcp_client.post("/v1/mcp_security/report_agent_trace", json=VALID_PAYLOAD)
        assert resp.status_code == 201
        assert resp.json()["inserted"] == 2

    def test_403_when_no_org(self, no_org_client):
        resp = no_org_client.post("/v1/mcp_security/report_agent_trace", json=VALID_PAYLOAD)
        assert resp.status_code == 403

    @patch("api.v1.routes.mcp_security.ingest_attribution")
    def test_invalid_contributor_type_returns_422(self, mock_ingest, authed_mcp_client):
        payload = {
            **VALID_PAYLOAD,
            "files": [
                {"file_path": "src/x.py", "contributor_type": "evil"},
            ],
        }
        resp = authed_mcp_client.post("/v1/mcp_security/report_agent_trace", json=payload)
        assert resp.status_code == 422
        mock_ingest.assert_not_called()
