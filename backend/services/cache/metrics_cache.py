"""Redis-backed metrics cache with configurable TTL and time-window keys.

Cache key strategy
------------------
All computed metric snapshots are keyed by:

    metrics:{org_id}:{start_date}:{end_date}:{category}

``start_date`` / ``end_date`` are ISO date strings (YYYY-MM-DD) so that calls
with slightly different clock times that map to the same logical day share the
same cache entry.  Full ISO-datetime precision is preserved internally but keys
are day-truncated for better hit rates.

Standard pre-warmed windows
----------------------------
A daily Celery task calls ``prewarm_standard_windows()`` which pre-computes
the four most-requested time spans for every active org so dashboards load
instantly without hitting Postgres:

    1d  →  ``METRICS_TTL_1D``   (default 2 h  — refreshed often; very fresh)
    7d  →  ``METRICS_TTL_7D``   (default 4 h)
    14d →  ``METRICS_TTL_14D``  (default 6 h)
    30d →  ``METRICS_TTL_30D``  (default 12 h)
    90d →  ``METRICS_TTL_90D``  (default 24 h — slow-changing long view)

All TTLs are configurable via environment variables so ops can tune them
without a code deploy.

Usage
-----
::

    # Read (API layer)
    cached = read_metrics(org_id, ps, pe, "engineering")
    if cached is not None:
        return cached

    data = compute_from_db(...)
    write_metrics(org_id, ps, pe, "engineering", data)
    return data

    # Invalidate after bulk data import
    invalidate_org(org_id)
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

_logger = logging.getLogger(__name__)

# ── TTL configuration (seconds) ──────────────────────────────────────────────
_TTL_MAP = {
    1: int(os.getenv("METRICS_TTL_1D", str(2 * 3600))),
    7: int(os.getenv("METRICS_TTL_7D", str(4 * 3600))),
    14: int(os.getenv("METRICS_TTL_14D", str(6 * 3600))),
    30: int(os.getenv("METRICS_TTL_30D", str(12 * 3600))),
    90: int(os.getenv("METRICS_TTL_90D", str(24 * 3600))),
}
_DEFAULT_TTL = int(os.getenv("METRICS_TTL_DEFAULT", str(3600)))  # 1 h

# Standard windows pre-warmed by the daily task
STANDARD_WINDOWS_DAYS: List[int] = [1, 7, 14, 30, 90]

# Key prefix — change to invalidate the entire cache across deployments
CACHE_VERSION = os.getenv("METRICS_CACHE_VERSION", "v1")


def _get_redis():
    from core.redis_pool import get_redis

    return get_redis()


# ── Key helpers ───────────────────────────────────────────────────────────────


def _to_date_str(dt: datetime) -> str:
    """Truncate to day-level in UTC for cache key stability."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d")


def _pick_ttl(ps: datetime, pe: datetime) -> int:
    """Choose TTL based on the approximate window length in days."""
    delta_days = max(1, int((pe - ps).total_seconds() / 86400))
    for days in sorted(_TTL_MAP):
        if delta_days <= days:
            return _TTL_MAP[days]
    return _TTL_MAP.get(90, _DEFAULT_TTL)


def cache_key(org_id: int, ps: datetime, pe: datetime, category: str) -> str:
    """Build a deterministic Redis key for a metric category + window."""
    return f"metrics:{CACHE_VERSION}:{org_id}:{_to_date_str(ps)}:{_to_date_str(pe)}:{category}"


def org_pattern(org_id: int) -> str:
    """Glob pattern matching all cache keys for an org (for invalidation)."""
    return f"metrics:{CACHE_VERSION}:{org_id}:*"


# ── Read / Write ──────────────────────────────────────────────────────────────


def read_metrics(
    org_id: int,
    ps: datetime,
    pe: datetime,
    category: str = "engineering",
) -> Optional[Dict[str, Any]]:
    """Return cached metric dict, or None on miss / Redis down."""
    try:
        r = _get_redis()
        raw = r.get(cache_key(org_id, ps, pe, category))
        if raw:
            _logger.debug(
                "metrics_cache: HIT org=%s cat=%s window=%s..%s",
                org_id,
                category,
                _to_date_str(ps),
                _to_date_str(pe),
            )
            return json.loads(raw)
    except Exception as exc:
        _logger.warning("metrics_cache: read failed, bypassing cache: %s", exc)
    return None


def write_metrics(
    org_id: int,
    ps: datetime,
    pe: datetime,
    category: str,
    data: Dict[str, Any],
    ttl: Optional[int] = None,
) -> None:
    """Serialize *data* and store it in Redis with an auto-selected TTL."""
    try:
        r = _get_redis()
        effective_ttl = ttl or _pick_ttl(ps, pe)
        r.setex(
            cache_key(org_id, ps, pe, category),
            effective_ttl,
            json.dumps(data, default=str),
        )
        _logger.debug(
            "metrics_cache: WRITE org=%s cat=%s ttl=%ss",
            org_id,
            category,
            effective_ttl,
        )
    except Exception as exc:
        _logger.warning("metrics_cache: write failed (non-fatal): %s", exc)


