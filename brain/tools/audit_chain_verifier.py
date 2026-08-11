"""audit_chain_verifier — walks postgres-brain.audit_log and asserts the
SHA-256 chain (prev_hash + payload_hash) is intact for every (org_id) bucket.

Exit code 0 = chain valid. Exit code 1 = chain break (logs the offending row).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from typing import Any

import asyncpg


async def verify_for_org(
    conn: asyncpg.Connection, org_id: int
) -> tuple[bool, list[dict[str, Any]]]:
    rows = await conn.fetch(
        "SELECT id, prev_hash, payload_hash, created_at FROM audit_log "
        "WHERE org_id = $1 ORDER BY id ASC",
        org_id,
    )
    breaks: list[dict[str, Any]] = []
    expected_prev = "0" * 64
    for r in rows:
        if r["prev_hash"] != expected_prev:
            breaks.append(
                {"id": r["id"], "expected_prev": expected_prev, "got": r["prev_hash"]}
            )
        ph = r["payload_hash"]
        ph_bytes = ph if isinstance(ph, (bytes, bytearray)) else str(ph).encode()
        expected_prev = hashlib.sha256(expected_prev.encode() + ph_bytes).hexdigest()
    return (not breaks), breaks


async def main_async() -> int:
    dsn = os.getenv("BRAIN_PG_DSN", "postgresql://brain:brainpw@localhost:5433/brain")
    conn = await asyncpg.connect(dsn)
    try:
        org_ids = await conn.fetch("SELECT DISTINCT org_id FROM audit_log")
        rc = 0
        for row in org_ids:
            ok, breaks = await verify_for_org(conn, row["org_id"])
            if ok:
                print(f"org={row['org_id']}: OK")
            else:
                rc = 1
                print(f"org={row['org_id']}: BROKEN ({len(breaks)} breaks)")
                for b in breaks[:5]:
                    print(
                        f"  id={b['id']} expected={b['expected_prev'][:12]}… got={b['got'][:12]}…"
                    )
        return rc
    finally:
        await conn.close()


def main() -> None:
    sys.exit(asyncio.run(main_async()))


if __name__ == "__main__":
    main()
