"""Forge appSystemToken in-memory cache with TTL.

The Forge platform passes a short-lived ``appSystemToken`` in the
``x-forge-oauth-system`` HTTP header on every inbound webhook call.  This
token is the bot identity credential — it must NEVER be persisted to the
database.

This manager caches the most-recent token per installation so that outbound
API calls (create issue, fetch page, …) can retrieve a token without
waiting for the next inbound webhook.  The hourly heartbeat trigger in
manifest.yml keeps the cache warm.

Security guarantees:
- Tokens are stored in-process memory only (never Redis, never DB).
- Tokens are evicted after ``_DEFAULT_TTL_SECONDS`` (55 minutes by default).
- ``store_token`` normalises expiry: Forge tokens typically last 1 hour.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)

_DEFAULT_TTL_SECONDS = 55 * 60  # 55 min (Forge tokens last ~1 h)


@dataclass
class _CachedToken:
    token: str
    expires_at: float  # Unix timestamp


class ForgeTokenManager:
    """Thread-safe in-memory cache for Forge appSystemTokens.

    Keyed by ``installation_id`` (the Forge app installation ARI).

    Usage::

        mgr = ForgeTokenManager()
        mgr.store_token(installation_id, token, expires_in=3600)
        token = mgr.get_token(installation_id)
    """

    def __init__(self) -> None:
        self._cache: dict[str, _CachedToken] = {}
        self._lock = Lock()

    def store_token(
        self,
        installation_id: str,
        token: str,
        expires_in: int = _DEFAULT_TTL_SECONDS,
    ) -> None:
        """Cache an appSystemToken for the given installation.

        Args:
            installation_id: Forge installation ARI.
            token: The ``x-forge-oauth-system`` header value.
            expires_in: Token lifetime in seconds (default 55 min).
        """
        expires_at = time.monotonic() + expires_in
        with self._lock:
            self._cache[installation_id] = _CachedToken(token=token, expires_at=expires_at)

    def get_token(self, installation_id: str) -> Optional[str]:
        """Return a valid cached token, or ``None`` if absent / expired."""
        with self._lock:
            entry = self._cache.get(installation_id)
            if entry is None:
                return None
            if time.monotonic() >= entry.expires_at:
                del self._cache[installation_id]
                logger.debug("forge_token_expired installation_id=%s", installation_id)
                return None
            return entry.token

    def evict(self, installation_id: str) -> None:
        """Remove the cached token for an installation (e.g. on disconnect)."""
        with self._lock:
            self._cache.pop(installation_id, None)

    def purge_expired(self) -> int:
        """Remove all expired entries; returns count of removed entries."""
        now = time.monotonic()
        with self._lock:
            expired = [k for k, v in self._cache.items() if now >= v.expires_at]
            for k in expired:
                del self._cache[k]
        return len(expired)

    @property
    def cached_count(self) -> int:
        """Number of installations with a cached (possibly expired) token."""
        with self._lock:
            return len(self._cache)
