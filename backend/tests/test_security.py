"""Tests for core.security module."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import base64
import hashlib
import hmac

import pytest


class TestWebhookVerification:
    def test_github_valid(self):
        from core.security import verify_github_webhook

        secret = "mysecret"
        body = b'{"action":"push"}'
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        assert verify_github_webhook(body, sig, secret) is True

    def test_github_invalid(self):
        from core.security import verify_github_webhook

        assert verify_github_webhook(b"body", "sha256=wrong", "secret") is False

    def test_github_missing_header(self):
        from core.security import verify_github_webhook

        assert verify_github_webhook(b"body", "", "secret") is False

    def test_slack_valid(self):
        from core.security import verify_slack_webhook

        secret = "slacksecret"
        body = b'{"text":"hello"}'
        timestamp = "1234567890"
        sig_base = f"v0:{timestamp}:{body.decode()}"
        sig = "v0=" + hmac.new(secret.encode(), sig_base.encode(), hashlib.sha256).hexdigest()
        assert verify_slack_webhook(body, timestamp, sig, secret) is True

    def test_slack_invalid(self):
        from core.security import verify_slack_webhook

        assert verify_slack_webhook(b"body", "123", "v0=wrong", "secret") is False

    def test_azure_devops_valid(self):
        from core.security import verify_azure_devops_webhook

        secret = "azuresecret"
        auth = "Basic " + base64.b64encode(f"user:{secret}".encode()).decode()
        assert verify_azure_devops_webhook(b"body", auth, secret) is True

    def test_azure_devops_invalid(self):
        from core.security import verify_azure_devops_webhook

        assert verify_azure_devops_webhook(b"body", "Basic wrong", "secret") is False


class TestFieldEncryption:
    @pytest.fixture(autouse=True)
    def setup_key(self, monkeypatch):
        from cryptography.fernet import Fernet

        from core.config import get_settings

        key = Fernet.generate_key().decode()
        monkeypatch.setenv("ENCRYPTION_KEY", key)
        get_settings.cache_clear()
        from core import security

        security._get_fernet.cache_clear()
        yield
        get_settings.cache_clear()
        security._get_fernet.cache_clear()

    def test_encrypt_decrypt_roundtrip(self):
        from core.security import decrypt_field, encrypt_field

        original = "sk-super-secret-token-12345"
        encrypted = encrypt_field(original)
        assert encrypted != original
        assert decrypt_field(encrypted) == original

    def test_encrypt_empty(self):
        from core.security import encrypt_field

        assert encrypt_field("") == ""

    def test_decrypt_empty(self):
        from core.security import decrypt_field

        assert decrypt_field("") == ""


class TestApiKeyScoping:
    def test_full_access(self):
        from core.security import validate_api_key_scope

        assert validate_api_key_scope("governance:read", ["full"]) is True

    def test_exact_match(self):
        from core.security import validate_api_key_scope

        assert validate_api_key_scope("governance:read", ["governance:read"]) is True

    def test_no_match(self):
        from core.security import validate_api_key_scope

        assert validate_api_key_scope("governance:write", ["governance:read"]) is False

    def test_wildcard(self):
        from core.security import validate_api_key_scope

        assert validate_api_key_scope("governance:read", ["governance:*"]) is True
