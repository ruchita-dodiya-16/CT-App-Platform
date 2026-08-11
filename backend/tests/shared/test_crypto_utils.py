"""Tests for shared.crypto_utils."""

import pytest

from shared.crypto_utils import decrypt_value, encrypt_value, generate_api_key, generate_fernet_key, generate_token


class TestFernetRoundtrip:
    def test_encrypt_decrypt(self):
        key = generate_fernet_key()
        plaintext = "super_secret_token_12345"
        encrypted = encrypt_value(plaintext, key)
        assert encrypted != plaintext
        assert decrypt_value(encrypted, key) == plaintext

    def test_wrong_key_fails(self):
        key1 = generate_fernet_key()
        key2 = generate_fernet_key()
        encrypted = encrypt_value("secret", key1)
        with pytest.raises(ValueError, match="Decryption failed"):
            decrypt_value(encrypted, key2)


class TestGenerateToken:
    def test_default_length(self):
        token = generate_token()
        assert len(token) > 20

    def test_custom_length(self):
        token = generate_token(16)
        assert len(token) > 10


class TestGenerateApiKey:
    def test_prefix(self):
        key = generate_api_key()
        assert key.startswith("ct_sk_")

    def test_custom_prefix(self):
        key = generate_api_key(prefix="test")
        assert key.startswith("test_")
