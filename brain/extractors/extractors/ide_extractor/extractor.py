"""IDE event extractor. Subscribes to `raw.ide`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from ulid import ULID

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class IDEExtractor(WebhookExtractor):
    name = "ide_extractor"
    consume_topics = ("raw.ide",)
    pii_allowlist = ("ide_kind", "selected_files")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        kind = raw.get("kind") or raw.get("hook_kind")
        result = ExtractorResult()

        if kind in ("beforeSubmitPrompt", "promptSubmitted", "ide_prompt"):
            atom_id = f"ide_{ctx.org_id}_{ULID()}"
            result.atoms.append(
                {
                    "id": atom_id,
                    "org_id": ctx.org_id,
                    "type": "ide_prompt",
                    "schema_version": "atom.v1",
                    "source_system": f"ide:{raw.get('ide_kind', 'cursor')}",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "actor": raw.get("actor", "unknown"),
                        "ide_kind": raw.get("ide_kind", "cursor"),
                        "prompt_text": (raw.get("prompt_text") or "")[:2048],
                        "selected_files": list(raw.get("selected_files") or []),
                    },
                }
            )

        if raw.get("agent"):
            agent = raw["agent"]
            agent_atom_id = f"agent_{ctx.org_id}_{agent.get('id', 'unknown')}"
            result.atoms.append(
                {
                    "id": agent_atom_id,
                    "org_id": ctx.org_id,
                    "type": "agent",
                    "schema_version": "atom.v1",
                    "source_system": f"ide:{raw.get('ide_kind', 'cursor')}",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "agent_id": agent.get("id", "unknown"),
                        "kind": agent.get("kind", "custom"),
                        "version": agent.get("version"),
                        "prompt_version": agent.get("prompt_version"),
                        "model": agent.get("model"),
                        "surface": "ide",
                        "latency_ms": int(agent.get("latency_ms", 0)),
                        "input_tokens": int(agent.get("input_tokens", 0)),
                        "output_tokens": int(agent.get("output_tokens", 0)),
                        "cost_usd": float(agent.get("cost_usd", 0.0)),
                        "human_in_the_loop": bool(
                            agent.get("human_in_the_loop", False)
                        ),
                        "summary": agent.get("summary"),
                    },
                }
            )
        return result
