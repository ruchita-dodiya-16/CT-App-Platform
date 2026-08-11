from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from brain_api.schemas import BrainIngestEnvelope, BrainIngestEvent
from brain_api.services.ingest_service import ingest_envelope


def _envelope() -> BrainIngestEnvelope:
    return BrainIngestEnvelope(
        schema_version="ingest.v1",
        producer="backend",
        event_id="evt-1",
        org_id=7,
        emitted_at=datetime.now(UTC),
        idempotency_key="github:42:deadbeef",
        traceparent="00-trace",
        event=BrainIngestEvent(
            webhook_event_id=11,
            source="github",
            category="pull_request",
            event_type="pull_request.opened",
            external_id="42",
            occurred_at=datetime.now(UTC),
            payload_hash="a" * 64,
            metadata={
                "repo_full_name": "acme/repo",
                "pr_number": 42,
                "head_sha": "abc123",
                "branch": "feature/prs",
                "change_status": "open",
                "change_id": "chg_pr_1234567890abcdef1234",
            },
            raw_payload={
                "action": "opened",
                "pull_request": {
                    "number": 42,
                    "title": "Improve PRS",
                    "head": {"ref": "feature/prs", "sha": "abc123"},
                },
                "repository": {"full_name": "acme/repo"},
            },
        ),
    )


@pytest.mark.asyncio
async def test_ingest_relays_github_events_to_raw_git() -> None:
    session = MagicMock()
    envelope = _envelope()
    mock_repo = MagicMock()
    mock_repo.find_by_idempotency.return_value = None
    mock_repo.create_from_envelope.return_value = SimpleNamespace(
        event_id="evt-1",
        idempotency_key=envelope.idempotency_key,
        extractor_key="github_extractor",
        artifact_type="scm.pull_request",
        received_at=None,
    )
    extracted_artifact = SimpleNamespace(
        extractor_key="github_extractor",
        artifact_type="scm.pull_request",
        to_dict=lambda _envelope: {"artifact_id": "x"},
    )
    extractor = SimpleNamespace(extract=lambda _envelope: extracted_artifact)
    producer = SimpleNamespace(emit=AsyncMock())

    with (
        patch("brain_api.services.ingest_service.RawEventsRepository", return_value=mock_repo),
        patch("brain_api.services.ingest_service.resolve_extractor", return_value=extractor),
        patch(
            "brain_api.services.ingest_service.get_settings",
            return_value=SimpleNamespace(BRAIN_INGEST_TOPIC_RELAY_ENABLED=True),
        ),
        patch("brain_api.services.ingest_service.redpanda_producer", AsyncMock(return_value=producer)),
    ):
        ack = await ingest_envelope(
            session,
            envelope=envelope,
            verified_producer=SimpleNamespace(producer="backend"),
        )

    assert ack.status == "accepted"
    producer.emit.assert_awaited_once()
    emit_kwargs = producer.emit.await_args.kwargs
    assert emit_kwargs["topic"] == "raw.git"
    assert emit_kwargs["key"] == 7
    assert emit_kwargs["payload"]["kind"] == "pull_request.opened"
    assert emit_kwargs["payload"]["org_id"] == 7
    assert emit_kwargs["payload"]["repo"] == "acme/repo"
    assert emit_kwargs["payload"]["change_id"] == "chg_pr_1234567890abcdef1234"


@pytest.mark.asyncio
async def test_ingest_duplicate_does_not_relay() -> None:
    session = MagicMock()
    envelope = _envelope()
    existing = SimpleNamespace(
        event_id="evt-existing",
        idempotency_key=envelope.idempotency_key,
        extractor_key="github_extractor",
        artifact_type="scm.pull_request",
        received_at=datetime.now(UTC),
    )
    mock_repo = MagicMock()
    mock_repo.find_by_idempotency.return_value = existing

    with (
        patch("brain_api.services.ingest_service.RawEventsRepository", return_value=mock_repo),
        patch("brain_api.services.ingest_service.redpanda_producer", AsyncMock()) as mock_producer,
    ):
        ack = await ingest_envelope(
            session,
            envelope=envelope,
            verified_producer=SimpleNamespace(producer="backend"),
        )

    assert ack.status == "duplicate"
    mock_producer.assert_not_awaited()
