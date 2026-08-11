import importlib
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.brain_bridge.errors import (
    BrainBridgeAuthError,
    BrainBridgePermanentError,
    BrainBridgeRetryableError,
)
from services.brain_bridge.security import build_signed_headers
from services.brain_bridge.service import (
    _build_idempotency_key,
    _classify_response,
    _contract_from_webhook_event,
    _get_traceparent,
    _httpx_tls_options,
    _mark_delivered,
    _mark_failed,
    _next_attempt_at,
    _parse_timestamp,
    backfill_outbox_from_webhook_events,
    brain_ingest_enabled,
    create_outbox_entry,
    dispatch_outbox_entry,
    get_due_outbox_ids,
    list_outbox_events,
    requeue_outbox_events,
    serialize_outbox_event,
)


def _settings(**overrides):
    values = {
        "BRAIN_INGEST_ENABLED": True,
        "BRAIN_INGEST_PRODUCER_ID": "backend",
        "BRAIN_INGEST_URL": "http://brain-api:8100",
        "BRAIN_INGEST_PATH": "/v1/ingest/events",
        "BRAIN_INGEST_TIMEOUT_SECONDS": 5,
        "BRAIN_INGEST_BATCH_SIZE": 10,
        "BRAIN_INGEST_MAX_ATTEMPTS": 4,
        "BRAIN_INGEST_RETRY_BASE_SECONDS": 30,
        "BRAIN_INGEST_DISPATCH_STALE_SECONDS": 300,
        "BRAIN_INGEST_SHARED_SECRET_CURRENT": "secret",
        "BRAIN_INGEST_TLS_ENABLED": False,
        "BRAIN_INGEST_VERIFY_TLS": True,
        "BRAIN_INGEST_CA_BUNDLE_PATH": "",
        "BRAIN_INGEST_CLIENT_CERT_PATH": "",
        "BRAIN_INGEST_CLIENT_KEY_PATH": "",
        "BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD": True,
        "BRAIN_INGEST_JWT_ALGORITHM": "HS256",
        "BRAIN_INGEST_JWT_KEY_ID": "local-dev",
        "BRAIN_INGEST_JWT_HS256_SECRET": "dev_brain_ingest_jwt_secret_change_me",
        "BRAIN_INGEST_JWT_ISSUER": "backend",
        "BRAIN_INGEST_JWT_SUBJECT": "service:backend",
        "BRAIN_INGEST_JWT_AUDIENCE": "brain-api",
        "BRAIN_INGEST_JWT_ROLES": "brain:ingest:write",
        "BRAIN_INGEST_JWT_TTL_SECONDS": 600,
        "BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _webhook_event():
    return SimpleNamespace(
        id=11,
        org_id=7,
        source="github",
        category="pull_request",
        event_type="pull_request.opened",
        external_id="42",
        payload_hash="a" * 64,
        raw_payload={"action": "opened"},
        metadata_payload={"repo": "acme/repo"},
        created_at=datetime(2026, 5, 12, 12, 0, tzinfo=timezone.utc),
    )


def _session_with_row(row):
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


def _load_brain_bridge_tasks_mod():
    fake_celery = MagicMock()
    fake_celery.task = lambda *args, **kw: lambda fn: fn
    with patch.dict("sys.modules", {"celery_app": MagicMock(celery=fake_celery)}):
        import tasks.brain_bridge_tasks as mod

        importlib.reload(mod)
        return mod


def test_create_outbox_entry_stores_versioned_payload():
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = None
    session.query.return_value = query
    webhook_event = _webhook_event()

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("services.brain_bridge.service.uuid.uuid4", return_value=SimpleNamespace(hex="evt-123")),
        patch("services.brain_bridge.service._get_traceparent", return_value="00-trace"),
    ):
        outbox = create_outbox_entry(
            session,
            webhook_event=webhook_event,
            contract_dict={
                "category": "pull_request",
                "event_type": "pull_request.opened",
                "source": "github",
                "external_id": "42",
                "timestamp": "2026-05-12T12:00:00+00:00",
                "metadata": {"repo_full_name": "acme/repo"},
            },
        )

    added = session.add.call_args[0][0]
    assert outbox is added
    assert added.schema_version == "ingest.v1"
    assert added.idempotency_key == f"github:42:{'a' * 16}"
    assert added.payload["event"]["source"] == "github"
    assert added.traceparent == "00-trace"


