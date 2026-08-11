"""Security: the audit chain in postgres-brain.audit_log is a valid SHA-256 chain."""

from __future__ import annotations

import hashlib
import os

import pytest

pytestmark = pytest.mark.security


async def test_audit_chain_links_intact() -> None:
    asyncpg = pytest.importorskip("asyncpg")
    dsn = os.getenv("BRAIN_PG_DSN", "postgresql://brain:brainpw@localhost:5433/brain")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT id, prev_hash, payload_hash FROM audit_log ORDER BY id ASC LIMIT 1000"
        )
    finally:
        await conn.close()
    if not rows:
        pytest.skip("no audit rows yet")

    prev = "0" * 64
    for r in rows:
        assert r["prev_hash"] == prev, f"chain break at id={r['id']}"
        prev = (
            hashlib.sha256(prev.encode() + bytes(r["payload_hash"])).hexdigest()
            if isinstance(r["payload_hash"], (bytes, bytearray))
            else hashlib.sha256(prev.encode() + r["payload_hash"].encode()).hexdigest()
        )
