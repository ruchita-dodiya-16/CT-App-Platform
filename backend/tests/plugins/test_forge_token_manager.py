"""Tests for the Forge appSystemToken in-memory cache."""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest


@pytest.fixture
def mgr():
    from plugins.platform.atlassian_forge.token_manager import ForgeTokenManager

    return ForgeTokenManager()


def test_store_and_get(mgr):
    mgr.store_token("install-1", "token-abc", expires_in=3600)
    assert mgr.get_token("install-1") == "token-abc"


def test_missing_installation_returns_none(mgr):
    assert mgr.get_token("nonexistent") is None


def test_expired_token_returns_none(mgr):
    mgr.store_token("install-2", "token-xyz", expires_in=0)
    # Immediately expired
    time.sleep(0.05)
    assert mgr.get_token("install-2") is None


def test_evict_removes_token(mgr):
    mgr.store_token("install-3", "token-evict", expires_in=3600)
    mgr.evict("install-3")
    assert mgr.get_token("install-3") is None


def test_evict_nonexistent_is_safe(mgr):
    mgr.evict("does-not-exist")  # should not raise


def test_purge_expired(mgr):
    mgr.store_token("expired-a", "tok1", expires_in=0)
    mgr.store_token("expired-b", "tok2", expires_in=0)
    mgr.store_token("valid-c", "tok3", expires_in=3600)
    time.sleep(0.05)
    purged = mgr.purge_expired()
    assert purged == 2
    assert mgr.get_token("valid-c") == "tok3"


def test_overwrite_token(mgr):
    mgr.store_token("install-4", "old-token", expires_in=3600)
    mgr.store_token("install-4", "new-token", expires_in=3600)
    assert mgr.get_token("install-4") == "new-token"


def test_cached_count(mgr):
    assert mgr.cached_count == 0
    mgr.store_token("i1", "t1", expires_in=3600)
    mgr.store_token("i2", "t2", expires_in=3600)
    assert mgr.cached_count == 2