def test_dispatch_outbox_entry_marks_delivery_success():
    row = SimpleNamespace(
        id=1,
        status="pending",
        attempt_count=0,
        next_attempt_at=None,
        last_attempt_at=None,
        payload={"event_id": "evt-1", "schema_version": "ingest.v1"},
        traceparent="00-trace",
        event_id="evt-1",
    )
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(status_code=200, text="ok")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch("services.brain_bridge.service._mark_delivered") as mock_delivered,
        patch("services.brain_bridge.service.get_service_jwt", return_value="service-token"),
        patch("httpx.Client") as mock_httpx_client,
    ):
        mock_httpx_client.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["ok"] is True
    mock_delivered.assert_called_once_with(1, 200)
    mock_httpx_client.assert_called_once_with(timeout=5, follow_redirects=False, verify=True)
    headers = mock_client.post.call_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer service-token"
    assert headers["X-Brain-Producer"] == "backend"
    assert "X-Brain-Timestamp" in headers
    assert "X-Brain-Content-SHA256" in headers
    assert "X-Brain-Signature" in headers


def test_dispatch_outbox_entry_marks_retryable_failure():
    row = SimpleNamespace(
        id=1,
        status="pending",
        attempt_count=0,
        next_attempt_at=None,
        last_attempt_at=None,
        payload={"event_id": "evt-1", "schema_version": "ingest.v1"},
        traceparent=None,
        event_id="evt-1",
    )
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(status_code=503, text="downstream unavailable")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed", return_value={"ok": False, "status": "retrying"}
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", return_value="service-token"),
        patch("httpx.Client") as mock_httpx_client,
    ):
        mock_httpx_client.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "retrying"
    assert mock_failed.call_args.kwargs["permanent"] is False


def test_signed_headers_move_producer_out_of_authorization():
    headers = build_signed_headers(producer="backend", body=b"{}", shared_secret="secret")

    assert "Authorization" not in headers
    assert headers["X-Brain-Producer"] == "backend"
    assert "X-Brain-Timestamp" in headers
    assert "X-Brain-Content-SHA256" in headers
    assert "X-Brain-Signature" in headers


def test_httpx_tls_options_pass_ca_bundle_for_server_verification():
    settings = _settings(BRAIN_INGEST_URL="https://brain-api:8100", BRAIN_INGEST_CA_BUNDLE_PATH="ca.pem")

    with patch.dict(os.environ, {}, clear=True):
        assert _httpx_tls_options(settings) == {"verify": "ca.pem"}


def test_httpx_tls_options_pass_client_cert_tuple_for_mtls():
    settings = _settings(
        BRAIN_INGEST_URL="https://brain-api:8100",
        BRAIN_INGEST_TLS_ENABLED=True,
        BRAIN_INGEST_CLIENT_CERT_PATH="client.crt",
        BRAIN_INGEST_CLIENT_KEY_PATH="client.key",
    )

    with patch.dict(os.environ, {}, clear=True):
        assert _httpx_tls_options(settings) == {"verify": True, "cert": ("client.crt", "client.key")}


def test_httpx_tls_options_missing_mtls_cert_fails_fast():
    settings = _settings(BRAIN_INGEST_URL="https://brain-api:8100", BRAIN_INGEST_TLS_ENABLED=True)

    with patch.dict(os.environ, {}, clear=True), pytest.raises(BrainBridgeAuthError, match="CLIENT_CERT_PATH"):
        _httpx_tls_options(settings)


