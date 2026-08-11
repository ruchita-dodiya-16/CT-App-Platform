from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from core.config import get_settings
from database.models.integration_models import BrainOutboxEvent, WebhookEvent
from database.repositories.brain_outbox_repo import BrainOutboxRepository
from services.brain_bridge.contracts import BrainIngestEnvelope, BrainIngestEvent
from services.brain_bridge.errors import (
    BrainBridgeAuthError,
    BrainBridgePermanentError,
    BrainBridgeRetryableError,
)
from services.brain_bridge.identity import resolve_change_identity
from services.brain_bridge.security import build_signed_headers
from services.brain_bridge.tokens import get_service_jwt

logger = logging.getLogger(__name__)
_PRODUCTION_ENVS = {"production", "prod", "staging", "stage"}

# Retention policy for BrainOutboxEvent rows.
# Delivered events only need to stick around long enough to prevent duplicate
# re-creation (the idempotency_key uniqueness constraint handles the hot path;
# these limits cover cold-path GC).  Failed/dead-lettered rows are kept longer
# for operational debugging.
MAX_RETENTION_DAYS_DELIVERED = 7
MAX_RETENTION_DAYS_FAILED = 30


def brain_ingest_enabled() -> bool:
    return get_settings().BRAIN_INGEST_ENABLED


