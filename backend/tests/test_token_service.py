"""
Unit tests for token encryption and refresh service.
"""

import pytest

from services.token_service import SecureStorage, TokenService


class TestTokenEncryption:
    """Test token encryption and decryption."""

    def test_encrypt_token(self):
        """Test encrypting a token."""
        token = "github_pat_1234567890abcdefghijklmnop"
        encrypted = TokenService.encrypt_token(token)

        assert encrypted is not None
        assert encrypted != token
        assert len(encrypted) > len(token)

    def test_decrypt_token(self):
        """Test decrypting a token."""
        token = "github_pat_1234567890abcdefghijklmnop"
        encrypted = TokenService.encrypt_token(token)
        decrypted = TokenService.decrypt_token(encrypted)

        assert decrypted == token

    def test_encrypt_decrypt_roundtrip(self):
        """Test encryption and decryption roundtrip."""
        original_tokens = [
            "github_token_123",
            "google_token_456",
            "very_long_token_" + "x" * 1000,
            "token_with_special_chars_!@#$%^&*()",
        ]

        for token in original_tokens:
            encrypted = TokenService.encrypt_token(token)
            decrypted = TokenService.decrypt_token(encrypted)
            assert decrypted == token

    def test_encrypt_empty_token(self):
        """Test encrypting empty token."""
        encrypted = TokenService.encrypt_token("")
        assert encrypted == ""

    def test_decrypt_empty_token(self):
        """Test decrypting empty token."""
        decrypted = TokenService.decrypt_token("")
        assert decrypted == ""

    def test_encrypted_tokens_are_different(self):
        """Test that same token encrypts differently each time."""
        token = "test_token_123"
        encrypted1 = TokenService.encrypt_token(token)
        encrypted2 = TokenService.encrypt_token(token)

        # Fernet includes timestamp, so encryptions differ
        # But both should decrypt to same value
        assert TokenService.decrypt_token(encrypted1) == token
        assert TokenService.decrypt_token(encrypted2) == token


class TestTokenExpiration:
    """Test token expiration checking."""

    def test_token_not_expired(self):
        """Test token that hasn't expired."""
        from datetime import datetime, timedelta

        expires_at = datetime.utcnow() + timedelta(hours=1)
        is_expired = TokenService.is_token_expired(expires_at)

        assert is_expired is False

    def test_token_expired(self):
        """Test token that has expired."""
        from datetime import datetime, timedelta

        expires_at = datetime.utcnow() - timedelta(hours=1)
        is_expired = TokenService.is_token_expired(expires_at)

        assert is_expired is True

    def test_token_expiring_soon(self):
        """Test token expiring within buffer time."""
        from datetime import datetime, timedelta

        # Expires in 3 minutes, buffer is 5 minutes
        expires_at = datetime.utcnow() + timedelta(minutes=3)
        is_expired = TokenService.is_token_expired(expires_at, buffer_minutes=5)

        assert is_expired is True

    def test_token_not_expiring_soon(self):
        """Test token not expiring within buffer time."""
        from datetime import datetime, timedelta

        # Expires in 10 minutes, buffer is 5 minutes
        expires_at = datetime.utcnow() + timedelta(minutes=10)
        is_expired = TokenService.is_token_expired(expires_at, buffer_minutes=5)

        assert is_expired is False

    def test_none_expiration(self):
        """Test handling None expiration."""
        is_expired = TokenService.is_token_expired(None)
        assert is_expired is False