def test_httpx_tls_options_production_refuses_http():
    settings = _settings(BRAIN_INGEST_URL="http://brain-api:8100")

    with (
        patch.dict(os.environ, {"APP_ENV": "production"}, clear=True),
        pytest.raises(BrainBridgeAuthError, match="https"),
    ):
        _httpx_tls_options(settings)


def test_httpx_tls_options_production_refuses_disabled_tls_verification():
    settings = _settings(BRAIN_INGEST_URL="https://brain-api:8100", BRAIN_INGEST_VERIFY_TLS=False)

    with (
        patch.dict(os.environ, {"APP_ENV": "staging"}, clear=True),
        pytest.raises(BrainBridgeAuthError, match="VERIFY_TLS"),
    ):
        _httpx_tls_options(settings)


def test_schedule_brain_outbox_dispatch_enqueues_due_ids():
    mod = _load_brain_bridge_tasks_mod()
    session = MagicMock()
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)

    with (
        patch.object(mod, "get_db_session", return_value=ctx),
        patch.object(mod, "get_due_outbox_ids", return_value=[1, 2, 3]),
        patch.object(mod.dispatch_brain_outbox_entry, "delay", create=True) as mock_delay,
    ):
        result = mod.schedule_brain_outbox_dispatch()

    assert result["queued"] == 3
    assert mock_delay.call_count == 3


def test_backfill_outbox_from_webhook_events_creates_missing_entries():
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.order_by.return_value.limit.return_value.all.return_value = [_webhook_event()]
    session.query.return_value = query

    created = MagicMock()
    created.id = 55
    setattr(created, "_brain_outbox_created", True)

    with patch("services.brain_bridge.service.create_outbox_entry", return_value=created):
        result = backfill_outbox_from_webhook_events(session, org_id=7, limit=10)

    assert result["scanned"] == 1
    assert result["created"] == 1
    assert result["outbox_ids"] == [55]
    session.flush.assert_called_once()


def test_requeue_outbox_events_resets_rows_for_replay():
    first = SimpleNamespace(
        id=9,
        status="dead_lettered",
        next_attempt_at=None,
        last_attempt_at=datetime(2026, 5, 12, 12, 0, tzinfo=timezone.utc),
        dead_lettered_at=datetime(2026, 5, 12, 12, 1, tzinfo=timezone.utc),
        last_error="boom",
        response_status_code=500,
    )
    second = SimpleNamespace(
        id=10,
        status="delivered",
        next_attempt_at=None,
        last_attempt_at=None,
        dead_lettered_at=None,
        last_error=None,
        response_status_code=200,
    )
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.order_by.return_value.limit.return_value.all.return_value = [first, second]
    session.query.return_value = query

    replay_ids = requeue_outbox_events(session, org_id=7, limit=10)

    assert replay_ids == [9, 10]
    assert first.status == "pending"
    assert first.last_error is None
    assert first.response_status_code is None
    assert second.status == "pending"


# ─── helpers ──────────────────────────────────────────────────────────────────


def _chain_session(rows=None, count=0):
    """Mock session where every ORM chain call returns the same mock query."""
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.order_by.return_value = query
    query.limit.return_value = query
    query.offset.return_value = query
    query.with_for_update.return_value = query
    query.first.return_value = None
    query.all.return_value = rows or []
    query.count.return_value = count
    session.query.return_value = query
    return session, query


def _pending_row():
    return SimpleNamespace(
        id=1,
        status="pending",
        attempt_count=0,
        next_attempt_at=None,
        last_attempt_at=None,
        payload={"event_id": "evt-1"},
        traceparent=None,
        event_id="evt-1",
    )


# ─── _parse_timestamp ─────────────────────────────────────────────────────────


def test_parse_timestamp_datetime_with_tz_is_normalised_to_utc():
    est = timezone(timedelta(hours=-5))
    dt = datetime(2026, 5, 12, 7, 0, tzinfo=est)
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp(dt, fallback)

    assert result.tzinfo == timezone.utc
    assert result.hour == 12  # 7 AM EST = 12 PM UTC