def write_all_categories(
    org_id: int,
    ps: datetime,
    pe: datetime,
    categories: Dict[str, Dict[str, Any]],
    ttl: Optional[int] = None,
) -> None:
    """Write multiple categories in a single pipeline for efficiency."""
    try:
        r = _get_redis()
        effective_ttl = ttl or _pick_ttl(ps, pe)
        pipe = r.pipeline()
        for category, data in categories.items():
            pipe.setex(
                cache_key(org_id, ps, pe, category),
                effective_ttl,
                json.dumps(data, default=str),
            )
        # Also write an "all" key with the full dict so /engineering can be
        # served with a single Redis GET
        pipe.setex(
            cache_key(org_id, ps, pe, "all"),
            effective_ttl,
            json.dumps(categories, default=str),
        )
        pipe.execute()
        _logger.info(
            "metrics_cache: wrote %s categories org=%s window=%s..%s ttl=%ss",
            len(categories),
            org_id,
            _to_date_str(ps),
            _to_date_str(pe),
            effective_ttl,
        )
    except Exception as exc:
        _logger.warning("metrics_cache: pipeline write failed (non-fatal): %s", exc)


def read_all_categories(
    org_id: int,
    ps: datetime,
    pe: datetime,
) -> Optional[Dict[str, Any]]:
    """Return the full categories dict from the 'all' composite key, or None."""
    try:
        r = _get_redis()
        raw = r.get(cache_key(org_id, ps, pe, "all"))
        if raw:
            _logger.debug(
                "metrics_cache: HIT(all) org=%s window=%s..%s",
                org_id,
                _to_date_str(ps),
                _to_date_str(pe),
            )
            return json.loads(raw)
    except Exception as exc:
        _logger.warning("metrics_cache: read_all failed, bypassing cache: %s", exc)
    return None


# ── Invalidation ──────────────────────────────────────────────────────────────


def invalidate_org(org_id: int) -> int:
    """Delete all cached metrics for an org.

    Returns the number of keys deleted.  Safe to call after bulk data imports
    or when a webhook signals new commits that would change the metrics.
    """
    deleted = 0
    try:
        r = _get_redis()
        pattern = org_pattern(org_id)
        cursor = 0
        while True:
            cursor, keys = r.scan(cursor, match=pattern, count=100)
            if keys:
                r.delete(*keys)
                deleted += len(keys)
            if cursor == 0:
                break
        _logger.info("metrics_cache: invalidated %s keys for org=%s", deleted, org_id)
    except Exception as exc:
        _logger.warning("metrics_cache: invalidate failed (non-fatal): %s", exc)
    return deleted


# ── Pre-warm helper (called by daily Celery task) ─────────────────────────────


def prewarm_standard_windows(db, org_id: int) -> Dict[str, int]:
    """Compute and cache all standard windows for *org_id*.

    Returns a dict of ``{window_days: snapshots_written}`` for logging.
    Designed to be called from a daily Celery beat task so dashboards always
    have warm cache entries when the business day starts.
    """
    from services.metrics.engineering_metrics import materialize_all

    now = datetime.now(timezone.utc)
    written: Dict[str, int] = {}

    for days in STANDARD_WINDOWS_DAYS:
        ps = now - timedelta(days=days)
        pe = now
        try:
            count = materialize_all(db, org_id, ps, pe)
            db.commit()
            written[str(days)] = count
            _logger.info(
                "metrics_cache: pre-warmed %sd window org=%s (%s snapshots)",
                days,
                org_id,
                count,
            )
        except Exception as exc:
            db.rollback()
            _logger.warning("metrics_cache: prewarm %sd org=%s failed: %s", days, org_id, exc)

    return written


# ── Observability ─────────────────────────────────────────────────────────────


def cache_info(org_id: int) -> Dict[str, Any]:
    """Return a summary of cached windows for *org_id* (for health endpoints)."""
    try:
        r = _get_redis()
        pattern = org_pattern(org_id)
        keys = []
        cursor = 0
        while True:
            cursor, batch = r.scan(cursor, match=pattern, count=100)
            keys.extend(batch)
            if cursor == 0:
                break

        entries = []
        if keys:
            pipe = r.pipeline()
            for k in keys:
                pipe.ttl(k)
            ttls = pipe.execute()
            for k, ttl in zip(keys, ttls):
                parts = k.split(":")
                entries.append(
                    {
                        "key": k,
                        "start": parts[3] if len(parts) > 3 else None,
                        "end": parts[4] if len(parts) > 4 else None,
                        "category": parts[5] if len(parts) > 5 else None,
                        "ttl_seconds": ttl,
                    }
                )

        return {"org_id": org_id, "cached_windows": len(entries), "entries": entries}
    except Exception as exc:
        return {"org_id": org_id, "error": str(exc)}
