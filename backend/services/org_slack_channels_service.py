"""OrgSlackChannelService — channel allow/deny list (plan §4.6).

Used by the Slack plugin to decide whether to forward a Slack
message event to Brain. Designed to be cheap (in-process LRU
cached for 30 s) and fail-open if the DB hiccups.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from threading import RLock
from typing import Iterable, List, Optional

from sqlalchemy import select

from database.db import get_db_session
from database.models.org_slack_channels import OrgSlackChannel

logger = logging.getLogger(__name__)


# 30 s is short enough that admin UI changes feel snappy, but long
# enough to keep DB load near zero under steady webhook traffic.
_CACHE_TTL_SECONDS = 30.0


@dataclass(frozen=True)
class _CachedAcl:
    include: frozenset[str]
    exclude: frozenset[str]
    fetched_at: float


class OrgSlackChannelService:
    _cache: dict[int, _CachedAcl] = {}
    _lock = RLock()

    # ─── Resolution ────────────────────────────────────────────────────
    @classmethod
    def is_allowed(cls, *, org_id: int, channel_id: str) -> bool:
        """Return True when the channel may be ingested for ``org_id``.

        Semantics:

        * No rows → allow all (back-compat default).
        * One or more ``include`` rows → only those allowed.
        * One or more ``exclude`` rows → all allowed except those.
        * Both shapes present → ``include`` wins (more restrictive).
        """
        if not channel_id:
            return False
        acl = cls._load_cached(org_id)
        if acl is None:
            return True  # fail open
        if acl.include:
            return channel_id in acl.include
        if acl.exclude:
            return channel_id not in acl.exclude
        return True

    # ─── Admin API helpers ─────────────────────────────────────────────
    @classmethod
    def list_channels(cls, *, org_id: int) -> List[OrgSlackChannel]:
        with get_db_session() as session:
            stmt = (
                select(OrgSlackChannel)
                .where(OrgSlackChannel.org_id == org_id)
                .order_by(OrgSlackChannel.added_at.desc())
            )
            return list(session.scalars(stmt).all())

    @classmethod
    def upsert(
        cls,
        *,
        org_id: int,
        channel_id: str,
        channel_name: Optional[str],
        mode: str,
        added_by: Optional[int] = None,
    ) -> OrgSlackChannel:
        if mode not in ("include", "exclude"):
            raise ValueError(f"invalid mode: {mode!r}")
        with get_db_session() as session:
            existing = session.scalar(
                select(OrgSlackChannel).where(
                    OrgSlackChannel.org_id == org_id,
                    OrgSlackChannel.channel_id == channel_id,
                )
            )
            if existing:
                existing.channel_name = channel_name or existing.channel_name
                existing.mode = mode
                row = existing
            else:
                row = OrgSlackChannel(
                    org_id=org_id,
                    channel_id=channel_id,
                    channel_name=channel_name,
                    mode=mode,
                    added_by=added_by,
                )
                session.add(row)
            session.flush()
            cls._invalidate(org_id)
            return row

    @classmethod
    def remove(cls, *, org_id: int, channel_id: str) -> bool:
        with get_db_session() as session:
            row = session.scalar(
                select(OrgSlackChannel).where(
                    OrgSlackChannel.org_id == org_id,
                    OrgSlackChannel.channel_id == channel_id,
                )
            )
            if not row:
                return False
            session.delete(row)
            cls._invalidate(org_id)
            return True

    @classmethod
    def opted_in_channels(cls, *, org_id: int) -> List[str]:
        """Channels the backfill task should pull history for.

        Returns include-mode channel_ids only — exclude-mode rows are
        purely about *blocking* live events, not about gathering history.
        """
        acl = cls._load_cached(org_id)
        if acl is None:
            return []
        return sorted(acl.include)

    @classmethod
    def get_channel_access_claims(
        cls,
        *,
        org_id: int,
        user_id: int,
        org_role: str | None = None,
    ) -> dict[str, object]:
        """Return Brain AccessContext Slack channel scope claims.

        Owners/admins/managers get all channels. Include-mode ACLs become an
        allowlist. Exclude-only ACLs retain ``all`` because Brain receives only
        positive channel scopes and cannot safely represent "all except X".
        """
        del user_id  # Channel ACL is org-level today; keep signature future-proof.
        if (org_role or "").strip().lower() in {"owner", "admin", "manager"}:
            return {"channel_scopes": [], "channel_access_mode": "all"}
        acl = cls._load_cached(org_id)
        if acl is None:
            return {"channel_scopes": [], "channel_access_mode": "all"}
        if acl.include:
            return {
                "channel_scopes": sorted(acl.include),
                "channel_access_mode": "allowlist",
            }
        return {"channel_scopes": [], "channel_access_mode": "all"}

    # ─── internals ────────────────────────────────────────────────────
    @classmethod
    def _invalidate(cls, org_id: int) -> None:
        with cls._lock:
            cls._cache.pop(org_id, None)

    @classmethod
    def _load_cached(cls, org_id: int) -> Optional[_CachedAcl]:
        now = time.time()
        with cls._lock:
            entry = cls._cache.get(org_id)
            if entry and (now - entry.fetched_at) < _CACHE_TTL_SECONDS:
                return entry
        try:
            with get_db_session() as session:
                rows = session.scalars(
                    select(OrgSlackChannel).where(OrgSlackChannel.org_id == org_id)
                ).all()
        except Exception:
            logger.debug("org_slack_channels load failed", exc_info=True)
            return None
        include: set[str] = set()
        exclude: set[str] = set()
        for r in rows:
            if r.mode == "include":
                include.add(r.channel_id)
            elif r.mode == "exclude":
                exclude.add(r.channel_id)
        entry = _CachedAcl(
            include=frozenset(include),
            exclude=frozenset(exclude),
            fetched_at=now,
        )
        with cls._lock:
            cls._cache[org_id] = entry
        return entry

    @classmethod
    def _seed_cache_for_tests(
        cls,
        *,
        org_id: int,
        include: Iterable[str] = (),
        exclude: Iterable[str] = (),
    ) -> None:
        """Test-only helper to inject ACL state without hitting the DB."""
        with cls._lock:
            cls._cache[org_id] = _CachedAcl(
                include=frozenset(include),
                exclude=frozenset(exclude),
                fetched_at=time.time(),
            )


__all__ = ["OrgSlackChannelService"]