def test_parse_timestamp_datetime_without_tz_gets_utc():
    dt = datetime(2026, 5, 12, 10, 30)
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp(dt, fallback)

    assert result.tzinfo == timezone.utc
    assert result.hour == 10
    assert result.minute == 30


def test_parse_timestamp_invalid_string_returns_fallback():
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp("not-a-date", fallback)

    assert result == fallback


def test_parse_timestamp_none_returns_fallback():
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp(None, fallback)

    assert result == fallback


def test_parse_timestamp_empty_string_returns_fallback():
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp("   ", fallback)

    assert result == fallback


def test_parse_timestamp_valid_iso_string_with_tz():
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)

    result = _parse_timestamp("2026-05-12T12:00:00+00:00", fallback)

    assert result.year == 2026
    assert result.month == 5
    assert result.day == 12
    assert result.tzinfo == timezone.utc


# ─── _get_traceparent ─────────────────────────────────────────────────────────


def test_get_traceparent_returns_traceparent_from_injected_carrier():
    fake_propagate = MagicMock()

    def fake_inject(carrier):
        carrier["traceparent"] = "00-abc123-01"

    fake_propagate.inject = fake_inject

    with patch.dict("sys.modules", {"opentelemetry.propagate": fake_propagate}):
        result = _get_traceparent()

    assert result == "00-abc123-01"


def test_get_traceparent_returns_none_when_inject_raises():
    fake_propagate = MagicMock()
    fake_propagate.inject = MagicMock(side_effect=RuntimeError("otel unavailable"))

    with patch.dict("sys.modules", {"opentelemetry.propagate": fake_propagate}):
        result = _get_traceparent()

    assert result is None


def test_get_traceparent_returns_none_when_no_traceparent_key():
    fake_propagate = MagicMock()
    fake_propagate.inject = lambda carrier: None  # injects nothing

    with patch.dict("sys.modules", {"opentelemetry.propagate": fake_propagate}):
        result = _get_traceparent()

    assert result is None


# ─── _build_idempotency_key ───────────────────────────────────────────────────


def test_build_idempotency_key_uses_external_id_and_hash():
    event = _webhook_event()
    key = _build_idempotency_key(event)

    assert key == f"github:42:{'a' * 16}"


def test_build_idempotency_key_falls_back_to_webhook_id():
    event = _webhook_event()
    event.external_id = None
    event.payload_hash = None

    key = _build_idempotency_key(event)

    assert key == f"github:webhook-{event.id}:"


# ─── brain_ingest_enabled ─────────────────────────────────────────────────────


def test_brain_ingest_enabled_returns_true():
    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        assert brain_ingest_enabled() is True


