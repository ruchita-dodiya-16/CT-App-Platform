"""
Opaque API key service — Redis-only, no DB.

Generates short keys like ct_sk_a1b2c3d4e5f6g7h8i9j0k1l2
and maps them to JWTs in Redis. If Redis loses the mapping,
the user simply re-authenticates.

Keys are stored as:  ct_apikey:<sha256(raw_key)> → JWT
TTL matches the JWT expiry so they expire together.
"""

import hashlib
import secrets

from core.redis_pool import get_redis

REDIS_PREFIX = "ct_apikey:"
KEY_PREFIX = "ct_sk_"
KEY_BYTES = 18  # 18 bytes → 24 base62-ish chars


def generate_api_key() -> str:
    """Generate a short opaque API key: ct_sk_<24 url-safe chars>."""
    return KEY_PREFIX + secrets.token_urlsafe(KEY_BYTES)


def _redis_key(raw_key: str) -> str:
    """Redis key derived from SHA-256 of the raw API key."""
    h = hashlib.sha256(raw_key.encode()).hexdigest()
    return REDIS_PREFIX + h


def is_api_key(token: str) -> bool:
    """Check if a bearer token is a CognitivTrust API key."""
    return token.startswith(KEY_PREFIX)


def store_api_key(raw_key: str, jwt_token: str, ttl_seconds: int) -> None:
    """Store the API key → JWT mapping in Redis with a TTL."""
    r = get_redis()
    r.setex(_redis_key(raw_key), ttl_seconds, jwt_token)


def resolve_api_key(raw_key: str) -> str | None:
    """Resolve an API key to its JWT. Returns None if expired/missing."""
    r = get_redis()
    return r.get(_redis_key(raw_key))


def revoke_api_key(raw_key: str) -> None:
    """Delete an API key from Redis (immediate revocation)."""
    r = get_redis()
    r.delete(_redis_key(raw_key))


def revoke_api_key_by_hash(token_hash: str) -> None:
    """Revoke an API key by its stored SHA-256 hash (no raw key needed).

    The DB stores token_hash = sha256(raw_key), which is the same value used
    to construct the Redis key, so we can revoke directly from the DB record.
    """
    r = get_redis()
    r.delete(REDIS_PREFIX + token_hash)
