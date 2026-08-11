from __future__ import annotations

import hashlib
import hmac
import os
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "api"))

from brain_api.schemas import BrainIngestEnvelope
from brain_api.security import verify_service_request
from brain_api.service import ingest_envelope


def _settings(**overrides):
    values = {
        "BRAIN_INGEST_ALLOWED_PRODUCERS": "backend",
        "BRAIN_INGEST_SHARED_SECRET_CURRENT": "secret",
        "BRAIN_INGEST_SHARED_SECRET_NEXT": "",
        "BRAIN_INGEST_MAX_SKEW_SECONDS": 300,
        "allowed_producers": {"backend"},
        "BRAIN_INGEST_JWT_ISSUER": "backend",
        "BRAIN_INGEST_JWT_AUDIENCE": "brain-api",
        "BRAIN_INGEST_JWT_REQUIRED_ROLE": "brain:ingest:write",
        "BRAIN_INGEST_JWT_ALLOWED_ALGORITHMS": "HS256,RS256,ES256",
        "jwt_allowed_algorithms": {"HS256", "RS256", "ES256"},
        "BRAIN_INGEST_JWT_CLOCK_SKEW_SECONDS": 60,
        "BRAIN_INGEST_JWT_JWKS_JSON": "",
        "BRAIN_INGEST_JWT_JWKS_PATH": "",
        "BRAIN_INGEST_JWT_HS256_SECRET_CURRENT": "dev_brain_ingest_jwt_secret_change_me",
        "BRAIN_INGEST_JWT_HS256_SECRET_NEXT": "",
        "BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _signature(*, producer: str, body: bytes, timestamp: int, secret: str) -> tuple[str, str]:
    content_sha256 = hashlib.sha256(body).hexdigest()
    payload = f"{timestamp}.{producer}.{content_sha256}".encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return content_sha256, signature


def _service_jwt(*, roles: list[str] | None = None, secret: str = "dev_brain_ingest_jwt_secret_change_me") -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "iss": "backend",
            "sub": "service:backend",
            "aud": "brain-api",
            "iat": now,
            "exp": now + 600,
            "jti": "jwt-1",
            "roles": roles if roles is not None else ["brain:ingest:write"],
            "service_name": "backend",
        },
        secret,
        algorithm="HS256",
        headers={"kid": "local-dev"},
    )


def _envelope() -> BrainIngestEnvelope:
    return BrainIngestEnvelope.model_validate(
        {
            "schema_version": "ingest.v1",
            "producer": "backend",
            "event_id": "evt-1",
            "org_id": 12,
            "emitted_at": "2026-05-12T12:00:00+00:00",
            "idempotency_key": "github:42:abcdef1234567890",
            "traceparent": "00-trace",
            "event": {
                "webhook_event_id": 4,
                "source": "github",
                "category": "pull_request",
                "event_type": "pull_request.opened",
                "external_id": "42",
                "occurred_at": "2026-05-12T12:00:00+00:00",
                "payload_hash": "a" * 64,
                "metadata": {"repo_full_name": "acme/repo"},
                "raw_payload": {"action": "opened"},
            },
        }
    )


def test_verify_service_request_accepts_valid_signature():
    body = b'{"hello":"brain"}'
    timestamp = int(time.time())
    content_sha256, signature = _signature(producer="backend", body=body, timestamp=timestamp, secret="secret")
    request = SimpleNamespace(
        headers={
            "authorization": f"Bearer {_service_jwt()}",
            "x-brain-producer": "backend",
            "x-brain-timestamp": str(timestamp),
            "x-brain-content-sha256": content_sha256,
            "x-brain-signature": signature,
        }
    )

    with patch("brain_api.security.get_settings", return_value=_settings()):
        verified = verify_service_request(request, body)

    assert verified.producer == "backend"
    assert verified.service_subject == "service:backend"
    assert "brain:ingest:write" in verified.roles