def test_brain_ingest_enabled_returns_false():
    with patch("services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_ENABLED=False)):
        assert brain_ingest_enabled() is False


# ─── create_outbox_entry ──────────────────────────────────────────────────────


def test_create_outbox_entry_returns_none_when_disabled():
    session = MagicMock()
    webhook_event = _webhook_event()

    with patch("services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_ENABLED=False)):
        result = create_outbox_entry(session, webhook_event=webhook_event, contract_dict={})

    assert result is None
    session.add.assert_not_called()


def test_create_outbox_entry_returns_existing_on_duplicate():
    existing_row = SimpleNamespace(id=99, status="pending")
    session = MagicMock()
    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = existing_row
    session.query.return_value = query

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("services.brain_bridge.service._get_traceparent", return_value=None),
    ):
        result = create_outbox_entry(
            session,
            webhook_event=_webhook_event(),
            contract_dict={"source": "github", "category": "pr", "event_type": "opened"},
        )

    assert result is existing_row
    session.add.assert_not_called()


# ─── get_due_outbox_ids ───────────────────────────────────────────────────────


def test_get_due_outbox_ids_returns_ids_from_rows():
    session, _ = _chain_session(rows=[(1,), (2,), (3,)])

    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        ids = get_due_outbox_ids(session)

    assert ids == [1, 2, 3]


def test_get_due_outbox_ids_uses_explicit_limit():
    session, query = _chain_session(rows=[(7,)])

    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        ids = get_due_outbox_ids(session, limit=1)

    assert ids == [7]
    query.limit.assert_called_with(1)


def test_get_due_outbox_ids_returns_empty_list_when_no_rows():
    session, _ = _chain_session(rows=[])

    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        ids = get_due_outbox_ids(session)

    assert ids == []


def test_get_due_outbox_ids_falls_back_to_batch_size_setting():
    session, query = _chain_session(rows=[])

    with patch("services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_BATCH_SIZE=25)):
        get_due_outbox_ids(session)

    query.limit.assert_called_with(25)


# ─── list_outbox_events ───────────────────────────────────────────────────────


def test_list_outbox_events_no_filters_returns_all():
    rows = [MagicMock(), MagicMock()]
    session, _ = _chain_session(rows=rows, count=2)

    result_rows, total = list_outbox_events(session)

    assert total == 2
    assert result_rows == rows


def test_list_outbox_events_with_status_filter():
    session, query = _chain_session(rows=[], count=0)

    list_outbox_events(session, status="pending")

    assert query.filter.call_count >= 1


def test_list_outbox_events_with_org_id_filter():
    session, query = _chain_session(rows=[], count=0)

    list_outbox_events(session, org_id=7)

    assert query.filter.call_count >= 1


def test_list_outbox_events_with_all_filters():
    session, query = _chain_session(rows=[], count=0)

    list_outbox_events(session, status="pending", org_id=7, source="github", category="pr")

    assert query.filter.call_count >= 4


# ─── serialize_outbox_event ───────────────────────────────────────────────────


def test_serialize_outbox_event_all_fields_present():
    now = datetime(2026, 5, 12, 12, 0, tzinfo=timezone.utc)
    row = SimpleNamespace(
        id=1,
        org_id=7,
        webhook_event_id=11,
        producer="backend",
        schema_version="ingest.v1",
        event_id="evt-123",
        idempotency_key="github:42:aaaa",
        source="github",
        category="pull_request",
        event_type="opened",
        status="delivered",
        attempt_count=1,
        payload_hash="a" * 64,
        response_status_code=200,
        last_error=None,
        next_attempt_at=now,
        last_attempt_at=now,
        delivered_at=now,
        dead_lettered_at=None,
        created_at=now,
        updated_at=now,
    )

    result = serialize_outbox_event(row)

    assert result["id"] == 1
    assert result["source"] == "github"
    assert result["status"] == "delivered"
    assert result["next_attempt_at"] == now.isoformat()
    assert result["dead_lettered_at"] is None
    assert result["delivered_at"] == now.isoformat()


def test_serialize_outbox_event_none_timestamps_become_none():
    row = SimpleNamespace(
        id=2,
        org_id=7,
        webhook_event_id=11,
        producer="backend",
        schema_version="ingest.v1",
        event_id="evt-456",
        idempotency_key="github:42:bbbb",
        source="github",
        category="pr",
        event_type="opened",
        status="pending",
        attempt_count=0,
        payload_hash="",
        response_status_code=None,
        last_error=None,
        next_attempt_at=None,
        last_attempt_at=None,
        delivered_at=None,
        dead_lettered_at=None,
        created_at=None,
        updated_at=None,
    )

    result = serialize_outbox_event(row)

    assert result["next_attempt_at"] is None
    assert result["delivered_at"] is None
    assert result["created_at"] is None
    assert result["updated_at"] is None


# ─── _contract_from_webhook_event ─────────────────────────────────────────────


def test_contract_from_webhook_event_uses_event_fields():
    result = _contract_from_webhook_event(_webhook_event())

    assert result["source"] == "github"
    assert result["category"] == "pull_request"
    assert result["event_type"] == "pull_request.opened"
    assert result["external_id"] == "42"
    assert "2026-05-12" in result["timestamp"]


def test_contract_from_webhook_event_falls_back_to_unknown_and_webhook_id():
    event = _webhook_event()
    event.category = None
    event.event_type = None
    event.external_id = None
    event.created_at = None

    result = _contract_from_webhook_event(event)

    assert result["category"] == "unknown"
    assert result["event_type"] == "unknown"
    assert result["external_id"] == f"webhook-{event.id}"
    assert "timestamp" in result


# ─── backfill_outbox_from_webhook_events ──────────────────────────────────────


def test_backfill_with_source_and_category_filters():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = []

    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        result = backfill_outbox_from_webhook_events(session, source="github", category="pr")

    assert result["scanned"] == 0
    assert result["created"] == 0


def test_backfill_with_webhook_event_ids_filter():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = []

    with patch("services.brain_bridge.service.get_settings", return_value=_settings()):
        result = backfill_outbox_from_webhook_events(session, webhook_event_ids=[1, 2, 3])

    assert result["scanned"] == 0


def test_backfill_skips_when_create_returns_none():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = [_webhook_event()]

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("services.brain_bridge.service.create_outbox_entry", return_value=None),
    ):
        result = backfill_outbox_from_webhook_events(session, org_id=7)

    assert result["scanned"] == 1
    assert result["created"] == 0
    assert result["existing"] == 0
    session.flush.assert_not_called()


def test_backfill_increments_existing_for_non_new_entries():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = [_webhook_event()]
    # Use SimpleNamespace so getattr(_brain_outbox_created, False) returns the default False
    existing = SimpleNamespace(id=77)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("services.brain_bridge.service.create_outbox_entry", return_value=existing),
    ):
        result = backfill_outbox_from_webhook_events(session, org_id=7)

    assert result["existing"] == 1
    assert result["created"] == 0


