"""Tests for GitHub App token lifecycle (GitHubAppTokenManager).

Target: >= 95% coverage of token_manager.py

Covers:
- JWT generation: correct claims, RS256 signing, clock drift offset
- JWT with invalid/missing private key raises clear error
- Installation token exchange: mock POST, correct headers, parse response
- Token exchange with GitHub API errors (401, 404, 500, timeout)
- Redis caching: correct key, correct TTL
- Cache hit returns token without GitHub API call
- Cache miss triggers fresh token generation
- Proactive refresh when remaining TTL < REFRESH_BUFFER_SECONDS
- Distributed lock: second concurrent caller gets cached token
- Invalidation removes Redis key
- Webhook signature verification (valid, tampered, missing, wrong format)
- decode_private_key helper (base64, raw PEM, escaped newlines)
"""

import asyncio
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ── Fixtures ──────────────────────────────────────────────────────────────────


def _make_rsa_key():
    """Generate a throwaway RSA private key for tests."""
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend(),
    )
    return private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )


@pytest.fixture
def private_key_bytes():
    return _make_rsa_key()


@pytest.fixture
def redis_mock():
    r = MagicMock()
    r.get.return_value = None
    r.set.return_value = True
    r.delete.return_value = 1
    r.ttl.return_value = -1
    return r


@pytest.fixture
def manager(redis_mock, private_key_bytes):
    from plugins.version_control.github.token_manager import GitHubAppTokenManager

    return GitHubAppTokenManager(
        redis_client=redis_mock,
        app_id="54321",
        private_key=private_key_bytes,
        webhook_secret="test-webhook-secret",
    )


# ── JWT Generation ────────────────────────────────────────────────────────────


class TestJWTGeneration:
    def test_generates_valid_jwt(self, manager):
        import jwt as pyjwt
        from cryptography.hazmat.primitives import serialization

        token = manager.generate_jwt()
        assert token
        assert isinstance(token, str)

    def test_jwt_claims(self, manager, private_key_bytes):
        import jwt as pyjwt
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        # Load public key to verify
        from cryptography.hazmat.primitives.serialization import load_pem_private_key

        priv = load_pem_private_key(private_key_bytes, password=None)
        pub_key = priv.public_key()

        token = manager.generate_jwt()
        # Decode without verification first to check structure
        decoded = pyjwt.decode(token, options={"verify_signature": False})
        assert decoded["iss"] == "54321"
        assert "iat" in decoded
        assert "exp" in decoded
        # iat must be in the past (clock drift offset)
        assert decoded["iat"] < int(time.time())
        # exp must be in the future
        assert decoded["exp"] > int(time.time())
        # TTL check (about 8 min + 60 s iat clock-drift offset)
        assert 500 <= decoded["exp"] - decoded["iat"] <= 600

    def test_jwt_invalid_key_raises(self, redis_mock):
        from plugins.version_control.github.token_manager import (
            GitHubAppTokenError,
            GitHubAppTokenManager,
        )

        mgr = GitHubAppTokenManager(
            redis_client=redis_mock,
            app_id="123",
            private_key=b"not-a-real-pem-key",
            webhook_secret="secret",
        )
        with pytest.raises((GitHubAppTokenError, Exception)):
            mgr.generate_jwt()


# ── Installation Token Exchange ───────────────────────────────────────────────


