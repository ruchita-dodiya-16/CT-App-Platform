"""Tests for core.exceptions module."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    CredentialError,
    ExternalServiceError,
    NotFoundError,
    PlatformError,
    PluginError,
    RateLimitError,
    ValidationError,
)


class TestPlatformError:
    def test_defaults(self):
        err = PlatformError("boom")
        assert str(err) == "boom"
        assert err.error_code == "PLATFORM_ERROR"
        assert err.status_code == 500
        assert err.details is None

    def test_custom_params(self):
        err = PlatformError("x", error_code="CUSTOM", status_code=418, details={"a": 1})
        assert err.error_code == "CUSTOM"
        assert err.status_code == 418
        assert err.details == {"a": 1}


class TestAuthErrors:
    def test_authentication_defaults(self):
        err = AuthenticationError()
        assert err.status_code == 401
        assert err.error_code == "AUTH_ERROR"
        assert "Authentication required" in str(err)

    def test_authorization_defaults(self):
        err = AuthorizationError()
        assert err.status_code == 403
        assert err.error_code == "FORBIDDEN"


class TestResourceErrors:
    def test_not_found_with_resource(self):
        err = NotFoundError("User")
        assert str(err) == "User not found"
        assert err.status_code == 404

    def test_conflict(self):
        err = ConflictError()
        assert err.status_code == 409
        assert err.error_code == "CONFLICT"

    def test_validation(self):
        err = ValidationError("bad input")
        assert err.status_code == 422
        assert err.error_code == "VALIDATION_ERROR"

    def test_rate_limit(self):
        err = RateLimitError()
        assert err.status_code == 429
        assert err.error_code == "RATE_LIMITED"

    def test_external_service(self):
        err = ExternalServiceError("GitHub")
        assert str(err) == "GitHub unavailable"
        assert err.status_code == 502


class TestPluginErrors:
    def test_plugin_error_with_id(self):
        err = PluginError("slack", "connection failed")
        assert "[slack]" in str(err)
        assert err.plugin_id == "slack"
        assert err.status_code == 500

    def test_credential_error(self):
        err = CredentialError("jira", "token expired")
        assert "[jira]" in str(err)
        assert err.error_code == "CREDENTIAL_ERROR"
        assert err.status_code == 401


class TestInheritance:
    @pytest.mark.parametrize(
        "cls",
        [
            AuthenticationError,
            AuthorizationError,
            NotFoundError,
            ConflictError,
            ValidationError,
            RateLimitError,
            ExternalServiceError,
            PluginError,
        ],
    )
    def test_all_subclass_platform_error(self, cls):
        assert issubclass(cls, PlatformError)

    def test_credential_is_plugin_error(self):
        assert issubclass(CredentialError, PluginError)
        assert issubclass(CredentialError, PlatformError)
