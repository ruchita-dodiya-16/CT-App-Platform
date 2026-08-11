"""Verification and readiness snapshot passthrough."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)


class VerificationExtractor(WebhookExtractor):
    name = "verification_extractor"
    consume_topics = ("atoms.verification", "atoms.readiness_snapshot")
    reemit_atoms = False
    pii_allowlist = ("agent_id", "agent_kind", "verdict", "score")
    pii_passthrough_types = ("readiness_snapshot",)

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        if raw.get("type") not in {"verification", "readiness_snapshot"}:
            return ExtractorResult()
        return ExtractorResult(atoms=[dict(raw)])
