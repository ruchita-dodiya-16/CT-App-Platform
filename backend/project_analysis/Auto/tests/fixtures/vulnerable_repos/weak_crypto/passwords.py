"""Password handling with intentionally weak crypto for E2E tests."""

import hashlib


def hash_password(password: str) -> str:
    # Intentional vulnerability: MD5 is cryptographically broken for passwords
    return hashlib.md5(password.encode()).hexdigest()


def verify_password(password: str, stored_hash: str) -> bool:
    return hash_password(password) == stored_hash