# ─── requeue_outbox_events ────────────────────────────────────────────────────


def test_requeue_with_outbox_ids_bypasses_other_filters():
    row = SimpleNamespace(
        id=5,
        status="dead_lettered",
        next_attempt_at=None,
        last_attempt_at=None,
        dead_lettered_at=None,
        last_error=None,
        response_status_code=None,
    )
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = [row]

    ids = requeue_outbox_events(session, outbox_ids=[5])

    assert ids == [5]
    assert row.status == "pending"
    assert row.last_error is None


def test_requeue_with_explicit_status_filter():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = []

    requeue_outbox_events(session, org_id=7, status="dead_lettered")

    # org_id filter + status filter → at least 2 filter calls
    assert query.filter.call_count >= 2


def test_requeue_with_source_filter():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = []

    requeue_outbox_events(session, source="github")

    assert query.filter.call_count >= 2  # default status.in_ + source


def test_requeue_uses_default_status_filter_when_none_given():
    session, query = _chain_session()
    query.order_by.return_value.limit.return_value.all.return_value = []

    requeue_outbox_events(session)  # no status → falls to the else branch

    assert query.filter.call_count >= 1


# ─── _classify_response ───────────────────────────────────────────────────────


def test_classify_response_401_raises_auth_error():
    with pytest.raises(BrainBridgeAuthError, match="401"):
        _classify_response(SimpleNamespace(status_code=401, text="Unauthorized"))


def test_classify_response_403_raises_auth_error():
    with pytest.raises(BrainBridgeAuthError, match="403"):
        _classify_response(SimpleNamespace(status_code=403, text="Forbidden"))


def test_classify_response_429_raises_retryable_error():
    with pytest.raises(BrainBridgeRetryableError, match="429"):
        _classify_response(SimpleNamespace(status_code=429, text="Rate Limited"))


def test_classify_response_503_raises_retryable_error():
    with pytest.raises(BrainBridgeRetryableError, match="503"):
        _classify_response(SimpleNamespace(status_code=503, text="Service Unavailable"))


def test_classify_response_422_raises_permanent_error():
    with pytest.raises(BrainBridgePermanentError, match="422"):
        _classify_response(SimpleNamespace(status_code=422, text="Unprocessable Entity"))


def test_classify_response_400_raises_permanent_error():
    with pytest.raises(BrainBridgePermanentError, match="400"):
        _classify_response(SimpleNamespace(status_code=400, text="Bad Request"))


