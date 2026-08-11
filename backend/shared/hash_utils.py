"""SHA-256, HMAC, and deterministic hashing utilities."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any


def sha256(data: str | bytes) -> str:
    """Return the hex SHA-256 digest of *data*."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hmac_sha256(key: str | bytes, message: str | bytes) -> str:
    """Return the hex HMAC-SHA256 of *message* using *key*."""
    if isinstance(key, str):
        key = key.encode("utf-8")
    if isinstance(message, str):
        message = message.encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_hmac(key: str | bytes, message: str | bytes, expected: str) -> bool:
    """Constant-time comparison of an HMAC-SHA256 signature."""
    computed = hmac_sha256(key, message)
    return hmac.compare_digest(computed, expected)


def deterministic_hash(obj: Any) -> str:
    """Produce a stable SHA-256 hash from a JSON-serialisable object."""
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(canonical)