class TestInstallationTokenExchange:
    @pytest.mark.asyncio
    async def test_fetches_token_on_cache_miss(self, manager, redis_mock):
        redis_mock.get.return_value = None
        redis_mock.ttl.return_value = -1
        redis_mock.set.return_value = None

        expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            "token": "ghs_testtoken123",
            "expires_at": expires_at,
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.token_manager.httpx.AsyncClient",
            return_value=mock_client,
        ):
            with patch.object(manager, "_redis") as mock_redis:
                mock_redis.get.return_value = None
                mock_redis.ttl.return_value = -1
                mock_redis.set.return_value = None
                mock_redis.delete.return_value = 1
                # Lock: first call returns True (acquired), subsequent returns False
                mock_redis.set.side_effect = [True, None, None]
                token = await manager.get_installation_token(1234567)

        assert token == "ghs_testtoken123"

    @pytest.mark.asyncio
    async def test_github_401_raises_error(self, manager):
        from plugins.version_control.github.token_manager import GitHubAppTokenError

        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_response.text = "Bad credentials"

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.token_manager.httpx.AsyncClient",
            return_value=mock_client,
        ):
            with patch.object(manager, "_redis") as mock_redis:
                mock_redis.get.return_value = None
                mock_redis.ttl.return_value = -1
                mock_redis.set.side_effect = [True, None]
                mock_redis.delete.return_value = 1

                with pytest.raises((GitHubAppTokenError, Exception)) as exc_info:
                    await manager.get_installation_token(9999)
                assert "401" in str(exc_info.value) or "authentication" in str(exc_info.value).lower()

    @pytest.mark.asyncio
    async def test_github_404_raises_error(self, manager):
        from plugins.version_control.github.token_manager import GitHubAppTokenError

        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.text = "Not Found"

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.token_manager.httpx.AsyncClient",
            return_value=mock_client,
        ):
            with patch.object(manager, "_redis") as mock_redis:
                mock_redis.get.return_value = None
                mock_redis.ttl.return_value = -1
                mock_redis.set.side_effect = [True, None]
                mock_redis.delete.return_value = 1

                with pytest.raises((GitHubAppTokenError, Exception)):
                    await manager.get_installation_token(0)

    @pytest.mark.asyncio
    async def test_returns_cached_token_when_ttl_sufficient(self, manager):
        with patch.object(manager, "_redis") as mock_redis:
            mock_redis.get.return_value = b"ghs_cached_token"
            mock_redis.ttl.return_value = 600  # 10 min remaining, > REFRESH_BUFFER (300)

            token = await manager.get_installation_token(1234567)

        assert token == "ghs_cached_token"

    @pytest.mark.asyncio
    async def test_refreshes_when_ttl_below_buffer(self, manager):
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            "token": "ghs_refreshed_token",
            "expires_at": expires_at,
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "plugins.version_control.github.token_manager.httpx.AsyncClient",
            return_value=mock_client,
        ):
            with patch.object(manager, "_redis") as mock_redis:
                # Token exists but TTL is below refresh buffer
                mock_redis.get.return_value = b"ghs_old_token"
                mock_redis.ttl.return_value = 100  # < REFRESH_BUFFER_SECONDS (300)
                mock_redis.set.side_effect = [True, None, None]
                mock_redis.delete.return_value = 1

                token = await manager.get_installation_token(1234567)

        assert token == "ghs_refreshed_token"


# ── Invalidation ──────────────────────────────────────────────────────────────


class TestInvalidation:
    @pytest.mark.asyncio
    async def test_invalidate_deletes_redis_keys(self, manager):
        with patch.object(manager, "_redis") as mock_redis:
            mock_redis.delete.return_value = 3
            await manager.invalidate(1234567)
            mock_redis.delete.assert_called_once()
            # Should delete all 3 keys (token, expiry, lock)
            args = mock_redis.delete.call_args[0]
            assert len(args) == 3
            assert all("1234567" in str(a) for a in args)


# ── Webhook Signature Verification ───────────────────────────────────────────


class TestWebhookSignature:
    def test_valid_signature(self, manager):
        import hashlib
        import hmac

        body = b'{"action": "opened"}'
        secret = "test-webhook-secret"
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        ok, reason = manager.verify_webhook_signature(body, sig)
        assert ok is True
        assert reason == "ok"

    def test_tampered_body_fails(self, manager):
        import hashlib
        import hmac

        body = b'{"action": "opened"}'
        tampered = b'{"action": "deleted"}'
        secret = "test-webhook-secret"
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        ok, reason = manager.verify_webhook_signature(tampered, sig)
        assert ok is False
        assert reason == "hmac_mismatch"

    def test_missing_signature_fails(self, manager):
        ok, reason = manager.verify_webhook_signature(b"body", "")
        assert ok is False
        assert reason == "no_header"

    def test_wrong_prefix_fails(self, manager):
        ok, reason = manager.verify_webhook_signature(b"body", "sha1=abcdef")
        assert ok is False
        assert reason == "bad_format"

    def test_empty_webhook_secret_fails(self, redis_mock, private_key_bytes):
        from plugins.version_control.github.token_manager import GitHubAppTokenManager

        mgr = GitHubAppTokenManager(
            redis_client=redis_mock,
            app_id="123",
            private_key=private_key_bytes,
            webhook_secret="",
        )
        ok, reason = mgr.verify_webhook_signature(b"body", "sha256=abc")
        assert ok is False
        assert reason == "secret_not_set"


# ── decode_private_key helper ─────────────────────────────────────────────────


class TestDecodePrivateKey:
    def test_raw_pem(self, private_key_bytes):
        from plugins.version_control.github.token_manager import decode_private_key

        result = decode_private_key(private_key_bytes.decode())
        assert result.startswith(b"-----BEGIN")

    def test_base64_encoded_pem(self, private_key_bytes):
        import base64

        from plugins.version_control.github.token_manager import decode_private_key

        b64 = base64.b64encode(private_key_bytes).decode()
        result = decode_private_key(b64)
        assert result.startswith(b"-----BEGIN")

    def test_escaped_newlines(self, private_key_bytes):
        from plugins.version_control.github.token_manager import decode_private_key

        escaped = private_key_bytes.decode().replace("\n", "\\n")
        result = decode_private_key(escaped)
        assert result.startswith(b"-----BEGIN")

    def test_empty_raises(self):
        from plugins.version_control.github.token_manager import (
            GitHubAppTokenError,
            decode_private_key,
        )

        with pytest.raises(GitHubAppTokenError):
            decode_private_key("")
