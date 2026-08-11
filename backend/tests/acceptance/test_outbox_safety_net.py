"""Check 2h — outbox safety net under Brain unreachability.

Plan §8 acceptance criterion: ``with Brain reachability simulated as
down, fork-emits land in brain_outbox_events and replay when Brain
comes back``.

The bridge has two ingest paths:

1. **Kafka-style fork emits** via ``services.brain_bridge.fork_emit.*``
   — best-effort, no outbox. These are gated by ``flags.enabled``
   and ``flags.governance`` etc. and intentionally drop on the floor
   if the bus is unreachable. They are NOT what this check covers.

2. **Webhook → Brain ingest** via
   ``services.brain_bridge.service.dispatch_outbox_entry`` — durable.
   When Brain is unreachable the row is marked ``retrying`` with a
   future ``next_attempt_at``; when Brain recovers the dispatcher
   marks the row ``delivered``.

We exercise path #2 with a synthetic row + mocked httpx client, so
the test runs in-process without Postgres or a live Brain.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest


def _settings():
    """Minimal settings stub that mirrors backend/core/config.Settings."""
    return SimpleNamespace(
        BRAIN_INGEST_ENABLED=True,
        BRAIN_INGEST_PRODUCER_ID="backend",
        BRAIN_INGEST_URL="http://brain-api:8100",
        BRAIN_INGEST_PATH="/v1/ingest/events",
        BRAIN_INGEST_TIMEOUT_SECONDS=5,
        BRAIN_INGEST_BATCH_SIZE=10,
        BRAIN_INGEST_MAX_ATTEMPTS=4,
        BRAIN_INGEST_RETRY_BASE_SECONDS=30,
        BRAIN_INGEST_DISPATCH_STALE_SECONDS=300,
        BRAIN_INGEST_SHARED_SECRET_CURRENT="acceptance-secret",
        BRAIN_INGEST_TLS_ENABLED=False,
        BRAIN_INGEST_VERIFY_TLS=True,
        BRAIN_INGEST_CA_BUNDLE_PATH="",
        BRAIN_INGEST_CLIENT_CERT_PATH="",
        BRAIN_INGEST_CLIENT_KEY_PATH="",
        BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD=True,
        BRAIN_INGEST_JWT_ALGORITHM="HS256",
        BRAIN_INGEST_JWT_KEY_ID="local-dev",
        BRAIN_INGEST_JWT_HS256_SECRET="dev-secret",
        BRAIN_INGEST_JWT_ISSUER="backend",
        BRAIN_INGEST_JWT_SUBJECT="service:backend",
        BRAIN_INGEST_JWT_AUDIENCE="brain-api",
        BRAIN_INGEST_JWT_ROLES="brain:ingest:write",
        BRAIN_INGEST_JWT_TTL_SECONDS=600,
        BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD=False,
    )


def _outbox_row(status="pending", attempt_count=0):
    return SimpleNamespace(
        id=1,
        status=status,
        attempt_count=attempt_count,
        next_attempt_at=None,
        last_attempt_at=None,
        payload={"event_id": "evt-1", "schema_version": "ingest.v1"},
        traceparent="00-acceptance-trace",
        event_id="evt-1",
    )


def _session_for(row):
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.with_for_update.return_value = query
    query.first.return_value = row
    session.query.return_value = query
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


def test_outbox_marks_retrying_when_brain_unreachable() -> None:
    """When Brain returns 503 the row goes to ``retrying`` (not lost)."""
    pytest.importorskip("services")
    from services.brain_bridge.service import dispatch_outbox_entry

    row = _outbox_row()
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(
        status_code=503,
        text="downstream unavailable",
    )

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=_session_for(row)),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "retrying"},
        ) as mock_failed,
        patch(
            "services.brain_bridge.service.get_service_jwt",
            return_value="service-token",
        ),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "retrying"
    # Permanent=False is the lynchpin: the row stays in the table for replay.
    assert mock_failed.call_args.kwargs["permanent"] is False


def test_outbox_marks_retrying_on_connection_error() -> None:
    """Network connection error (Brain process down) also goes to retrying."""
    pytest.importorskip("services")
    from services.brain_bridge.service import dispatch_outbox_entry

    row = _outbox_row()
    mock_client = MagicMock()
    mock_client.post.side_effect = httpx.ConnectError("brain not reachable")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=_session_for(row)),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "retrying"},
        ) as mock_failed,
        patch(
            "services.brain_bridge.service.get_service_jwt",
            return_value="service-token",
        ),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "retrying"
    assert mock_failed.call_args.kwargs["permanent"] is False


def test_outbox_replays_to_delivered_when_brain_recovers() -> None:
    """After Brain comes back, the same row dispatches to ``delivered``."""
    pytest.importorskip("services")
    from services.brain_bridge.service import dispatch_outbox_entry

    # Row was previously retrying with one prior attempt.
    row = _outbox_row(status="retrying", attempt_count=1)
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(status_code=200, text="ok")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=_session_for(row)),
        patch(
            "services.brain_bridge.service._mark_delivered"
        ) as mock_delivered,
        patch(
            "services.brain_bridge.service.get_service_jwt",
            return_value="service-token",
        ),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["ok"] is True
    assert result["status"] == "delivered"
    mock_delivered.assert_called_once_with(1, 200)


def test_outbox_skips_dispatch_when_ingest_disabled() -> None:
    """Master ingest disabled = dispatcher is a no-op (no work loss).

    When ``BRAIN_INGEST_ENABLED`` is flipped off the dispatcher returns
    ``ok=True, status='disabled'`` without touching the DB or the
    network — and the outbox row remains for replay once the flag
    flips back on (defense in depth for the operator runbook).
    """
    pytest.importorskip("services")
    from services.brain_bridge.service import dispatch_outbox_entry

    settings_off = _settings()
    settings_off.BRAIN_INGEST_ENABLED = False

    with patch("services.brain_bridge.service.get_settings", return_value=settings_off):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "disabled"}
