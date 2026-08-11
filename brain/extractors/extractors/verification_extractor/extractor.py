"""VerificationAtom passthrough — already shaped by the assembler. We just
validate, PII-gate the narrative, and write."""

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
    consume_topics = ("atoms.verification",)
    pii_allowlist = ("agent_id", "agent_kind", "verdict", "score")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        if raw.get("type") != "verification":
            return ExtractorResult()
        # Atom is already in canonical shape.
        return ExtractorResult(atoms=[dict(raw)])
