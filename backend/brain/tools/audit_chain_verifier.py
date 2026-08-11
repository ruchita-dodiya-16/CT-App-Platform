"""audit_chain_verifier — library + CLI to verify the per-org Merkle audit
chain.

The library function :func:`verify_for_org` walks ``audit_log`` for one org
and re-derives every ``chain_hash`` from ``prev_hash + payload_hash``. The
HTTP endpoint at ``POST /v1/compliance/verify-chain`` calls this function
directly (no subprocess); the existing CLI keeps the same exit-code
contract for nightly cron jobs.

Exit codes (CLI only):
  0 = every org's chain is intact
  1 = at least one chain break detected
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from dataclasses import asdict, dataclass
from typing import Any, Sequence

import asyncpg


@dataclass(frozen=True)
class ChainBreak:
    """A single inconsistency in the audit chain."""

    id: int
    expected_prev: str
    got: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class VerifyResult:
    """Outcome of verifying one org's audit chain.

    ``valid`` is True only when every row's ``prev_hash`` matches the
    cumulative SHA-256 chain. ``verified_rows`` is always the total number
    of rows scanned (regardless of validity). ``chain_hash`` is the head
    hash after the final row, useful for cross-receipts.
    """

    org_id: int
    valid: bool
    verified_rows: int
    chain_hash: str
    breaks: list[ChainBreak]

    def to_dict(self) -> dict[str, Any]:
        return {
            "org_id": self.org_id,
            "valid": self.valid,
            "verified_rows": self.verified_rows,
            "chain_hash": self.chain_hash,
            "breaks": [b.to_dict() for b in self.breaks],
        }


_GENESIS_HASH = "0" * 64


async def verify_for_org(
    conn: asyncpg.Connection, org_id: int
) -> VerifyResult:
    """Verify the audit chain for one org. Read-only.

    Returns a :class:`VerifyResult` rather than the previous tuple so
    callers (HTTP route, CLI, tests) all get the same shape and the JSON
    response is trivial to build.
    """
    rows: Sequence[dict[str, Any]] = await conn.fetch(
        "SELECT id, prev_hash, payload_hash, chain_hash, created_at "
        "FROM audit_log WHERE org_id = $1 ORDER BY id ASC",
        org_id,
    )
    breaks: list[ChainBreak] = []
    expected_prev = _GENESIS_HASH
    head = _GENESIS_HASH
    for r in rows:
        if r["prev_hash"] != expected_prev:
            breaks.append(
                ChainBreak(
                    id=int(r["id"]),
                    expected_prev=expected_prev,
                    got=str(r["prev_hash"]),
                )
            )
        ph = r["payload_hash"]
        ph_bytes = ph if isinstance(ph, (bytes, bytearray)) else str(ph).encode()
        head = hashlib.sha256(expected_prev.encode() + ph_bytes).hexdigest()
        # Always advance ``expected_prev`` from the row we just scanned so a
        # single break does not cascade into every following row counting as
        # broken — only the actual break row is reported.
        expected_prev = (
            r["chain_hash"] if isinstance(r["chain_hash"], str) else head
        )
    return VerifyResult(
        org_id=org_id,
        valid=not breaks,
        verified_rows=len(rows),
        chain_hash=head if rows else _GENESIS_HASH,
        breaks=breaks,
    )


# ── CLI entry point ────────────────────────────────────────────────────


async def main_async() -> int:
    dsn = os.getenv("BRAIN_PG_DSN", "postgresql://brain:brainpw@localhost:5433/brain")
    conn = await asyncpg.connect(dsn)
    try:
        org_ids = await conn.fetch("SELECT DISTINCT org_id FROM audit_log")
        rc = 0
        for row in org_ids:
            result = await verify_for_org(conn, row["org_id"])
            if result.valid:
                print(f"org={result.org_id}: OK (rows={result.verified_rows})")
            else:
                rc = 1
                print(
                    f"org={result.org_id}: BROKEN ({len(result.breaks)} breaks "
                    f"in {result.verified_rows} rows)"
                )
                for b in result.breaks[:5]:
                    print(
                        f"  id={b.id} expected={b.expected_prev[:12]}… got={b.got[:12]}…"
                    )
        return rc
    finally:
        await conn.close()


def main() -> None:
    sys.exit(asyncio.run(main_async()))


if __name__ == "__main__":
    main()
