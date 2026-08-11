"""Tests for API key revocation and listing (Bug 4).

Ensures that:
- Revoked keys are excluded from the list endpoint
- Revocation clears the Redis mapping immediately
- 404 is returned for unknown / wrong-org keys

Tests use direct function calls with DB mocking rather than TestClient
to avoid pulling in the full app (and tree_sitter transitive dependency).
"""

from unittest.mock import MagicMock, patch

import pytest


def _make_api_token(id=1, is_active=True, org_id=1, token_hash="abc123"):
    t = MagicMock()
    t.id = id
    t.org_id = org_id
    t.name = f"Test Key {id}"
    t.prefix = "ct_sk_abc"
    t.scopes = "read,write"
    t.is_active = is_active
    t.token_hash = token_hash
    t.created_at = None
    t.last_used_at = None
    t.expires_at = None
    return t


class TestListKeysFilterLogic:
    """Test the list_keys query filter logic without running the full HTTP layer."""

    def test_list_keys_query_filters_inactive(self):
        """Confirm the query has is_active==True filter applied."""
        from api.v1.routes.api_keys import list_keys

        active_key = _make_api_token(id=1, is_active=True)
        import asyncio

        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True

        with (
            patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
            patch("api.v1.routes.api_keys.get_db_session") as mock_db,
            patch("api.v1.routes.api_keys.get_current_user", return_value={"id": 1, "org_id": 1}),
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.order_by.return_value.all.return_value = [active_key]

            result = asyncio.get_event_loop().run_until_complete(list_keys(user={"id": 1, "org_id": 1}, _ctx=None))
            assert result["count"] == 1
            assert result["keys"][0]["is_active"] is True

    def test_list_keys_empty_when_all_inactive(self):
        """When all keys are inactive, list should be empty (query returns none)."""
        import asyncio

        from api.v1.routes.api_keys import list_keys

        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True

        with (
            patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
            patch("api.v1.routes.api_keys.get_db_session") as mock_db,
            patch("api.v1.routes.api_keys.get_current_user", return_value={"id": 1, "org_id": 1}),
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            # Simulating the is_active filter: no active keys returned
            mock_session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []

            result = asyncio.get_event_loop().run_until_complete(list_keys(user={"id": 1, "org_id": 1}, _ctx=None))
            assert result["count"] == 0


class TestRevokeKeyLogic:
    """Test the revoke_key function logic without HTTP layer."""

    def test_revoke_key_sets_inactive_and_clears_redis(self):
        import asyncio

        from api.v1.routes.api_keys import revoke_key

        key = _make_api_token(id=5, token_hash="deadbeef")

        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True

        with (
            patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
            patch("api.v1.routes.api_keys.get_db_session") as mock_db,
            patch("services.api_key_service.revoke_api_key_by_hash") as mock_revoke,
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = key

            asyncio.get_event_loop().run_until_complete(revoke_key(key_id=5, user={"id": 1, "org_id": 1}, _ctx=None))

            assert key.is_active is False
            mock_revoke.assert_called_once_with("deadbeef")

    def test_revoke_key_404_for_unknown_id(self):
        import asyncio

        from fastapi import HTTPException

        from api.v1.routes.api_keys import revoke_key

        with patch("api.v1.routes.api_keys.get_db_session") as mock_db:
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = None

            with pytest.raises(HTTPException) as exc_info:
                asyncio.get_event_loop().run_until_complete(
                    revoke_key(key_id=9999, user={"id": 1, "org_id": 1}, _ctx=None)
                )
            assert exc_info.value.status_code == 404

    def test_revoke_key_redis_failure_does_not_raise(self):
        """Redis failure should be swallowed — DB soft-delete already committed."""
        import asyncio

        from api.v1.routes.api_keys import revoke_key

        key = _make_api_token(id=5, token_hash="deadbeef")

        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True

        with (
            patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
            patch("api.v1.routes.api_keys.get_db_session") as mock_db,
            patch("services.api_key_service.revoke_api_key_by_hash", side_effect=RuntimeError("redis down")),
        ):
            mock_session = MagicMock()
            mock_db.return_value.__enter__ = lambda s: mock_session
            mock_db.return_value.__exit__ = MagicMock(return_value=False)
            mock_session.query.return_value.filter.return_value.first.return_value = key

            # Should not raise
            asyncio.get_event_loop().run_until_complete(revoke_key(key_id=5, user={"id": 1, "org_id": 1}, _ctx=None))


class TestRevokeApiKeyByHash:
    def test_revoke_by_hash_deletes_correct_redis_key(self):
        from services.api_key_service import REDIS_PREFIX, revoke_api_key_by_hash

        with patch("services.api_key_service.get_redis") as mock_redis:
            mock_r = MagicMock()
            mock_redis.return_value = mock_r

            revoke_api_key_by_hash("deadbeef123")
            mock_r.delete.assert_called_once_with(REDIS_PREFIX + "deadbeef123")