def test_verify_service_request_rejects_missing_jwt():
    body = b'{"hello":"brain"}'
    timestamp = int(time.time())
    content_sha256, signature = _signature(producer="backend", body=body, timestamp=timestamp, secret="secret")
    request = SimpleNamespace(
        headers={
            "x-brain-producer": "backend",
            "x-brain-timestamp": str(timestamp),
            "x-brain-content-sha256": content_sha256,
            "x-brain-signature": signature,
        }
    )

    with patch("brain_api.security.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc_info:
            verify_service_request(request, body)

    assert exc_info.value.status_code == 401


def test_verify_service_request_rejects_invalid_jwt():
    body = b'{"hello":"brain"}'
    timestamp = int(time.time())
    content_sha256, signature = _signature(producer="backend", body=body, timestamp=timestamp, secret="secret")
    request = SimpleNamespace(
        headers={
            "authorization": "Bearer not.a.jwt",
            "x-brain-producer": "backend",
            "x-brain-timestamp": str(timestamp),
            "x-brain-content-sha256": content_sha256,
            "x-brain-signature": signature,
        }
    )

    with patch("brain_api.security.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc_info:
            verify_service_request(request, body)

    assert exc_info.value.status_code == 401


def test_verify_service_request_rejects_valid_jwt_missing_required_role():
    body = b'{"hello":"brain"}'
    timestamp = int(time.time())
    content_sha256, signature = _signature(producer="backend", body=body, timestamp=timestamp, secret="secret")
    request = SimpleNamespace(
        headers={
            "authorization": f"Bearer {_service_jwt(roles=['brain:ingest:read'])}",
            "x-brain-producer": "backend",
            "x-brain-timestamp": str(timestamp),
            "x-brain-content-sha256": content_sha256,
            "x-brain-signature": signature,
        }
    )

    with patch("brain_api.security.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException) as exc_info:
            verify_service_request(request, body)

    assert exc_info.value.status_code == 403


def test_verify_service_request_rejects_hash_mismatch():
    body = b'{"hello":"brain"}'
    timestamp = int(time.time())
    _, signature = _signature(producer="backend", body=body, timestamp=timestamp, secret="secret")
    request = SimpleNamespace(
        headers={
            "authorization": f"Bearer {_service_jwt()}",
            "x-brain-producer": "backend",
            "x-brain-timestamp": str(timestamp),
            "x-brain-content-sha256": "b" * 64,
            "x-brain-signature": signature,
        }
    )

    with patch("brain_api.security.get_settings", return_value=_settings()):
        with pytest.raises(HTTPException, match="Body hash mismatch"):
            verify_service_request(request, body)


def test_ingest_envelope_persists_routed_artifact():
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = None
    session.query.return_value = query
    session.flush.side_effect = lambda: None

    ack = ingest_envelope(
        session,
        envelope=_envelope(),
        verified_producer=SimpleNamespace(producer="backend"),
    )

    added = session.add.call_args[0][0]
    assert ack.status == "accepted"
    assert added.extractor_key == "github_extractor"
    assert added.artifact_type == "scm.pull_request"
    assert added.normalized_artifact["external_id"] == "42"
    assert added.normalized_artifact["subject"]["repo_full_name"] == "acme/repo"
    assert added.normalized_artifact["context_hints"]["bundle_type"] == "pr_review"
    assert added.normalized_artifact["graph_targets"][1]["kind"] == "repository"


def test_ingest_envelope_returns_duplicate_ack():
    existing = SimpleNamespace(
        event_id="evt-1",
        idempotency_key="github:42:abcdef1234567890",
        extractor_key="github_extractor",
        artifact_type="scm.pull_request",
        received_at=datetime(2026, 5, 12, 12, 0, tzinfo=timezone.utc),
    )
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = existing
    session.query.return_value = query

    ack = ingest_envelope(
        session,
        envelope=_envelope(),
        verified_producer=SimpleNamespace(producer="backend"),
    )

    assert ack.status == "duplicate"
    session.add.assert_not_called()


def test_ingest_envelope_falls_back_to_generic_extractor():
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = None
    session.query.return_value = query
    session.flush.side_effect = lambda: None
    envelope = BrainIngestEnvelope.model_validate(
        {
            "schema_version": "ingest.v1",
            "producer": "backend",
            "event_id": "evt-2",
            "org_id": 12,
            "emitted_at": "2026-05-12T12:00:00+00:00",
            "idempotency_key": "jira:99:abcdef1234567890",
            "traceparent": "00-trace",
            "event": {
                "webhook_event_id": 5,
                "source": "jira",
                "category": "issue",
                "event_type": "issue.updated",
                "external_id": "99",
                "occurred_at": "2026-05-12T12:00:00+00:00",
                "payload_hash": "b" * 64,
                "metadata": {"project_key": "SEC"},
                "raw_payload": {"issue": {"key": "SEC-99"}},
            },
        }
    )

    ack = ingest_envelope(
        session,
        envelope=envelope,
        verified_producer=SimpleNamespace(producer="backend"),
    )

    added = session.add.call_args[0][0]
    assert ack.status == "accepted"
    assert added.extractor_key == "generic_connector"
    assert added.normalized_artifact["summary"] == "jira:issue:issue.updated"
