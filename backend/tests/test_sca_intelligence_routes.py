"""Tests for api/v1/routes/sca_intelligence.py.

Covers all five endpoints (explain, remediate, semantic_reachability, copilot, feedback)
plus helper functions. Auth and DB are fully mocked.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from typing import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from database.db import get_db
from services.rbac import get_current_user

# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

FAKE_USER = {
    "id": 42,
    "email": "sca@test.com",
    "user_name": "SCA Tester",
    "roles": [],
    "org_id": 9999,
    "org_role": "owner",
}

_member_patcher = None
_perm_patcher = None
mock_db = MagicMock()


def _override_user():
    return FAKE_USER


def _override_db():
    return mock_db


def setup_module(_module):
    global _member_patcher, _perm_patcher
    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[get_db] = _override_db
    _member_patcher = patch(
        "services.organization_service.OrganizationService.get_member",
        return_value=MagicMock(is_active=True, role="owner"),
    )
    _perm_patcher = patch(
        "services.organization_service.OrganizationService.check_permission",
        return_value=True,
    )
    _member_patcher.start()
    _perm_patcher.start()


def teardown_module(_module):
    _perm_patcher.stop()
    _member_patcher.stop()
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_db, None)


client = TestClient(app)

# ---------------------------------------------------------------------------
# Minimal valid VerifyDependenciesResult payload
# ---------------------------------------------------------------------------

_FINDING_SPEC = "^1.0.0"
_FINDING_ECOSYSTEM = "npm"
_FINDING_NAME = "lodash"
_FINDING_SOURCE = "package-lock.json"

_MIN_RESULT = {
    "verdict": "block",
    "summary": "Test summary",
    "blocked_packages": [
        {
            "ecosystem": _FINDING_ECOSYSTEM,
            "name": _FINDING_NAME,
            "requested_specifier": _FINDING_SPEC,
            "severity": "high",
            "reason_codes": ["known_vulnerability"],
            "confidence": "high",
            "reason": "CVE test",
            "source_file": _FINDING_SOURCE,
        }
    ],
    "risky_packages": [],
    "safer_versions": [],
    "safer_alternatives": [],
    "reasons": ["has_blocked_packages"],
    "metadata": {
        "checked_at": "2026-01-01T00:00:00Z",
        "engine_version": "sca-v3.0",
    },
}

# The finding_id used by the sca_intelligence routes is:
# f"{ecosystem}:{name}:{requested_specifier or ''}:{source_file or ''}"
_FINDING_ID = f"{_FINDING_ECOSYSTEM}:{_FINDING_NAME}:{_FINDING_SPEC}:{_FINDING_SOURCE}"
_MISSING_FINDING_ID = "npm:does-not-exist:^0.0.0:none.json"


# ---------------------------------------------------------------------------
# Helper functions (unit tests)
# ---------------------------------------------------------------------------


class TestHelperFunctions:
    def test_raise_if_deterministic_result_oversized_ok(self):
        from api.v1.routes.sca_intelligence import _raise_if_deterministic_result_oversized
        from services.sca.models import VerifyDependenciesResult

        result = VerifyDependenciesResult(**_MIN_RESULT)
        # Should not raise for a small result
        _raise_if_deterministic_result_oversized(result)

    def test_raise_if_deterministic_result_oversized_too_large(self):
        from fastapi import HTTPException

        from api.v1.routes.sca_intelligence import _raise_if_deterministic_result_oversized
        from services.sca.models import VerifyDependenciesResult

        result = VerifyDependenciesResult(**_MIN_RESULT)
        with patch("api.v1.routes.sca_intelligence.json.dumps", return_value="x" * 2_000_000):
            with pytest.raises(HTTPException) as exc_info:
                _raise_if_deterministic_result_oversized(result)
        assert exc_info.value.status_code == 413
        assert "deterministic_result_too_large" in exc_info.value.detail

    def test_raising_if_finding_id_too_long_ok(self):
        from api.v1.routes.sca_intelligence import _raising_if_finding_id_too_long

        _raising_if_finding_id_too_long("short_id")  # should not raise

    def test_raising_if_finding_id_too_long_raises(self):
        from fastapi import HTTPException

        from api.v1.routes.sca_intelligence import _raising_if_finding_id_too_long

        with pytest.raises(HTTPException) as exc_info:
            _raising_if_finding_id_too_long("x" * 513)
        assert exc_info.value.status_code == 422
        assert "finding_id_too_long" in exc_info.value.detail

    def test_finding_found(self):
        from api.v1.routes.sca_intelligence import _finding
        from services.sca.models import PackageFinding, VerifyDependenciesResult

        result = VerifyDependenciesResult(**_MIN_RESULT)
        pkg = _finding(result, _FINDING_ID)
        assert pkg.name == _FINDING_NAME

    def test_finding_not_found_raises_404(self):
        from fastapi import HTTPException

        from api.v1.routes.sca_intelligence import _finding
        from services.sca.models import VerifyDependenciesResult

        result = VerifyDependenciesResult(**_MIN_RESULT)
        with pytest.raises(HTTPException) as exc_info:
            _finding(result, _MISSING_FINDING_ID)
        assert exc_info.value.status_code == 404

    def test_finding_in_risky_packages(self):
        """_finding should also search risky_packages."""
        from api.v1.routes.sca_intelligence import _finding
        from services.sca.models import VerifyDependenciesResult

        risky_result = {
            **_MIN_RESULT,
            "verdict": "warn",
            "blocked_packages": [],
            "risky_packages": _MIN_RESULT["blocked_packages"],
        }
        result = VerifyDependenciesResult(**risky_result)
        pkg = _finding(result, _FINDING_ID)
        assert pkg.name == _FINDING_NAME


# ---------------------------------------------------------------------------
# /explain endpoint
# ---------------------------------------------------------------------------


class TestExplainEndpoint:
    def _body(self):
        return {
            "finding_id": _FINDING_ID,
            "audience": "developer",
            "deterministic_result": _MIN_RESULT,
        }

    def test_explain_layer_disabled_returns_404(self):
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=False):
            r = client.post("/v1/sca/intelligence/explain", json=self._body())
        assert r.status_code == 404
        assert r.json()["detail"] == "layer not enabled"

    def test_explain_augmentation_unavailable_returns_404(self):
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.explain_finding", new=AsyncMock(return_value=None)),
        ):
            r = client.post("/v1/sca/intelligence/explain", json=self._body())
        assert r.status_code == 404
        assert r.json()["detail"] == "augmentation_unavailable"

    def test_explain_success(self):
        mock_augmentation = MagicMock()
        mock_augmentation.model_dump.return_value = {
            "kind": "advisory",
            "confidence": "high",
            "text": "This is a test explanation.",
            "rationale": "r",
            "model_id": "gpt-4",
            "prompt_version": "v1",
            "generated_at": "2026-01-01T00:00:00Z",
            "cache_hit": False,
            "redaction_applied": False,
            "provenance": {
                "deterministic_signals_used": [],
                "packages_referenced": [],
                "advisories_referenced": [],
                "reasoning_inputs": [],
            },
        }
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.explain_finding", new=AsyncMock(return_value=mock_augmentation)),
        ):
            r = client.post("/v1/sca/intelligence/explain", json=self._body())
        assert r.status_code == 200

    def test_explain_finding_not_found_returns_404(self):
        body = {**self._body(), "finding_id": _MISSING_FINDING_ID}
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True):
            r = client.post("/v1/sca/intelligence/explain", json=body)
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# /remediate endpoint
# ---------------------------------------------------------------------------


class TestRemediateEndpoint:
    def _body(self):
        return {
            "finding_id": _FINDING_ID,
            "max_candidates": 3,
            "deterministic_result": _MIN_RESULT,
        }

    def test_remediate_layer_disabled_returns_404(self):
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=False):
            r = client.post("/v1/sca/intelligence/remediate", json=self._body())
        assert r.status_code == 404

    def test_remediate_finding_id_too_long_returns_422(self):
        body = {**self._body(), "finding_id": "x" * 513}
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True):
            r = client.post("/v1/sca/intelligence/remediate", json=body)
        assert r.status_code == 422

    def test_remediate_finding_not_found_returns_404(self):
        body = {**self._body(), "finding_id": _MISSING_FINDING_ID}
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True):
            r = client.post("/v1/sca/intelligence/remediate", json=body)
        assert r.status_code == 404

    def test_remediate_success_returns_list(self):
        mock_candidate = MagicMock()
        mock_candidate.model_dump.return_value = {"version": "2.0.0"}
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch(
                "api.v1.routes.sca_intelligence.remediate_finding",
                new=AsyncMock(return_value=[mock_candidate]),
            ),
        ):
            r = client.post("/v1/sca/intelligence/remediate", json=self._body())
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_remediate_empty_candidates(self):
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.remediate_finding", new=AsyncMock(return_value=[])),
        ):
            r = client.post("/v1/sca/intelligence/remediate", json=self._body())
        assert r.status_code == 200
        assert r.json() == []


# ---------------------------------------------------------------------------
# /semantic_reachability endpoint
# ---------------------------------------------------------------------------


class TestSemanticReachabilityEndpoint:
    def _body(self):
        return {
            "finding_id": _FINDING_ID,
            "deterministic_result": _MIN_RESULT,
        }

    def test_semantic_reachability_layer_disabled_returns_404(self):
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=False):
            r = client.post("/v1/sca/intelligence/semantic_reachability", json=self._body())
        assert r.status_code == 404

    def test_semantic_reachability_finding_id_too_long(self):
        body = {**self._body(), "finding_id": "x" * 513}
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True):
            r = client.post("/v1/sca/intelligence/semantic_reachability", json=body)
        assert r.status_code == 422

    def test_semantic_reachability_returns_none(self):
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.assess_reachability", new=AsyncMock(return_value=None)),
        ):
            r = client.post("/v1/sca/intelligence/semantic_reachability", json=self._body())
        assert r.status_code == 200
        assert r.json() is None

    def test_semantic_reachability_returns_hint(self):
        mock_hint = MagicMock()
        mock_hint.model_dump.return_value = {"label": "likely_used", "confidence": "high", "evidence": []}
        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.assess_reachability", new=AsyncMock(return_value=mock_hint)),
        ):
            r = client.post("/v1/sca/intelligence/semantic_reachability", json=self._body())
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# /copilot endpoint
# ---------------------------------------------------------------------------


class TestCopilotEndpoint:
    def _body(self):
        return {
            "session_id": "sess-001",
            "question": "What is the risk?",
            "scope": {"org_id": FAKE_USER["org_id"]},
            "deterministic_result": _MIN_RESULT,
        }

    def test_copilot_layer_disabled_returns_404(self):
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=False):
            r = client.post("/v1/sca/intelligence/copilot", json=self._body())
        assert r.status_code == 404

    def test_copilot_org_mismatch_returns_403(self):
        body = {**self._body(), "scope": {"org_id": 1111}}
        with patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True):
            r = client.post("/v1/sca/intelligence/copilot", json=body)
        assert r.status_code == 403
        assert "scope org mismatch" in r.json()["detail"]

    def test_copilot_streams_events(self):
        from api.v1.routes.sca_intelligence import FinalTokenEvent

        mock_event = FinalTokenEvent(text="hello")

        async def _fake_stream(**kwargs) -> AsyncIterator:
            yield mock_event

        with (
            patch("api.v1.routes.sca_intelligence.layer_enabled", return_value=True),
            patch("api.v1.routes.sca_intelligence.set_session_result"),
            patch("api.v1.routes.sca_intelligence.stream_answer", side_effect=_fake_stream),
        ):
            r = client.post("/v1/sca/intelligence/copilot", json=self._body())
        assert r.status_code == 200
        assert "text/event-stream" in r.headers["content-type"]


# ---------------------------------------------------------------------------
# /feedback endpoint
# ---------------------------------------------------------------------------


class TestFeedbackEndpoint:
    def _body(self):
        return {
            "rating": "up",
            "finding_id": _FINDING_ID,
            "invocation_id": 1,
            "comment": "Great explanation!",
        }

    def test_feedback_stores_and_returns_id(self):
        mock_row = MagicMock()
        mock_row.id = 77

        def _fake_refresh(obj):
            obj.id = 77

        mock_db.add = MagicMock()
        mock_db.commit = MagicMock()
        mock_db.refresh = MagicMock(side_effect=_fake_refresh)

        r = client.post("/v1/sca/intelligence/feedback", json=self._body())
        assert r.status_code == 200
        body = r.json()
        assert "id" in body

    def test_feedback_down_rating(self):
        def _fake_refresh(obj):
            obj.id = 88

        mock_db.refresh = MagicMock(side_effect=_fake_refresh)
        body = {**self._body(), "rating": "down", "comment": "Not helpful"}
        r = client.post("/v1/sca/intelligence/feedback", json=body)
        assert r.status_code == 200

    def test_feedback_invalid_rating_returns_422(self):
        body = {**self._body(), "rating": "invalid"}
        r = client.post("/v1/sca/intelligence/feedback", json=body)
        assert r.status_code == 422

    def test_feedback_minimal_payload(self):
        """Only rating is required."""

        def _fake_refresh(obj):
            obj.id = 99

        mock_db.refresh = MagicMock(side_effect=_fake_refresh)
        r = client.post("/v1/sca/intelligence/feedback", json={"rating": "up"})
        assert r.status_code == 200

    def test_feedback_user_id_none(self):
        """When user has no id, user_id stored as None."""

        def _override_user_no_id():
            return {**FAKE_USER, "id": None}

        def _fake_refresh(obj):
            obj.id = 55

        mock_db.refresh = MagicMock(side_effect=_fake_refresh)
        app.dependency_overrides[get_current_user] = _override_user_no_id
        try:
            r = client.post("/v1/sca/intelligence/feedback", json=self._body())
        finally:
            app.dependency_overrides[get_current_user] = _override_user
        assert r.status_code == 200
