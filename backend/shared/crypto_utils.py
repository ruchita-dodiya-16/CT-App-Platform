"""Fernet encrypt/decrypt and secure token generation."""

from __future__ import annotations

import logging
import secrets

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)


def generate_fernet_key() -> str:
    """Generate a new Fernet key (URL-safe base64)."""
    return Fernet.generate_key().decode()


def encrypt_value(plaintext: str, key: str) -> str:
    """Encrypt *plaintext* with the given Fernet *key*.

    Returns the ciphertext as a UTF-8 string.
    """
    f = Fernet(key.encode() if isinstance(key, str) else key)
    return f.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_value(ciphertext: str, key: str) -> str:
    """Decrypt *ciphertext* with the given Fernet *key*.

    Raises ``ValueError`` on invalid token or key.
    """
    try:
        f = Fernet(key.encode() if isinstance(key, str) else key)
        return f.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Decryption failed — invalid token or key") from exc


def generate_token(length: int = 32) -> str:
    """Generate a URL-safe random token."""
    return secrets.token_urlsafe(length)


def generate_api_key(prefix: str = "ct_sk") -> str:
    """Generate a prefixed API key."""
    return f"{prefix}_{secrets.token_urlsafe(32)}"
