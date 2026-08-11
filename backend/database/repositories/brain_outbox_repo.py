"""Brain outbox delivery ledger — transactional-outbox pattern for backend → brain."""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import and_, or_
from sqlalchemy.exc import OperationalError as SAOperationalError
from sqlalchemy.orm import Session

from database.models.integration_models import BrainOutboxEvent

_logger = logging.getLogger(__name__)


class BrainOutboxRepository:
    def __init__(self, session: Session):
        self._session = session

    def find_by_idempotency(self, org_id: int, idempotency_key: str) -> BrainOutboxEvent | None:
        return (
            self._session.query(BrainOutboxEvent)
            .filter(
                BrainOutboxEvent.org_id == org_id,
                BrainOutboxEvent.idempotency_key == idempotency_key,
            )
            .first()
        )

    def add(self, row: BrainOutboxEvent) -> BrainOutboxEvent:
        self._session.add(row)
        return row

    def get_by_id(self, outbox_id: int) -> BrainOutboxEvent | None:
        return self._session.get(BrainOutboxEvent, outbox_id)

    def list_due_ids(self, *, now: datetime, stale_before: datetime, batch_size: int) -> list[int]:
        try:
            rows = (
                self._session.query(BrainOutboxEvent.id)
                .filter(
                    or_(
                        and_(
                            BrainOutboxEvent.status.in_(("pending", "retrying")),
                            or_(
                                BrainOutboxEvent.next_attempt_at.is_(None),
                                BrainOutboxEvent.next_attempt_at <= now,
                            ),
                        ),
                        and_(
                            BrainOutboxEvent.status == "dispatching",
                            BrainOutboxEvent.last_attempt_at.is_not(None),
                            BrainOutboxEvent.last_attempt_at <= stale_before,
                        ),
                    )
                )
                .order_by(BrainOutboxEvent.created_at.asc())
                .limit(batch_size)
                .all()
            )
        except SAOperationalError as exc:
            # DuplicatePreparedStatement or stale connection — the beat task
            # runs every few seconds so the next cycle will succeed (CT-DEV-8G).
            _logger.warning("list_due_ids: transient DB error, skipping cycle: %s", exc)
            return []
        return [row[0] for row in rows]

    def list_filtered(
        self,
        *,
        status: str | None = None,
        org_id: int | None = None,
        source: str | None = None,
        category: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[BrainOutboxEvent], int]:
        query = self._session.query(BrainOutboxEvent)
        if status:
            query = query.filter(BrainOutboxEvent.status == status)
        if org_id is not None:
            query = query.filter(BrainOutboxEvent.org_id == org_id)
        if source:
            query = query.filter(BrainOutboxEvent.source == source)
        if category:
            query = query.filter(BrainOutboxEvent.category == category)
        total = query.count()
        rows = query.order_by(BrainOutboxEvent.created_at.desc()).offset(offset).limit(limit).all()
        return rows, total

    def delete_delivered_before(self, cutoff: datetime, *, batch_limit: int) -> int:
        ids = [
            row[0]
            for row in self._session.query(BrainOutboxEvent.id)
            .filter(
                BrainOutboxEvent.status == "delivered",
                BrainOutboxEvent.delivered_at.is_not(None),
                BrainOutboxEvent.delivered_at <= cutoff,
            )
            .limit(batch_limit)
            .all()
        ]
        if not ids:
            return 0
        return (
            self._session.query(BrainOutboxEvent)
            .filter(BrainOutboxEvent.id.in_(ids))
            .delete(synchronize_session="fetch")
        )

    def delete_dead_lettered_before(self, cutoff: datetime, *, batch_limit: int) -> int:
        ids = [
            row[0]
            for row in self._session.query(BrainOutboxEvent.id)
            .filter(
                BrainOutboxEvent.status == "dead_lettered",
                BrainOutboxEvent.dead_lettered_at.is_not(None),
                BrainOutboxEvent.dead_lettered_at <= cutoff,
            )
            .limit(batch_limit)
            .all()
        ]
        if not ids:
            return 0
        return (
            self._session.query(BrainOutboxEvent)
            .filter(BrainOutboxEvent.id.in_(ids))
            .delete(synchronize_session="fetch")
        )
