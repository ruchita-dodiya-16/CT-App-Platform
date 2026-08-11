"""Tests for utility modules: encryption, error_handler, pagination, responses."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import pytest


class TestEncryption:
    @pytest.fixture(autouse=True)
    def setup_fernet(self, monkeypatch):
        from cryptography.fernet import Fernet

        key = Fernet.generate_key().decode()
        monkeypatch.setenv("ENCRYPTION_KEY", key)
        import importlib

        import utils.encryption as mod

        importlib.reload(mod)
        self.mod = mod

    def test_round_trip(self):
        encrypted = self.mod.encrypt_value("secret-token")
        assert encrypted != "secret-token"
        assert self.mod.decrypt_value(encrypted) == "secret-token"

    def test_encrypt_empty(self):
        assert self.mod.encrypt_value("") == ""

    def test_decrypt_empty(self):
        assert self.mod.decrypt_value("") == ""

    def test_encrypt_no_fernet(self):
        self.mod._fernet = None
        result = self.mod.encrypt_value("plain")
        assert result == "plain"

    def test_decrypt_no_fernet(self):
        self.mod._fernet = None
        result = self.mod.decrypt_value("cipher")
        assert result == "cipher"


class TestErrorHandler:
    def test_get_user_friendly_error_api_key(self):
        from utils.error_handler import get_user_friendly_error

        code, msg = get_user_friendly_error(Exception("Invalid API key found"))
        assert code == "SERVICE_AUTH_ERROR"
        assert "administrator" in msg

    def test_get_user_friendly_error_rate_limit(self):
        from utils.error_handler import get_user_friendly_error

        code, msg = get_user_friendly_error(Exception("rate limit hit"))
        assert code == "RATE_LIMIT_ERROR"

    def test_get_user_friendly_error_unknown(self):
        from utils.error_handler import get_user_friendly_error

        code, msg = get_user_friendly_error(Exception("xyzzy"))
        assert code == "UNKNOWN_ERROR"

    def test_sanitize_redacts_api_key(self):
        from utils.error_handler import sanitize_error_message

        out = sanitize_error_message("key is sk-ant-abc123-xyz")
        assert "sk-ant" not in out
        assert "REDACTED" in out

    def test_format_error_for_job(self):
        from utils.error_handler import format_error_for_job

        result = format_error_for_job(Exception("connection timeout"))
        assert result["error_code"] == "CONNECTION_ERROR"
        assert "message" in result
        assert "technical_details" in result


class TestPagination:
    def test_defaults(self):
        from utils.pagination import PaginationParams

        p = PaginationParams()
        assert p.page == 1
        assert p.page_size == 20
        assert p.offset == 0
        assert p.limit == 20

    def test_custom_values(self):
        from utils.pagination import PaginationParams

        p = PaginationParams(page=3, page_size=10)
        assert p.offset == 20
        assert p.limit == 10

    def test_paginate(self):
        from utils.pagination import PaginationParams, paginate

        params = PaginationParams(page=2, page_size=5)
        result = paginate(items=["a", "b"], total=12, params=params)
        assert result.items == ["a", "b"]
        assert result.total == 12
        assert result.page == 2
        assert result.total_pages == 3
        assert result.has_next is True
        assert result.has_prev is True

    def test_paginate_first_page(self):
        from utils.pagination import PaginationParams, paginate

        params = PaginationParams(page=1, page_size=10)
        result = paginate(items=list(range(10)), total=10, params=params)
        assert result.has_prev is False
        assert result.has_next is False


class TestResponses:
    def test_success_response_default(self):
        from utils.responses import success_response

        r = success_response()
        assert r["success"] is True
        assert r["message"] == "Success"
        assert "data" not in r

    def test_success_response_with_data(self):
        from utils.responses import success_response

        r = success_response("ok", data={"id": 1})
        assert r["data"] == {"id": 1}

    def test_error_response_basic(self):
        from utils.responses import error_response

        r = error_response("fail")
        assert r["success"] is False
        assert r["error"] == "fail"

    def test_error_response_with_code(self):
        from utils.responses import error_response

        r = error_response("nope", error_code="E001", details=["x"])
        assert r["error_code"] == "E001"
        assert r["details"] == ["x"]

    def test_list_response(self):
        from utils.responses import list_response

        r = list_response([1, 2], total=10, page=1, page_size=2)
        assert r["success"] is True
        assert r["count"] == 2
        assert r["total"] == 10