def test_classify_response_2xx_does_not_raise():
    for code in (200, 201, 202):
        _classify_response(SimpleNamespace(status_code=code, text="ok"))  # no exception


# ─── _next_attempt_at ─────────────────────────────────────────────────────────


def test_next_attempt_at_first_attempt_uses_base_seconds():
    with patch(
        "services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_RETRY_BASE_SECONDS=30)
    ):
        result = _next_attempt_at(0)

    now = datetime.now(timezone.utc)
    diff = (result - now).total_seconds()
    assert 25 <= diff <= 35  # ~30 seconds ahead


def test_next_attempt_at_high_attempt_is_capped_at_3600():
    with patch(
        "services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_RETRY_BASE_SECONDS=30)
    ):
        result = _next_attempt_at(20)

    now = datetime.now(timezone.utc)
    diff = (result - now).total_seconds()
    assert 3590 <= diff <= 3610


# ─── _mark_delivered ─────────────────────────────────────────────────────────


def test_mark_delivered_sets_status_and_clears_error():
    row = SimpleNamespace(
        id=1,
        status="dispatching",
        response_status_code=None,
        delivered_at=None,
        last_error="previous error",
    )
    session_ctx = _session_with_row(row)

    with patch("database.db.get_db_session", return_value=session_ctx):
        _mark_delivered(1, 200)

    assert row.status == "delivered"
    assert row.response_status_code == 200
    assert row.last_error is None
    assert row.delivered_at is not None


def test_mark_delivered_noop_when_row_missing():
    session_ctx = _session_with_row(None)

    with patch("database.db.get_db_session", return_value=session_ctx):
        _mark_delivered(999, 200)  # must not raise


# ─── _mark_failed ─────────────────────────────────────────────────────────────


def test_mark_failed_returns_missing_when_row_not_found():
    session_ctx = _session_with_row(None)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = _mark_failed(999, error="boom", permanent=False)

    assert result == {"ok": False, "status": "missing"}


def test_mark_failed_permanent_true_dead_letters_row():
    row = SimpleNamespace(id=1, status="dispatching", attempt_count=1, dead_lettered_at=None, last_error=None)
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = _mark_failed(1, error="auth error", permanent=True)

    assert result["status"] == "dead_lettered"
    assert row.status == "dead_lettered"
    assert row.dead_lettered_at is not None


def test_mark_failed_max_attempts_reached_dead_letters_row():
    row = SimpleNamespace(id=1, status="retrying", attempt_count=4, dead_lettered_at=None, last_error=None)
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_MAX_ATTEMPTS=4)),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = _mark_failed(1, error="too many attempts", permanent=False)

    assert result["status"] == "dead_lettered"


def test_mark_failed_below_max_attempts_sets_retrying():
    row = SimpleNamespace(
        id=1, status="dispatching", attempt_count=1, dead_lettered_at=None, last_error=None, next_attempt_at=None
    )
    session_ctx = _session_with_row(row)
    future = datetime(2026, 5, 13, 0, 0, tzinfo=timezone.utc)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch("services.brain_bridge.service._next_attempt_at", return_value=future),
    ):
        result = _mark_failed(1, error="timeout", permanent=False)

    assert result["status"] == "retrying"
    assert row.status == "retrying"
    assert row.next_attempt_at == future


# ─── dispatch_outbox_entry early-return paths ─────────────────────────────────


def test_dispatch_returns_disabled_when_ingest_off():
    with patch("services.brain_bridge.service.get_settings", return_value=_settings(BRAIN_INGEST_ENABLED=False)):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "disabled"}


def test_dispatch_marks_failed_when_no_shared_secret():
    with (
        patch(
            "services.brain_bridge.service.get_settings",
            return_value=_settings(BRAIN_INGEST_SHARED_SECRET_CURRENT=""),
        ),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "dead_lettered"},
        ) as mock_failed,
    ):
        result = dispatch_outbox_entry(1)

    assert result["status"] == "dead_lettered"
    assert mock_failed.call_args.kwargs["permanent"] is True


