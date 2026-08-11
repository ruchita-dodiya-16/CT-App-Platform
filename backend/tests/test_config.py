"""Tests for core.config Settings."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from core.config import Settings
from core.env_flags import parse_enabled_unless_explicitly_false


class TestSettings:
    def test_defaults(self, monkeypatch):
        monkeypatch.delenv("DB_HOST", raising=False)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        s = Settings(JWT_SECRET="test")
        assert s.DB_HOST == "localhost"
        assert s.DB_PORT == 5432
        assert s.JWT_ALGORITHM == "HS256"
        assert s.JWT_EXPIRY_HOURS == 24

    def test_database_url_from_parts(self, monkeypatch):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        s = Settings(
            JWT_SECRET="test",
            DATABASE_URL=None,
            DB_HOST="db",
            DB_PORT=5433,
            DB_USER="u",
            DB_PASSWORD="p",
            DB_NAME="mydb",
        )
        assert s.database_url == "postgresql://u:p@db:5433/mydb"

    def test_database_url_direct(self):
        s = Settings(JWT_SECRET="test", DATABASE_URL="postgresql://direct:5432/db")
        assert s.database_url == "postgresql://direct:5432/db"

    def test_require_jwt_secret_ok(self):
        s = Settings(JWT_SECRET="real_secret")
        assert s.require_jwt_secret() == "real_secret"

    def test_require_jwt_secret_fails(self):
        s = Settings(JWT_SECRET="")
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            s.require_jwt_secret()

    def test_redis_default(self):
        s = Settings(JWT_SECRET="test")
        assert s.REDIS_URL.startswith("redis://")

    def test_rate_limit_default(self):
        import os

        # Temporarily remove the env var that conftest sets to "false" so we
        # verify the Settings default (True) when no override is present.
        saved = os.environ.pop("RATE_LIMIT_ENABLED", None)
        try:
            s = Settings(JWT_SECRET="test")
            assert s.RATE_LIMIT_ENABLED is True
        finally:
            if saved is not None:
                os.environ["RATE_LIMIT_ENABLED"] = saved

    @pytest.mark.parametrize("value, expected", [(None, True), ("", True), ("null", True), ("undefined", True), ("true", True), ("false", False)])
    def test_prs_flag_parser_defaults_to_enabled_unless_false(self, value, expected):
        assert parse_enabled_unless_explicitly_false(value) is expected

    @pytest.mark.parametrize("value, expected", [(None, True), ("", True), ("undefined", True), ("null", True), ("true", True), ("false", False)])
    def test_prs_platform_flags_default_to_enabled(self, monkeypatch, value, expected):
        names = [
            "VITE_PRS_V2_ENABLED",
            "VITE_PRS_PROJECT_TAB_ENABLED",
            "PRS_PLATFORM_ENABLED",
            "PRS_PLATFORM_UI_ENABLED",
            "PRS_PLATFORM_TASKS_ENABLED",
            "PRS_PLATFORM_PR_COMMENT_ENABLED",
            "PRS_PLATFORM_MCP_ENABLED",
            "PRS_PLATFORM_CI_ENABLED",
            "PRS_PLATFORM_BASELINE_SYNC_ENABLED",
        ]
        for name in names:
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)

        settings = Settings(JWT_SECRET="test")

        assert settings.VITE_PRS_V2_ENABLED is expected
        assert settings.VITE_PRS_PROJECT_TAB_ENABLED is expected
        assert settings.PRS_PLATFORM_ENABLED is expected
        assert settings.PRS_PLATFORM_UI_ENABLED is expected
        assert settings.PRS_PLATFORM_TASKS_ENABLED is expected
        assert settings.PRS_PLATFORM_PR_COMMENT_ENABLED is expected
        assert settings.PRS_PLATFORM_MCP_ENABLED is expected
        assert settings.PRS_PLATFORM_CI_ENABLED is expected
        assert settings.PRS_PLATFORM_BASELINE_SYNC_ENABLED is expected