def _parse_timestamp(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        normalized = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            logger.warning("brain_bridge_invalid_timestamp value=%s", value)
    return fallback.astimezone(timezone.utc) if fallback.tzinfo else fallback.replace(tzinfo=timezone.utc)


def _get_traceparent() -> str | None:
    carrier: dict[str, str] = {}
    try:
        from opentelemetry.propagate import inject

        inject(carrier)
    except Exception:
        return None
    return carrier.get("traceparent")


def _build_idempotency_key(webhook_event: WebhookEvent) -> str:
    external_id = webhook_event.external_id or f"webhook-{webhook_event.id}"
    payload_hash = (webhook_event.payload_hash or "")[:16]
    return f"{webhook_event.source}:{external_id}:{payload_hash}"


def build_envelope(webhook_event: WebhookEvent, contract_dict: dict[str, Any]) -> BrainIngestEnvelope:
    settings = get_settings()
    occurred_at = _parse_timestamp(contract_dict.get("timestamp"), webhook_event.created_at)
    identity = resolve_change_identity(webhook_event, contract_dict)
    metadata = dict(contract_dict.get("metadata") or webhook_event.metadata_payload or {})
    metadata["project_resolution"] = identity.project_resolution
    if identity.change_id is not None:
        metadata["change_id"] = identity.change_id
    if identity.project_id is not None:
        metadata["project_id"] = identity.project_id
    if identity.repo_full_name is not None:
        metadata["repo_full_name"] = identity.repo_full_name
    if identity.pr_number is not None:
        metadata["pr_number"] = identity.pr_number
    if identity.branch is not None:
        metadata["branch"] = identity.branch
    if identity.head_sha is not None:
        metadata["head_sha"] = identity.head_sha
    if identity.change_status is not None:
        metadata["change_status"] = identity.change_status
    event = BrainIngestEvent(
        webhook_event_id=webhook_event.id,
        source=contract_dict.get("source") or webhook_event.source,
        category=contract_dict.get("category") or webhook_event.category or "unknown",
        event_type=contract_dict.get("event_type") or webhook_event.event_type or "unknown",
        external_id=contract_dict.get("external_id") or webhook_event.external_id or f"webhook-{webhook_event.id}",
        occurred_at=occurred_at,
        payload_hash=webhook_event.payload_hash or "",
        metadata=metadata,
        raw_payload=webhook_event.raw_payload,
    )
    return BrainIngestEnvelope(
        producer=settings.BRAIN_INGEST_PRODUCER_ID,
        event_id=uuid.uuid4().hex,
        org_id=webhook_event.org_id,
        idempotency_key=_build_idempotency_key(webhook_event),
        traceparent=_get_traceparent(),
        event=event,
    )


def create_outbox_entry(
    session,
    *,
    webhook_event: WebhookEvent,
    contract_dict: dict[str, Any],
) -> BrainOutboxEvent | None:
    """Create a BrainOutboxEvent for reliable delivery to the Brain service.

    **Why an outbox table when we already have WebhookEvent?**

    WebhookEvent is an *inbound* audit log — it records what the platform
    received from external providers (GitHub, Jira, etc.) and is the source of
    truth for ingestion.  BrainOutboxEvent is an *outbound* delivery ledger
    implementing the transactional-outbox pattern: it guarantees at-least-once
    forwarding of normalised events to the Brain service, with its own retry /
    back-off / dead-letter lifecycle that is independent of webhook processing.

    The two tables intentionally overlap on a few descriptive columns (source,
    category, event_type, payload_hash) so the outbox dispatcher can operate
    without joining back to webhook_events on every tick.  The authoritative
    raw payload remains in webhook_events; the outbox carries the *transformed*
    Brain-ingest envelope.

    **Deduplication:** the ``idempotency_key`` (built from source + external_id
    + payload_hash prefix) combined with the DB unique constraint
    ``(org_id, idempotency_key)`` prevents the same logical event from being
    enqueued twice — even across retries, backfills, or concurrent requests.
    """
    if not brain_ingest_enabled():
        return None

    envelope = build_envelope(webhook_event, contract_dict)
    payload = envelope.model_dump(mode="json")
    repo = BrainOutboxRepository(session)
    existing = repo.find_by_idempotency(envelope.org_id, envelope.idempotency_key)
    if existing:
        return existing

    outbox = BrainOutboxEvent(
        org_id=envelope.org_id,
        webhook_event_id=webhook_event.id,
        producer=envelope.producer,
        schema_version=envelope.schema_version,
        event_id=envelope.event_id,
        idempotency_key=envelope.idempotency_key,
        source=envelope.event.source,
        category=envelope.event.category,
        event_type=envelope.event.event_type,
        payload=payload,
        payload_hash=webhook_event.payload_hash or "",
        traceparent=envelope.traceparent,
        next_attempt_at=datetime.now(timezone.utc),
    )
    setattr(outbox, "_brain_outbox_created", True)
    return repo.add(outbox)


def get_due_outbox_ids(session, *, limit: int | None = None) -> list[int]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(seconds=settings.BRAIN_INGEST_DISPATCH_STALE_SECONDS)
    batch_size = limit or settings.BRAIN_INGEST_BATCH_SIZE
    return BrainOutboxRepository(session).list_due_ids(now=now, stale_before=stale_before, batch_size=batch_size)


def list_outbox_events(
    session,
    *,
    status: str | None = None,
    org_id: int | None = None,
    source: str | None = None,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[BrainOutboxEvent], int]:
    return BrainOutboxRepository(session).list_filtered(
        status=status,
        org_id=org_id,
        source=source,
        category=category,
        limit=limit,
        offset=offset,
    )


def serialize_outbox_event(row: BrainOutboxEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "org_id": row.org_id,
        "webhook_event_id": row.webhook_event_id,
        "producer": row.producer,
        "schema_version": row.schema_version,
        "event_id": row.event_id,
        "idempotency_key": row.idempotency_key,
        "source": row.source,
        "category": row.category,
        "event_type": row.event_type,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "payload_hash": row.payload_hash,
        "response_status_code": row.response_status_code,
        "last_error": row.last_error,
        "next_attempt_at": row.next_attempt_at.isoformat() if row.next_attempt_at else None,
        "last_attempt_at": row.last_attempt_at.isoformat() if row.last_attempt_at else None,
        "delivered_at": row.delivered_at.isoformat() if row.delivered_at else None,
        "dead_lettered_at": row.dead_lettered_at.isoformat() if row.dead_lettered_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _contract_from_webhook_event(webhook_event: WebhookEvent) -> dict[str, Any]:
    return {
        "category": webhook_event.category or "unknown",
        "event_type": webhook_event.event_type or "unknown",
        "source": webhook_event.source,
        "external_id": webhook_event.external_id or f"webhook-{webhook_event.id}",
        "timestamp": webhook_event.created_at.isoformat()
        if webhook_event.created_at
        else datetime.now(timezone.utc).isoformat(),
        "metadata": dict(webhook_event.metadata_payload or {}),
    }


def backfill_outbox_from_webhook_events(
    session,
    *,
    org_id: int | None = None,
    source: str | None = None,
    category: str | None = None,
    webhook_event_ids: list[int] | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    query = session.query(WebhookEvent)
    if webhook_event_ids:
        query = query.filter(WebhookEvent.id.in_(webhook_event_ids))
    if org_id is not None:
        query = query.filter(WebhookEvent.org_id == org_id)
    if source:
        query = query.filter(WebhookEvent.source == source)
    if category:
        query = query.filter(WebhookEvent.category == category)

    rows = query.order_by(WebhookEvent.created_at.desc()).limit(limit).all()
    created: list[BrainOutboxEvent] = []
    existing = 0
    for webhook_event in rows:
        outbox = create_outbox_entry(
            session,
            webhook_event=webhook_event,
            contract_dict=_contract_from_webhook_event(webhook_event),
        )
        if outbox is None:
            continue
        if getattr(outbox, "_brain_outbox_created", False):
            created.append(outbox)
        else:
            existing += 1

    if created:
        session.flush()
    created_ids = [row.id for row in created if getattr(row, "id", None) is not None]
    return {
        "scanned": len(rows),
        "created": len(created_ids),
        "existing": existing,
        "outbox_ids": created_ids,
    }


def requeue_outbox_events(
    session,
    *,
    outbox_ids: list[int] | None = None,
    org_id: int | None = None,
    status: str | None = None,
    source: str | None = None,
    limit: int = 100,
) -> list[int]:
    query = session.query(BrainOutboxEvent)
    if outbox_ids:
        query = query.filter(BrainOutboxEvent.id.in_(outbox_ids))
    else:
        if org_id is not None:
            query = query.filter(BrainOutboxEvent.org_id == org_id)
        if status:
            query = query.filter(BrainOutboxEvent.status == status)
        else:
            query = query.filter(BrainOutboxEvent.status.in_(("dead_lettered", "retrying", "dispatching", "delivered")))
        if source:
            query = query.filter(BrainOutboxEvent.source == source)

    rows = query.order_by(BrainOutboxEvent.created_at.desc()).limit(limit).all()
    now = datetime.now(timezone.utc)
    replay_ids: list[int] = []
    for row in rows:
        row.status = "pending"
        row.next_attempt_at = now
        row.last_attempt_at = None
        row.dead_lettered_at = None
        row.last_error = None
        row.response_status_code = None
        replay_ids.append(row.id)
    return replay_ids


def cleanup_delivered_events(
    session,
    *,
    delivered_retention_days: int = MAX_RETENTION_DAYS_DELIVERED,
    failed_retention_days: int = MAX_RETENTION_DAYS_FAILED,
    batch_limit: int = 500,
) -> dict[str, int]:
    """Delete old outbox rows that have reached a terminal state.

    Delivered events are removed after ``delivered_retention_days`` (default 7)
    and dead-lettered events after ``failed_retention_days`` (default 30).
    Rows still in-flight (pending / retrying / dispatching) are never touched.

    This is safe because:
    - The idempotency_key uniqueness constraint prevents duplicates while a row
      exists, and once the retention window passes the original webhook can be
      re-ingested via backfill if needed.
    - The authoritative event data lives in ``webhook_events``; the outbox is
      only a delivery-tracking side-table.

    Returns a dict with counts of deleted delivered and failed rows.
    """
    now = datetime.now(timezone.utc)
    delivered_cutoff = now - timedelta(days=delivered_retention_days)
    failed_cutoff = now - timedelta(days=failed_retention_days)
    repo = BrainOutboxRepository(session)
    delivered_deleted = repo.delete_delivered_before(delivered_cutoff, batch_limit=batch_limit)
    failed_deleted = repo.delete_dead_lettered_before(failed_cutoff, batch_limit=batch_limit)

    if delivered_deleted or failed_deleted:
        logger.info(
            "brain_outbox_cleanup delivered_deleted=%d failed_deleted=%d",
            delivered_deleted,
            failed_deleted,
        )

    return {"delivered_deleted": delivered_deleted, "failed_deleted": failed_deleted}


def _dispatch_url() -> str:
    settings = get_settings()
    return f"{settings.BRAIN_INGEST_URL}{settings.BRAIN_INGEST_PATH}"


def _is_production_like_environment() -> bool:
    candidates = (
        os.getenv("ENV", ""),
        os.getenv("ENVIRONMENT", ""),
        os.getenv("APP_ENV", ""),
        os.getenv("SENTRY_ENVIRONMENT", ""),
    )
    return any(candidate.strip().lower() in _PRODUCTION_ENVS for candidate in candidates)


def _httpx_tls_options(settings: Any) -> dict[str, Any]:
    url = f"{settings.BRAIN_INGEST_URL}{settings.BRAIN_INGEST_PATH}"
    scheme = urlparse(url).scheme.lower()
    production_like = _is_production_like_environment()
    if production_like and settings.BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD and scheme != "https":
        raise BrainBridgeAuthError("BRAIN_INGEST_URL must use https in staging/production")
    if production_like and not settings.BRAIN_INGEST_VERIFY_TLS:
        raise BrainBridgeAuthError("BRAIN_INGEST_VERIFY_TLS cannot be disabled in staging/production")
    if settings.BRAIN_INGEST_TLS_ENABLED and (
        not settings.BRAIN_INGEST_CLIENT_CERT_PATH or not settings.BRAIN_INGEST_CLIENT_KEY_PATH
    ):
        raise BrainBridgeAuthError("BRAIN_INGEST_CLIENT_CERT_PATH and BRAIN_INGEST_CLIENT_KEY_PATH are required")

    verify: bool | str = settings.BRAIN_INGEST_VERIFY_TLS
    if settings.BRAIN_INGEST_VERIFY_TLS and settings.BRAIN_INGEST_CA_BUNDLE_PATH:
        verify = settings.BRAIN_INGEST_CA_BUNDLE_PATH

    options: dict[str, Any] = {"verify": verify}
    if settings.BRAIN_INGEST_TLS_ENABLED:
        options["cert"] = (settings.BRAIN_INGEST_CLIENT_CERT_PATH, settings.BRAIN_INGEST_CLIENT_KEY_PATH)
    return options


def _classify_response(response: httpx.Response) -> None:
    if response.status_code in (200, 201, 202):
        return
    message = response.text[:500]
    if response.status_code in (401, 403):
        raise BrainBridgeAuthError(f"Brain ingest auth failed: {response.status_code} {message}")
    if response.status_code in (408, 425, 429) or response.status_code >= 500:
        raise BrainBridgeRetryableError(f"Brain ingest temporary failure: {response.status_code} {message}")
    raise BrainBridgePermanentError(f"Brain ingest rejected payload: {response.status_code} {message}")


def _next_attempt_at(attempt_count: int) -> datetime:
    settings = get_settings()
    delay_seconds = settings.BRAIN_INGEST_RETRY_BASE_SECONDS * (2 ** max(attempt_count - 1, 0))
    delay_seconds = min(delay_seconds, 3600)
    return datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)


def _mark_delivered(outbox_id: int, response_status_code: int) -> None:
    from database.db import get_db_session

    with get_db_session() as session:
        row = session.query(BrainOutboxEvent).filter(BrainOutboxEvent.id == outbox_id).first()
        if not row:
            return
        row.status = "delivered"
        row.response_status_code = response_status_code
        row.delivered_at = datetime.now(timezone.utc)
        row.last_error = None


def _mark_failed(outbox_id: int, *, error: str, permanent: bool) -> dict[str, Any]:
    from database.db import get_db_session

    settings = get_settings()
    with get_db_session() as session:
        row = session.query(BrainOutboxEvent).filter(BrainOutboxEvent.id == outbox_id).first()
        if not row:
            return {"ok": False, "status": "missing"}
        row.last_error = error
        if permanent or row.attempt_count >= settings.BRAIN_INGEST_MAX_ATTEMPTS:
            row.status = "dead_lettered"
            row.dead_lettered_at = datetime.now(timezone.utc)
            return {"ok": False, "status": "dead_lettered", "attempt_count": row.attempt_count}
        row.status = "retrying"
        row.next_attempt_at = _next_attempt_at(row.attempt_count)
        return {"ok": False, "status": "retrying", "attempt_count": row.attempt_count}


def dispatch_outbox_entry(outbox_id: int) -> dict[str, Any]:
    from database.db import get_db_session

    settings = get_settings()
    if not settings.BRAIN_INGEST_ENABLED:
        return {"ok": True, "status": "disabled"}
    if not settings.BRAIN_INGEST_SHARED_SECRET_CURRENT:
        return _mark_failed(
            outbox_id,
            error="BRAIN_INGEST_SHARED_SECRET_CURRENT is not configured",
            permanent=True,
        )

    payload: dict[str, Any] | None = None
    traceparent: str | None = None
    event_id: str | None = None
    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(seconds=settings.BRAIN_INGEST_DISPATCH_STALE_SECONDS)

    with get_db_session() as session:
        row = session.query(BrainOutboxEvent).filter(BrainOutboxEvent.id == outbox_id).with_for_update().first()
        if not row:
            return {"ok": False, "status": "missing"}
        if row.status in ("delivered", "dead_lettered"):
            return {"ok": True, "status": row.status}
        if row.status == "dispatching" and row.last_attempt_at and row.last_attempt_at > stale_before:
            return {"ok": True, "status": "busy"}
        if row.status == "retrying" and row.next_attempt_at and row.next_attempt_at > now:
            return {"ok": True, "status": "deferred"}

        row.status = "dispatching"
        row.last_attempt_at = now
        row.attempt_count += 1
        payload = dict(row.payload or {})
        traceparent = row.traceparent
        event_id = row.event_id

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = build_signed_headers(
        producer=settings.BRAIN_INGEST_PRODUCER_ID,
        body=body,
        shared_secret=settings.BRAIN_INGEST_SHARED_SECRET_CURRENT,
    )
    if traceparent:
        headers["traceparent"] = traceparent

    try:
        headers["Authorization"] = f"Bearer {get_service_jwt(settings)}"
        with httpx.Client(
            timeout=settings.BRAIN_INGEST_TIMEOUT_SECONDS,
            follow_redirects=False,
            **_httpx_tls_options(settings),
        ) as client:
            response = client.post(_dispatch_url(), content=body, headers=headers)
        _classify_response(response)
        _mark_delivered(outbox_id, response.status_code)
        logger.info(
            "brain_bridge_delivered outbox_id=%s event_id=%s status_code=%s",
            outbox_id,
            event_id,
            response.status_code,
        )
        return {"ok": True, "status": "delivered", "status_code": response.status_code}
    except httpx.TimeoutException as exc:
        logger.warning("brain_bridge_timeout outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=False)
    except httpx.HTTPError as exc:
        logger.warning("brain_bridge_http_error outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=False)
    except BrainBridgeRetryableError as exc:
        logger.warning("brain_bridge_retryable outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=False)
    except BrainBridgeAuthError as exc:
        logger.error("brain_bridge_auth_error outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=True)
    except BrainBridgePermanentError as exc:
        logger.error("brain_bridge_permanent outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=True)
    except RuntimeError as exc:
        logger.error("brain_bridge_config_error outbox_id=%s error=%s", outbox_id, exc)
        return _mark_failed(outbox_id, error=str(exc), permanent=True)