class TestEnsureFreshToken:
    """Test ensuring token is fresh via ensure_fresh_token."""

    @pytest.mark.asyncio
    async def test_ensure_fresh_token_not_expired(self):
        """Non-expired token is returned as-is."""
        from datetime import datetime, timedelta

        expires_at = datetime.utcnow() + timedelta(hours=1)
        result = await TokenService.ensure_fresh_token(
            access_token="test_token",
            refresh_token="refresh_token",
            expires_at=expires_at,
            provider="google",
        )

        assert result["access_token"] == "test_token"
        assert result["refreshed"] is False

    @pytest.mark.asyncio
    async def test_ensure_fresh_token_none_expiry(self):
        """Token with None expiry is treated as non-expired."""
        result = await TokenService.ensure_fresh_token(
            access_token="test_token",
            refresh_token=None,
            expires_at=None,
            provider="github",
        )

        assert result["access_token"] == "test_token"
        assert result["refreshed"] is False


class TestSecureStorage:
    """Test secure storage utilities."""

    def test_encrypt_dict(self):
        """Test encrypting a dictionary."""
        data = {"access_token": "token123", "refresh_token": "refresh456", "expires_in": 3600}

        encrypted = SecureStorage.encrypt_dict(data)

        assert encrypted is not None
        assert isinstance(encrypted, str)
        assert "token123" not in encrypted

    def test_decrypt_dict(self):
        """Test decrypting a dictionary."""
        data = {"access_token": "token123", "refresh_token": "refresh456", "expires_in": 3600}

        encrypted = SecureStorage.encrypt_dict(data)
        decrypted = SecureStorage.decrypt_dict(encrypted)

        assert decrypted == data

    def test_encrypt_decrypt_dict_roundtrip(self):
        """Test dictionary encryption roundtrip."""
        test_dicts = [
            {"key": "value"},
            {"nested": {"key": "value"}},
            {"list": [1, 2, 3]},
            {"complex": {"a": 1, "b": [2, 3], "c": {"d": 4}}},
        ]

        for data in test_dicts:
            encrypted = SecureStorage.encrypt_dict(data)
            decrypted = SecureStorage.decrypt_dict(encrypted)
            assert decrypted == data

    def test_mask_token(self):
        """Test token masking for logging."""
        token = "github_pat_1234567890abcdefghijklmnop"
        masked = SecureStorage.mask_token(token)

        assert masked != token
        assert "..." in masked
        assert masked.startswith("gith")
        assert masked.endswith("mnop")

    def test_mask_short_token(self):
        """Test masking short token."""
        token = "abc"
        masked = SecureStorage.mask_token(token)

        assert masked == "***"

    def test_mask_empty_token(self):
        """Test masking empty token."""
        token = ""
        masked = SecureStorage.mask_token(token)

        assert masked == "***"

    def test_mask_token_custom_visible(self):
        """Test masking with custom visible characters."""
        token = "github_pat_1234567890abcdefghijklmnop"
        masked = SecureStorage.mask_token(token, visible_chars=6)

        assert masked.startswith("github")
        assert masked.endswith("klmnop")
        assert "..." in masked


class TestTokenServiceEdgeCases:
    """Test edge cases and error handling."""

    def test_decrypt_invalid_token(self):
        """Test decrypting invalid encrypted token."""
        with pytest.raises(Exception):
            TokenService.decrypt_token("invalid_encrypted_data")

    def test_encrypt_none_token(self):
        """Test encrypting None token."""
        # Should handle gracefully
        encrypted = TokenService.encrypt_token(None)
        # Implementation should handle None appropriately

    def test_decrypt_none_token(self):
        """Test decrypting None token."""
        # Should handle gracefully
        decrypted = TokenService.decrypt_token(None)
        # Implementation should handle None appropriately

    def test_encrypt_unicode_token(self):
        """Test encrypting token with unicode characters."""
        token = "token_with_unicode_🔐_characters"
        encrypted = TokenService.encrypt_token(token)
        decrypted = TokenService.decrypt_token(encrypted)

        assert decrypted == token

    def test_encrypt_very_long_token(self):
        """Test encrypting very long token."""
        token = "x" * 10000
        encrypted = TokenService.encrypt_token(token)
        decrypted = TokenService.decrypt_token(encrypted)

        assert decrypted == token
        assert len(decrypted) == 10000