def test_dispatch_returns_missing_when_row_not_found():
    session_ctx = _session_with_row(None)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": False, "status": "missing"}


def test_dispatch_returns_status_for_already_delivered_row():
    row = SimpleNamespace(
        id=1,
        status="delivered",
        last_attempt_at=None,
        next_attempt_at=None,
        attempt_count=0,
        payload={},
        traceparent=None,
        event_id="e1",
    )
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "delivered"}


def test_dispatch_returns_status_for_dead_lettered_row():
    row = SimpleNamespace(
        id=1,
        status="dead_lettered",
        last_attempt_at=None,
        next_attempt_at=None,
        attempt_count=0,
        payload={},
        traceparent=None,
        event_id="e1",
    )
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "dead_lettered"}


def test_dispatch_returns_busy_for_recent_dispatching_row():
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id=1,
        status="dispatching",
        last_attempt_at=now,
        next_attempt_at=None,
        attempt_count=1,
        payload={},
        traceparent=None,
        event_id="e1",
    )
    session_ctx = _session_with_row(row)

    with (
        patch(
            "services.brain_bridge.service.get_settings",
            return_value=_settings(BRAIN_INGEST_DISPATCH_STALE_SECONDS=300),
        ),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "busy"}


def test_dispatch_returns_deferred_for_future_retry():
    future = datetime.now(timezone.utc) + timedelta(minutes=5)
    row = SimpleNamespace(
        id=1,
        status="retrying",
        last_attempt_at=None,
        next_attempt_at=future,
        attempt_count=1,
        payload={},
        traceparent=None,
        event_id="e1",
    )
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
    ):
        result = dispatch_outbox_entry(1)

    assert result == {"ok": True, "status": "deferred"}


# ─── dispatch_outbox_entry exception handlers ─────────────────────────────────


def test_dispatch_handles_timeout_exception():
    row = _pending_row()
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.side_effect = httpx.TimeoutException("timed out")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "retrying"},
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", return_value="token"),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "retrying"
    assert mock_failed.call_args.kwargs["permanent"] is False


def test_dispatch_handles_http_error():
    row = _pending_row()
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.side_effect = httpx.HTTPError("connection refused")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "retrying"},
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", return_value="token"),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "retrying"
    assert mock_failed.call_args.kwargs["permanent"] is False


def test_dispatch_handles_auth_error_from_brain_response():
    row = _pending_row()
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(status_code=401, text="Unauthorized")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "dead_lettered"},
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", return_value="token"),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "dead_lettered"
    assert mock_failed.call_args.kwargs["permanent"] is True


def test_dispatch_handles_permanent_error_from_brain_response():
    row = _pending_row()
    session_ctx = _session_with_row(row)
    mock_client = MagicMock()
    mock_client.post.return_value = SimpleNamespace(status_code=422, text="Invalid payload")

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "dead_lettered"},
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", return_value="token"),
        patch("httpx.Client") as mock_httpx,
    ):
        mock_httpx.return_value.__enter__.return_value = mock_client
        result = dispatch_outbox_entry(1)

    assert result["status"] == "dead_lettered"
    assert mock_failed.call_args.kwargs["permanent"] is True


def test_dispatch_handles_runtime_error_from_jwt():
    row = _pending_row()
    session_ctx = _session_with_row(row)

    with (
        patch("services.brain_bridge.service.get_settings", return_value=_settings()),
        patch("database.db.get_db_session", return_value=session_ctx),
        patch(
            "services.brain_bridge.service._mark_failed",
            return_value={"ok": False, "status": "dead_lettered"},
        ) as mock_failed,
        patch("services.brain_bridge.service.get_service_jwt", side_effect=RuntimeError("config error")),
        patch("httpx.Client"),
    ):
        result = dispatch_outbox_entry(1)

    assert result["status"] == "dead_lettered"
    assert mock_failed.call_args.kwargs["permanent"] is True
