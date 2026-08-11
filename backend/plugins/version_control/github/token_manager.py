"""GitHub App token lifecycle manager.

Internal module for the GitHub plugin only. No other plugin or platform
service should import this directly.

Responsibilities:
- Generate short-lived App JWTs (RS256, 8-min TTL)
- Exchange JWTs for per-installation access tokens via GitHub API
- Cache tokens in Redis per installation_id with TTL
- Proactively refresh before expiry using distributed locking
- Verify incoming webhook HMAC-SHA256 signatures
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import httpx
import jwt as pyjwt

logger = logging.getLogger(__name__)

_GITHUB_API_BASE = "https://api.github.com"

_CACHE_KEY = "github:install_token:{installation_id}"
_LOCK_KEY = "github:token_lock:{installation_id}"
_EXPIRY_KEY = "github:install_token_expiry:{installation_id}"


class GitHubAppTokenError(Exception):
    """Raised when a GitHub App token cannot be obtained."""


class GitHubAppTokenManager:
    """Internal token lifecycle for GitHub App installations.

    Generates App JWTs, exchanges them for installation access tokens,
    caches in Redis, handles proactive refresh and distributed locking.

    Usage (inside GitHubPlugin only)::

        manager = GitHubAppTokenManager(
            redis_client=redis_client,
            app_id=settings.GH_APP_ID,
            private_key=_decode_private_key(settings.GH_APP_PRIVATE_KEY),
            webhook_secret=settings.GH_APP_WEBHOOK_SECRET,
        )
        token = await manager.get_installation_token(installation_id)
    """

    INSTALL_TOKEN_TTL = 3600  # GitHub grants exactly 1 hour
    REFRESH_BUFFER_SECONDS = 300  # Refresh 5 min before expiry
    JWT_TTL_SECONDS = 480  # 8 min (GitHub max is 10 min)
    LOCK_TTL_SECONDS = 30
    LOCK_RETRY_WAIT = 0.5  # seconds between lock-acquire retries
    LOCK_MAX_RETRIES = 10

    def __init__(
        self,
        redis_client,
        app_id: str,
        private_key: bytes,
        webhook_secret: str,
    ) -> None:
        self._redis = redis_client
        self._app_id = app_id
        self._private_key = private_key
        self._webhook_secret = webhook_secret

    # ── JWT generation ────────────────────────────────────────────────

    def generate_jwt(self) -> str:
        """Generate a short-lived App JWT signed with RS256.

        Claims:
          iss = App ID (GitHub uses client ID string)
          iat = now - 60 s  (clock-drift protection)
          exp = now + 8 min
          alg = RS256
        """
        now = int(time.time())
        payload = {
            "iat": now - 60,
            "exp": now + self.JWT_TTL_SECONDS,
            "iss": self._app_id,
        }
        try:
            token: str = pyjwt.encode(
                payload,
                self._private_key,
                algorithm="RS256",
            )
            return token
        except Exception as exc:
            raise GitHubAppTokenError(f"Failed to generate GitHub App JWT: {exc}") from exc

    # ── Installation token ────────────────────────────────────────────

    async def get_installation_token(self, installation_id: int) -> str:
        """Cache-first installation token with distributed-lock refresh.

        Algorithm:
        1. Redis GET token from cache.
        2. If present and TTL > REFRESH_BUFFER_SECONDS -> return cached.
        3. Acquire distributed lock (30-s TTL).
        4. Double-check cache (another worker may have refreshed).
        5. generate_jwt() -> POST /app/installations/{id}/access_tokens.
        6. Cache result with TTL = (expires_at - now - 60 s).
        7. Release lock, return token.
        """
        cache_key = _CACHE_KEY.format(installation_id=installation_id)
        expiry_key = _EXPIRY_KEY.format(installation_id=installation_id)

        # Fast path: cached token with enough remaining TTL
        cached = self._redis.get(cache_key)
        if cached:
            remaining = self._redis.ttl(cache_key)
            if remaining is not None and remaining > self.REFRESH_BUFFER_SECONDS:
                return cached if isinstance(cached, str) else cached.decode()

        lock_key = _LOCK_KEY.format(installation_id=installation_id)
        acquired = False
        try:
            # Attempt to acquire lock
            for _ in range(self.LOCK_MAX_RETRIES):
                acquired = bool(self._redis.set(lock_key, "1", nx=True, ex=self.LOCK_TTL_SECONDS))
                if acquired:
                    break
                import asyncio

                await asyncio.sleep(self.LOCK_RETRY_WAIT)

            # Double-check cache after acquiring lock
            cached = self._redis.get(cache_key)
            if cached:
                remaining = self._redis.ttl(cache_key)
                if remaining is not None and remaining > self.REFRESH_BUFFER_SECONDS:
                    return cached if isinstance(cached, str) else cached.decode()

            # Fetch fresh token from GitHub
            token, expires_at = await self._fetch_installation_token(installation_id)

            # Cache with TTL derived from expiry (minus 60 s safety buffer)
            now_ts = int(time.time())
            if isinstance(expires_at, datetime):
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                expire_ts = int(expires_at.timestamp())
            else:
                expire_ts = now_ts + self.INSTALL_TOKEN_TTL
            ttl = max(expire_ts - now_ts - 60, 60)

            self._redis.set(cache_key, token, ex=ttl)
            self._redis.set(expiry_key, str(expire_ts), ex=ttl)

            return token

        except GitHubAppTokenError:
            raise
        except Exception as exc:
            raise GitHubAppTokenError(f"Error acquiring installation token for {installation_id}: {exc}") from exc
        finally:
            if acquired:
                self._redis.delete(lock_key)

    async def _fetch_installation_token(self, installation_id: int) -> tuple[str, datetime]:
        """POST to GitHub and return (token, expires_at)."""
        app_jwt = self.generate_jwt()
        url = f"{_GITHUB_API_BASE}/app/installations/{installation_id}/access_tokens"
        headers = {
            "Authorization": f"Bearer {app_jwt}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(url, headers=headers)

        if response.status_code == 401:
            raise GitHubAppTokenError(
                f"GitHub App authentication failed for installation "
                f"{installation_id} (401). Check GH_APP_PRIVATE_KEY and "
                f"GH_APP_ID."
            )
        if response.status_code == 404:
            raise GitHubAppTokenError(
                f"Installation {installation_id} not found on GitHub (404). The App may have been uninstalled."
            )
        if response.status_code not in (200, 201):
            raise GitHubAppTokenError(
                f"GitHub returned HTTP {response.status_code} for installation {installation_id}: {response.text[:300]}"
            )

        data = response.json()
        token: str = data["token"]
        raw_expiry: str = data.get("expires_at", "")
        try:
            expires_at = datetime.fromisoformat(raw_expiry.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            expires_at = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            from datetime import timedelta

            expires_at = expires_at + timedelta(seconds=self.INSTALL_TOKEN_TTL)

        logger.info(
            "Fetched fresh installation token for installation_id=%s expires_at=%s",
            installation_id,
            expires_at.isoformat(),
        )
        return token, expires_at

    # ── Cache management ──────────────────────────────────────────────

    async def invalidate(self, installation_id: int) -> None:
        """Force-evict the cached token (e.g. on permission change or suspension)."""
        cache_key = _CACHE_KEY.format(installation_id=installation_id)
        expiry_key = _EXPIRY_KEY.format(installation_id=installation_id)
        lock_key = _LOCK_KEY.format(installation_id=installation_id)
        self._redis.delete(cache_key, expiry_key, lock_key)
        logger.info("Invalidated cached token for installation_id=%s", installation_id)

    def get_cached_expiry(self, installation_id: int) -> Optional[datetime]:
        """Return the cached token expiry timestamp, or None if not cached."""
        expiry_key = _EXPIRY_KEY.format(installation_id=installation_id)
        raw = self._redis.get(expiry_key)
        if not raw:
            return None
        try:
            ts = int(raw if isinstance(raw, (int, float)) else raw.decode())
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, AttributeError):
            return None

    # ── Webhook signature verification ────────────────────────────────

    def verify_webhook_signature(self, body: bytes, signature: str) -> tuple[bool, str]:
        """Verify ``X-Hub-Signature-256`` HMAC-SHA256 header.

        Returns ``(ok, reason)`` where *reason* is one of:
        ``ok``, ``secret_not_set``, ``no_header``, ``bad_format``, ``hmac_mismatch``.

        Never raises — the caller converts a False result to HTTP 401.
        """
        if not self._webhook_secret:
            logger.warning("GH_APP_WEBHOOK_SECRET is not set; rejecting all webhooks.")
            return False, "secret_not_set"
        if not signature:
            logger.warning("Webhook received without X-Hub-Signature-256 header.")
            return False, "no_header"
        if not signature.startswith("sha256="):
            logger.warning(
                "Unexpected webhook signature format: %s",
                signature[:20],
            )
            return False, "bad_format"

        expected = hmac.new(
            self._webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
        provided = signature[len("sha256=") :]
        if hmac.compare_digest(expected, provided):
            return True, "ok"
        return False, "hmac_mismatch"


# ── Module-level helper ───────────────────────────────────────────────────────


def decode_private_key(raw: str) -> bytes:
    """Decode a GitHub App private key from env.

    Accepts two formats:
    1. Base64-encoded PEM (recommended for env vars — no newlines)::

        base64 -w 0 private-key.pem

    2. Raw PEM string with literal ``\\n`` escaped newlines (less common).

    Returns the raw PEM bytes.
    """
    if not raw:
        raise GitHubAppTokenError("GH_APP_PRIVATE_KEY is empty. Set it to a base64-encoded PEM private key.")

    stripped = raw.strip()

    # Already a PEM block
    if stripped.startswith("-----BEGIN"):
        return stripped.replace("\\n", "\n").encode("utf-8")

    # Try base64 decode
    try:
        decoded = base64.b64decode(stripped)
        if decoded.startswith(b"-----BEGIN"):
            return decoded
    except Exception:
        pass

    # Fallback: treat as literal (may have escaped newlines)
    return stripped.replace("\\n", "\n").encode("utf-8")
