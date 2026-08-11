"""
Encryption utilities for sensitive data storage.

This module provides encryption/decryption functions for sensitive fields
like API keys, tokens, and passwords stored in the database.
"""

import logging
import os

from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)

# Load encryption key from environment
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
if not ENCRYPTION_KEY:
    logger.warning("ENCRYPTION_KEY not set. Encryption will fail. Set ENCRYPTION_KEY environment variable.")
    _fernet = None
else:
    try:
        _fernet = Fernet(ENCRYPTION_KEY.encode())
    except Exception as e:
        logger.error(f"Failed to initialize encryption: {e}")
        _fernet = None


def encrypt_value(value: str) -> str:
    """
    Encrypt a string value.

    Args:
        value: String value to encrypt

    Returns:
        Encrypted string (base64 encoded)
    """
    if not value:
        return value

    if not _fernet:
        logger.warning("Encryption not available, storing value as-is")
        return value

    try:
        encrypted = _fernet.encrypt(value.encode())
        return encrypted.decode()
    except Exception as e:
        logger.error(f"Encryption failed: {e}")
        raise ValueError(f"Failed to encrypt value: {e}")


def decrypt_value(encrypted_value: str) -> str:
    """
    Decrypt a string value.

    Args:
        encrypted_value: Encrypted string (base64 encoded)

    Returns:
        Decrypted string
    """
    if not encrypted_value:
        return encrypted_value

    if not _fernet:
        logger.warning("Decryption not available, returning value as-is")
        return encrypted_value

    try:
        decrypted = _fernet.decrypt(encrypted_value.encode())
        return decrypted.decode()
    except Exception as e:
        logger.error(f"Decryption failed: {e}")
        raise ValueError(f"Failed to decrypt value: {e}")


def try_decrypt_value(value: str) -> str:
    """Attempt to decrypt a value, returning it unchanged if decryption fails.

    Safe to call on both encrypted and plaintext values. Used during the
    transition period when the DB may hold a mix of plaintext and Fernet-
    encrypted tokens.

    Args:
        value: String that may or may not be Fernet-encrypted.

    Returns:
        Decrypted string if decryptable, original value otherwise.
    """
    if not value or not _fernet:
        return value
    try:
        return _fernet.decrypt(value.encode()).decode()
    except Exception:
        return value


def is_encrypted(value: str) -> bool:
    """Return True if the value looks like a valid Fernet-encrypted token."""
    if not value or not _fernet:
        return False
    try:
        _fernet.decrypt(value.encode())
        return True
    except Exception:
        return False
