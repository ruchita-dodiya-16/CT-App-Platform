"""Attestation signer: makes evidence packages tamper-evident.

Extends the existing Merkle-chain pattern from governance/audit.py:
- Each evidence package gets a SHA-256 content hash
- The content hash is chained to audit_log's Merkle chain via AuditWriter.append
- HMAC signature covers the chain_hash
- The package includes the chain_hash as a verification anchor
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from brain_api.compliance.collector import CollectionResult
from brain_api.compliance.renderer import RenderedEvidence
from brain_api.config import Settings, get_settings
from brain_api.governance.audit import AuditWriter, audit_writer
from brain_api.logging_config import get_logger

_log = get_logger(__name__)


@dataclass(frozen=True)
class AttestationEnvelope:
    """Signed attestation wrapping an evidence package."""

    org_id: int
    framework: str
    content_hash: str
    chain_hash: str
    signature: str
    attested_at: str
    attestation_type: str
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def verify(self, hmac_key: str) -> bool:
        """Verify the HMAC signature against the chain_hash."""
        expected = hmac.HMAC(
            hmac_key.encode("utf-8"),
            self.chain_hash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, self.signature)


class AttestationSigner:
    """Signs evidence packages by chaining them to the audit Merkle chain."""

    def __init__(
        self,
        settings: Settings | None = None,
        writer: AuditWriter | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._writer = writer

    async def _get_writer(self) -> AuditWriter:
        if self._writer is None:
            self._writer = await audit_writer()
        return self._writer

    async def sign(
        self,
        *,
        rendered: RenderedEvidence,
        result: CollectionResult,
        actor: str = "compliance_engine",
        request_id: str | None = None,
    ) -> AttestationEnvelope:
        """Sign a rendered evidence package.

        Steps:
        1. Compute SHA-256 of the rendered content
        2. Append to audit_log Merkle chain via AuditWriter
        3. Compute HMAC over the chain_hash
        4. Return the AttestationEnvelope
        """
        content_hash = _sha256_hex(rendered.content.encode("utf-8"))

        audit_payload: dict[str, Any] = {
            "action": "compliance_evidence_signed",
            "framework": result.framework,
            "org_id": result.org_id,
            "content_hash": content_hash,
            "format": rendered.format,
            "overall_coverage_pct": result.overall_coverage_pct,
            "total_controls": result.total_controls,
            "gap_count": result.gap_count,
            "since": result.since,
            "collected_at": result.collected_at,
        }

        writer = await self._get_writer()
        chain_hash = await writer.append(
            org_id=result.org_id,
            actor=actor,
            surface="compliance_attestation",
            payload=audit_payload,
            request_id=request_id,
        )

        signature = hmac.HMAC(
            self._settings.BRAIN_AUDIT_HMAC_KEY.encode("utf-8"),
            chain_hash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        envelope = AttestationEnvelope(
            org_id=result.org_id,
            framework=result.framework,
            content_hash=content_hash,
            chain_hash=chain_hash,
            signature=signature,
            attested_at=datetime.now(timezone.utc).isoformat(),
            attestation_type="automated",
            metadata={
                "format": rendered.format,
                "overall_coverage_pct": result.overall_coverage_pct,
                "total_controls": result.total_controls,
                "gap_count": result.gap_count,
                "since": result.since,
            },
        )

        _log.info(
            "attestation.signed",
            org_id=result.org_id,
            framework=result.framework,
            content_hash=content_hash,
            chain_hash=chain_hash,
        )
        return envelope

    async def sign_bundle(
        self,
        *,
        content: str,
        org_id: int,
        framework: str,
        metadata: dict[str, Any] | None = None,
        actor: str = "compliance_engine",
        request_id: str | None = None,
    ) -> AttestationEnvelope:
        """Sign arbitrary content (for individual bundle attestations)."""
        content_hash = _sha256_hex(content.encode("utf-8"))

        audit_payload: dict[str, Any] = {
            "action": "compliance_bundle_signed",
            "framework": framework,
            "org_id": org_id,
            "content_hash": content_hash,
            **(metadata or {}),
        }

        writer = await self._get_writer()
        chain_hash = await writer.append(
            org_id=org_id,
            actor=actor,
            surface="compliance_attestation",
            payload=audit_payload,
            request_id=request_id,
        )

        signature = hmac.HMAC(
            self._settings.BRAIN_AUDIT_HMAC_KEY.encode("utf-8"),
            chain_hash.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        return AttestationEnvelope(
            org_id=org_id,
            framework=framework,
            content_hash=content_hash,
            chain_hash=chain_hash,
            signature=signature,
            attested_at=datetime.now(timezone.utc).isoformat(),
            attestation_type="automated",
            metadata=metadata or {},
        )

    @staticmethod
    def verify_envelope(envelope: AttestationEnvelope, hmac_key: str) -> bool:
        """Verify an attestation envelope's signature."""
        return envelope.verify(hmac_key)

    @staticmethod
    def verify_content(
        envelope: AttestationEnvelope, content: str
    ) -> bool:
        """Verify the content hash matches the envelope."""
        actual_hash = _sha256_hex(content.encode("utf-8"))
        return hmac.compare_digest(actual_hash, envelope.content_hash)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
