"""Unit tests for utils/ package — covers previously zero-coverage modules:
- utils/pagination.py  (PaginationParams, PaginatedResult, paginate, get_pagination_params)
- utils/security.py    (hash_password, verify_password, generate_token, generate_api_key)
- utils/responses.py   (success_response, error_response, list_response)
- utils/encryption.py  (encrypt_value, decrypt_value — both with and without Fernet key)
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ─── utils/pagination ─────────────────────────────────────────────────────────

from utils.pagination import PaginatedResult, PaginationParams, get_pagination_params, paginate


class TestPaginationParams:
    def test_offset_first_page(self):
        p = PaginationParams(page=1, page_size=20)
        assert p.offset == 0

    def test_offset_second_page(self):
        p = PaginationParams(page=2, page_size=20)
        assert p.offset == 20

    def test_limit_equals_page_size(self):
        p = PaginationParams(page=1, page_size=50)
        assert p.limit == 50

    def test_defaults(self):
        p = PaginationParams()
        assert p.page == 1
        assert p.page_size == 20


class TestPaginate:
    def test_basic_pagination(self):
        result = paginate(items=["a", "b", "c"], total=10, params=PaginationParams(page=1, page_size=3))
        assert result.total == 10
        assert result.page == 1
        assert result.page_size == 3
        assert result.total_pages == 4
        assert result.has_next is True
        assert result.has_prev is False

    def test_last_page(self):
        result = paginate(items=["z"], total=10, params=PaginationParams(page=4, page_size=3))
        assert result.has_next is False
        assert result.has_prev is True

    def test_single_page(self):
        result = paginate(items=["x"], total=1, params=PaginationParams(page=1, page_size=10))
        assert result.total_pages == 1
        assert result.has_next is False
        assert result.has_prev is False

    def test_total_pages_calculation(self):
        result = paginate(items=[], total=11, params=PaginationParams(page=1, page_size=5))
        assert result.total_pages == 3  # ceil(11/5) = 3


class TestGetPaginationParams:
    def test_returns_pagination_params(self):
        result = get_pagination_params(page=2, page_size=10)
        assert isinstance(result, PaginationParams)
        assert result.page == 2
        assert result.page_size == 10


# ─── utils/security ───────────────────────────────────────────────────────────

from utils.security import generate_api_key, generate_token, hash_password, verify_password


class TestSecurity:
    def test_hash_password_returns_string(self):
        h = hash_password("MyPassword123")
        assert isinstance(h, str)
        assert len(h) > 10

    def test_hash_different_from_plain(self):
        h = hash_password("secret")
        assert h != "secret"

    def test_verify_correct_password(self):
        h = hash_password("correct")
        assert verify_password("correct", h) is True

    def test_verify_wrong_password(self):
        h = hash_password("correct")
        assert verify_password("wrong", h) is False

    def test_generate_token_default_length(self):
        t = generate_token()
        assert isinstance(t, str)
        assert len(t) > 0

    def test_generate_token_custom_length(self):
        t1 = generate_token(16)
        t2 = generate_token(16)
        assert t1 != t2  # tokens are random

    def test_generate_api_key_format(self):
        key = generate_api_key()
        assert key.startswith("ct_")
        assert len(key) > 10


# ─── utils/responses ──────────────────────────────────────────────────────────

from utils.responses import error_response, list_response, success_response


class TestSuccessResponse:
    def test_default_message(self):
        r = success_response()
        assert r["success"] is True
        assert r["message"] == "Success"

    def test_with_data(self):
        r = success_response("Done", data={"id": 1})
        assert r["data"] == {"id": 1}

    def test_without_data_no_data_key(self):
        r = success_response("OK")
        assert "data" not in r

    def test_extra_kwargs(self):
        r = success_response("OK", count=5)
        assert r["count"] == 5


class TestErrorResponse:
    def test_basic_error(self):
        r = error_response("Something went wrong")
        assert r["success"] is False
        assert r["error"] == "Something went wrong"

    def test_with_error_code(self):
        r = error_response("Not found", error_code="NOT_FOUND")
        assert r["error_code"] == "NOT_FOUND"

    def test_without_error_code_no_key(self):
        r = error_response("Oops")
        assert "error_code" not in r

    def test_with_details(self):
        r = error_response("Invalid", details=["field is required"])
        assert r["details"] == ["field is required"]

    def test_without_details_no_key(self):
        r = error_response("Fail")
        assert "details" not in r

    def test_extra_kwargs(self):
        r = error_response("Err", status=422)
        assert r["status"] == 422


class TestListResponse:
    def test_basic_list(self):
        r = list_response([1, 2, 3])
        assert r["success"] is True
        assert r["items"] == [1, 2, 3]
        assert r["count"] == 3

    def test_with_pagination(self):
        r = list_response([1], total=10, page=2, page_size=5)
        assert r["total"] == 10
        assert r["page"] == 2
        assert r["page_size"] == 5

    def test_without_pagination_no_extra_keys(self):
        r = list_response([])
        assert "total" not in r
        assert "page" not in r

    def test_empty_list(self):
        r = list_response([])
        assert r["count"] == 0


# ─── utils/error_handler ──────────────────────────────────────────────────────

from utils.error_handler import (
    ExternalServiceError,
    ServiceAuthenticationError,
    ServiceConfigurationError,
    TriageError,
    format_error_for_job,
    get_user_friendly_error,
    sanitize_error_message,
)


class TestGetUserFriendlyError:
    def test_api_key_error(self):
        code, msg = get_user_friendly_error(Exception("Invalid API key provided"))
        assert code == "SERVICE_AUTH_ERROR"
        assert "administrator" in msg

    def test_rate_limit_error(self):
        code, msg = get_user_friendly_error(Exception("rate limit exceeded"))
        assert code == "RATE_LIMIT_ERROR"

    def test_too_many_requests(self):
        code, msg = get_user_friendly_error(Exception("too many requests from this IP"))
        assert code == "RATE_LIMIT_ERROR"

    def test_quota_exceeded(self):
        code, msg = get_user_friendly_error(Exception("quota exceeded for this month"))
        assert code == "QUOTA_ERROR"

    def test_connection_refused(self):
        code, msg = get_user_friendly_error(Exception("connection refused to host"))
        assert code == "CONNECTION_ERROR"

    def test_timeout(self):
        code, msg = get_user_friendly_error(Exception("operation timed out"))
        assert code == "TIMEOUT_ERROR"

    def test_repository_not_found(self):
        code, msg = get_user_friendly_error(Exception("repository not found"))
        assert code == "REPO_NOT_FOUND"

    def test_clone_failed(self):
        code, msg = get_user_friendly_error(Exception("clone failed: permission denied"))
        assert code == "REPO_ACCESS_ERROR"

    def test_database_error(self):
        code, msg = get_user_friendly_error(Exception("database error: column does not exist"))
        assert code == "INTERNAL_ERROR"

    def test_unknown_error_returns_default(self):
        code, msg = get_user_friendly_error(Exception("some completely unknown error"))
        assert code == "UNKNOWN_ERROR"
        assert "unexpected" in msg.lower()

    def test_command_failed_invalid_api_key(self):
        code, msg = get_user_friendly_error(Exception("Command failed with exit code 1 Invalid API key"))
        assert code == "SERVICE_AUTH_ERROR"


class TestSanitizeErrorMessage:
    def test_redacts_anthropic_api_key(self):
        msg = "Error: sk-ant-api03-abcdef1234567890"
        result = sanitize_error_message(msg)
        assert "sk-ant" not in result
        assert "REDACTED" in result

    def test_redacts_internal_path(self):
        msg = "Error at /app/backend/services/foo.py line 42"
        result = sanitize_error_message(msg)
        assert "/app/" not in result

    def test_redacts_database_url(self):
        msg = "Failed: postgresql://user:pass@localhost:5432/db"
        result = sanitize_error_message(msg)
        assert "postgresql://" not in result

    def test_leaves_safe_text_unchanged(self):
        msg = "Operation completed successfully"
        result = sanitize_error_message(msg)
        assert result == msg


class TestFormatErrorForJob:
    def test_returns_dict_with_required_keys(self):
        result = format_error_for_job(Exception("Invalid API key"))
        assert "error_code" in result
        assert "message" in result
        assert "technical_details" in result

    def test_sanitizes_technical_details(self):
        result = format_error_for_job(Exception("/app/secret/path failed"))
        assert "/app/" not in result["technical_details"]


class TestErrorClasses:
    def test_triage_error_defaults(self):
        err = TriageError("something failed")
        assert err.error_code == "TRIAGE_ERROR"
        assert "Triage operation failed" in err.user_message

    def test_triage_error_custom_code(self):
        err = TriageError("msg", error_code="CUSTOM", user_message="Custom msg")
        assert err.error_code == "CUSTOM"
        assert err.user_message == "Custom msg"

    def test_service_configuration_error(self):
        err = ServiceConfigurationError("Missing key")
        assert err.error_code == "SERVICE_CONFIG_ERROR"
        assert "configured" in err.user_message

    def test_service_authentication_error(self):
        err = ServiceAuthenticationError("Bad credentials")
        assert err.error_code == "SERVICE_AUTH_ERROR"

    def test_external_service_error(self):
        err = ExternalServiceError("Upstream failed")
        assert err.error_code == "EXTERNAL_SERVICE_ERROR"


# ─── utils/encryption ─────────────────────────────────────────────────────────

from utils.encryption import decrypt_value, encrypt_value


class TestEncryption:
    def test_encrypt_empty_string_returns_empty(self):
        assert encrypt_value("") == ""

    def test_decrypt_empty_string_returns_empty(self):
        assert decrypt_value("") == ""

    def test_encrypt_without_fernet_returns_value_as_is(self):
        """When ENCRYPTION_KEY is not set, value is returned unchanged."""
        import utils.encryption as enc_module

        original_fernet = enc_module._fernet
        try:
            enc_module._fernet = None
            result = encrypt_value("plaintext")
            assert result == "plaintext"
        finally:
            enc_module._fernet = original_fernet

    def test_decrypt_without_fernet_returns_value_as_is(self):
        import utils.encryption as enc_module

        original_fernet = enc_module._fernet
        try:
            enc_module._fernet = None
            result = decrypt_value("ciphertext")
            assert result == "ciphertext"
        finally:
            enc_module._fernet = original_fernet

    def test_encrypt_decrypt_roundtrip(self):
        """Full roundtrip when a Fernet key is available."""
        from cryptography.fernet import Fernet

        import utils.encryption as enc_module

        original_fernet = enc_module._fernet
        try:
            key = Fernet.generate_key()
            enc_module._fernet = Fernet(key)
            plaintext = "super-secret-api-key"
            encrypted = encrypt_value(plaintext)
            assert encrypted != plaintext
            decrypted = decrypt_value(encrypted)
            assert decrypted == plaintext
        finally:
            enc_module._fernet = original_fernet
