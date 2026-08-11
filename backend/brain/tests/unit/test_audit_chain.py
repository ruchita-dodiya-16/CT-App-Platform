"""Unit tests for the Merkle-style audit chain hashing."""

from __future__ import annotations

import hashlib

import pytest


def test_audit_chain_links_consecutive_entries() -> None:
    pytest.importorskip("brain_api.governance.audit")
    from brain_api.governance.audit import compute_chain_hash

    prev = "0" * 64
    payload1 = b'{"action":"query","org_id":1}'
    h1 = compute_chain_hash(prev, payload1)
    payload2 = b'{"action":"verify","org_id":1}'
    h2 = compute_chain_hash(h1, payload2)

    assert h1 != prev
    assert h2 != h1
    expected = hashlib.sha256(prev.encode() + payload1).hexdigest()
    assert h1 == expected
