"""Merkle-chained audit log.

Every Brain API write — atom POST, verify, feedback, etc. — appends one row
to `audit_log` with:

    payload_hash = sha256(canonical_json(payload))
    chain_hash   = sha256(prev.chain_hash || payload_hash)
    signature    = HMAC-SHA256(audit_hmac_key, chain_hash)

Verification (`tools/audit_chain_verifier.py`) walks the table per-org and
confirms the chain is unbroken. Any tamper changes every downstream signature.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg

from brain_api.config import Settings, get_settings
from brain_api.logging_config import get_logger

_log = get_logger(__name__)
_GENESIS_HASH = "0" * 64
# Namespace for pg_advisory_xact_lock(int, int) so audit-log locks never
# collide with any other advisory lock the app may use. Value is arbitrary
# but must stay stable so concurrent appends always converge on the same key.
_AUDIT_LOCK_NAMESPACE = 0x4155444C  # 'AUDL'

_ISO8601_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")

_ISO8601_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")

_ISO8601_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")

_ISO8601_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


class AuditWriter:
    """Per-process audit writer; serializes per-org via locks to keep the
    chain monotonic. Postgres also enforces ordering via the BIGSERIAL pkey.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: asyncpg.pool.Pool | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._lock_creation_lock = asyncio.Lock()

    async def start(self) -> None:
        self._pool = await asyncpg.create_pool(
            dsn=self._settings.asyncpg_dsn,
            min_size=2,
            max_size=10,
            command_timeout=5,
        )

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("AuditWriter not started")
        return self._pool

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None

    async def _lock_for(self, org_id: int) -> asyncio.Lock:
        async with self._lock_creation_lock:
            if org_id not in self._locks:
                self._locks[org_id] = asyncio.Lock()
            return self._locks[org_id]

    async def append(
        self,
        *,
        org_id: int,
        actor: str,
        surface: str,
        payload: Mapping[str, Any],
        request_id: str | None = None,
        pii_redactions: int = 0,
    ) -> str:
        """Returns chain_hash hex. Caller can echo this in response for proof."""
        if self._pool is None:
            raise RuntimeError("AuditWriter not started")

        payload_hash = _sha256_hex(_canonical_json(payload))
        # In-process lock is a cheap pre-filter; the cross-process serialization
        # guarantee comes from the per-org Postgres advisory lock held inside the
        # transaction below. Without the DB lock, multi-worker deployments race
        # on the SELECT-then-INSERT and produce fork rows that break the chain.
        lock = await self._lock_for(org_id)
        async with lock:
            async with self._pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock($1, $2)",
                        _AUDIT_LOCK_NAMESPACE,
                        org_id,
                    )
                    row = await conn.fetchrow(
                        """
                        SELECT chain_hash FROM audit_log
                        WHERE org_id = $1 ORDER BY id DESC LIMIT 1
                        """,
                        org_id,
                    )
                    prev_hash = row["chain_hash"] if row else _GENESIS_HASH
                    chain_hash = _sha256_hex((prev_hash + payload_hash).encode("utf-8"))
                    signature = hmac.HMAC(
                        self._settings.BRAIN_AUDIT_HMAC_KEY.encode("utf-8"),
                        chain_hash.encode("utf-8"),
                        hashlib.sha256,
                    ).hexdigest()
                    await conn.execute(
                        """
                        INSERT INTO audit_log
                            (org_id, request_id, actor, surface, payload_hash,
                             prev_hash, chain_hash, signature, pii_redactions)
                        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                        """,
                        org_id,
                        request_id,
                        actor,
                        surface,
                        payload_hash,
                        prev_hash,
                        chain_hash,
                        signature,
                        pii_redactions,
                    )
        _log.info(
            "audit.append",
            org_id=org_id,
            surface=surface,
            chain_hash=chain_hash,
            request_id=request_id,
            pii_redactions=pii_redactions,
        )
        return chain_hash

    # ------------------------------------------------------------------
    # EU AI Act Art.12 extensions
    # ------------------------------------------------------------------

    async def retention_policy(
        self,
        org_id: int,
        *,
        retention_months: int | None = None,
    ) -> dict[str, Any]:
        """Enforce minimum retention and return current retention status.

        Deletes nothing — only reports rows that *would* be deletable once
        they exceed the retention window.  Actual purging requires a separate
        admin operation so that the chain can be re-signed.
        """
        months = retention_months or self._settings.BRAIN_AUDIT_RETENTION_MONTHS
        months = max(months, 6)  # EU AI Act Art.12 hard floor
        cutoff = datetime.now(UTC) - timedelta(days=months * 30)

        async with self.pool.acquire() as conn:
            total = await conn.fetchval("SELECT count(*) FROM audit_log WHERE org_id = $1", org_id)
            beyond_retention = await conn.fetchval(
                "SELECT count(*) FROM audit_log WHERE org_id = $1 AND created_at < $2",
                org_id,
                cutoff,
            )
        return {
            "org_id": org_id,
            "retention_months": months,
            "cutoff": cutoff.isoformat(),
            "total_rows": total,
            "rows_beyond_retention": beyond_retention,
        }

    async def export_for_authority(
        self,
        org_id: int,
        *,
        since: datetime,
        until: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Export audit_log rows for a competent authority (Art.12(2)).

        Each row includes its chain verification status so the authority
        can independently confirm tamper-evidence.
        """
        until = until or datetime.now(UTC)
        async with self.pool.acquire() as conn:
            prev_row = await conn.fetchrow(
                """
                SELECT chain_hash FROM audit_log
                WHERE org_id = $1 AND created_at < $2
                ORDER BY id DESC LIMIT 1
                """,
                org_id,
                since,
            )
            rows = await conn.fetch(
                """
                SELECT id, org_id, request_id, actor, surface,
                       payload_hash, prev_hash, chain_hash, signature,
                       pii_redactions, created_at
                FROM audit_log
                WHERE org_id = $1 AND created_at >= $2 AND created_at <= $3
                ORDER BY id ASC
                """,
                org_id,
                since,
                until,
            )

        result: list[dict[str, Any]] = []
        prev_chain = prev_row["chain_hash"] if prev_row else _GENESIS_HASH
        for row in rows:
            expected_chain = _sha256_hex((prev_chain + row["payload_hash"]).encode("utf-8"))
            expected_sig = hmac.HMAC(
                self._settings.BRAIN_AUDIT_HMAC_KEY.encode("utf-8"),
                row["chain_hash"].encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            chain_valid = row["chain_hash"] == expected_chain
            sig_valid = hmac.compare_digest(row["signature"], expected_sig)
            ts_str = (
                row["created_at"].isoformat() if isinstance(row["created_at"], datetime) else str(row["created_at"])
            )
            ts_iso_valid = bool(_ISO8601_RE.match(ts_str))

            result.append(
                {
                    "id": row["id"],
                    "org_id": row["org_id"],
                    "request_id": row["request_id"],
                    "actor": row["actor"],
                    "surface": row["surface"],
                    "payload_hash": row["payload_hash"],
                    "chain_hash": row["chain_hash"],
                    "signature": row["signature"],
                    "pii_redactions": row["pii_redactions"],
                    "created_at": ts_str,
                    "chain_valid": chain_valid,
                    "signature_valid": sig_valid,
                    "timestamp_iso8601_valid": ts_iso_valid,
                }
            )
            prev_chain = row["chain_hash"]

        return result

    @staticmethod
    def verify_iso8601_timestamp(ts: str) -> bool:
        """Check whether a timestamp string conforms to ISO-8601."""
        return bool(_ISO8601_RE.match(ts))


_writer_singleton: AuditWriter | None = None


async def audit_writer() -> AuditWriter:
    """Singleton; initialized lazily on first use (after app startup)."""
    global _writer_singleton
    if _writer_singleton is None:
        _writer_singleton = AuditWriter(get_settings())
        await _writer_singleton.start()
    return _writer_singleton
