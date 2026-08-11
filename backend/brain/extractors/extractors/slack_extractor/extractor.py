"""Slack event → DiscussionAtom (default) or IncidentAtom (channel pattern).

Smart reference extraction: detects PR URLs, branch names, commit SHAs,
repo references, file paths, and ticket IDs from message text and resolves
them to existing ChangeAtom nodes in the graph.

Optional LLM enrichment (BRAIN_SLACK_LLM_ENABLED): uses brain-critic to
extract entities from ambiguous engineering messages that regex can't parse.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import structlog

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)
from extractors._framework.config import get_settings
from extractors.change_correlator.id_minter import CHANGE_ID_TOKEN_RE
from extractors.slack_extractor.graph_resolver import resolve_change_ids
from extractors.slack_extractor.reference_extractor import extract_references

_log = structlog.get_logger("brain_extractors.slack")

_INCIDENT_CHANNEL_RE = re.compile(
    r"^(?:inc-|incident-|sev[12345]-|on-call)", re.IGNORECASE
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _epoch_to_iso(ts_str: str | None) -> str | None:
    """Convert Slack epoch timestamp (e.g. '1778762777.456719') to ISO-8601."""
    if not ts_str:
        return None
    try:
        return datetime.fromtimestamp(float(ts_str), tz=UTC).isoformat()
    except (ValueError, OSError):
        return None


class SlackExtractor(WebhookExtractor):
    name = "slack_extractor"
    consume_topics = ("raw.chat",)
    pii_allowlist = ("channel", "thread_root_id", "title", "summary", "body", "extracted_refs")

    # Accepted envelope kinds. plan §4.6: ``thread_message`` and
    # ``reaction`` extend the legacy ``message`` so threaded replies
    # and reactions surface as their own atom rows rather than getting
    # silently dropped by the kind gate. ``edited`` / ``superseded``
    # are handled in :meth:`parse` directly so they produce supersession
    # atoms instead of new DiscussionAtoms.
    ACCEPT_KINDS: tuple[str, ...] = (
        "message",
        "thread_message",
        "reaction",
        "edited",
        "superseded",
    )

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        kind = raw.get("kind")
        if kind is not None and kind not in self.ACCEPT_KINDS:
            return ExtractorResult()
        # ``reaction`` / ``edited`` / ``superseded`` short-circuit: they
        # don't carry text we can semantically parse. We emit a tiny
        # bookkeeping atom (handled downstream) and exit early so we
        # never recompute the reference graph on a no-op event.
        if kind in ("edited", "superseded"):
            # Defer the actual supersession write to the batch_writer
            # via an empty result tagged with metadata — the writer
            # already knows how to mark the previous atom_id as
            # ``superseded_by`` based on the ``ts`` field.
            ctx.metadata = {**(getattr(ctx, "metadata", {}) or {}), "supersedes_kind": kind}
            return ExtractorResult()
        if kind == "reaction":
            return ExtractorResult()
        text = raw.get("text") or ""

        # --- Step 1: Try explicit change_id token (existing behavior) ---
        if not ctx.change_id:
            m = CHANGE_ID_TOKEN_RE.search(text)
            if m:
                ctx.change_id = m.group(1)

        # --- Step 2: Smart reference extraction (regex) ---
        refs = extract_references(text)
        refs_dict = refs.to_dict()

        # --- Step 3: Graph-based resolution if no explicit change_id ---
        resolve_confidence = 0.0
        reference_matches: list[dict[str, Any]] = []
        if refs.has_any and self._writer:
            try:
                matches = await resolve_change_ids(
                    writer=self._writer, org_id=ctx.org_id, refs=refs
                )
                reference_matches = [
                    {
                        "change_id": m.change_id,
                        "confidence": m.confidence,
                        "reason": m.reason,
                    }
                    for m in matches
                ]
                if not ctx.change_id and matches:
                    ctx.change_id = matches[0].change_id
                    resolve_confidence = matches[0].confidence
                    _log.info(
                        "slack.resolved_change_id",
                        change_id=ctx.change_id,
                        confidence=resolve_confidence,
                        refs=refs_dict,
                    )
            except Exception:
                _log.warning("slack.resolve_failed", exc_info=True, refs=refs_dict)

        # --- Step 4: LLM enrichment (when enabled and needed) ---
        llm_intent = ""
        llm_change_summary = ""
        llm_people: list[str] = []
        llm_services: list[str] = []
        detection_method = "deterministic"

        settings = get_settings()
        if settings.BRAIN_SLACK_LLM_ENABLED and self._writer:
            try:
                from extractors.slack_extractor.llm_enricher import (
                    enrich_with_llm,
                    should_invoke_llm,
                )

                channel_raw = raw.get("channel") or raw.get("channel_name") or "unknown"
                actor_raw = raw.get("user") or raw.get("user_id") or "unknown"

                if should_invoke_llm(text, refs, ctx.change_id, resolve_confidence):
                    enrichment = await enrich_with_llm(
                        text=text,
                        channel=channel_raw,
                        actor=actor_raw,
                        writer=self._writer,
                        org_id=ctx.org_id,
                        regex_refs=refs,
                    )
                    refs = enrichment.refs
                    refs_dict = refs.to_dict()
                    llm_intent = enrichment.intent
                    llm_change_summary = enrichment.related_change_summary
                    llm_people = enrichment.people
                    llm_services = enrichment.services
                    detection_method = "llm_enriched"

                    _log.info(
                        "slack.llm_enriched",
                        intent=llm_intent,
                        relevance=enrichment.engineering_relevance,
                        refs=refs_dict,
                    )

                    if refs.has_any:
                        try:
                            matches = await resolve_change_ids(
                                writer=self._writer, org_id=ctx.org_id, refs=refs
                            )
                            reference_matches = [
                                {
                                    "change_id": m.change_id,
                                    "confidence": m.confidence,
                                    "reason": m.reason,
                                }
                                for m in matches
                            ]
                            if not ctx.change_id and matches:
                                ctx.change_id = matches[0].change_id
                                resolve_confidence = matches[0].confidence
                                detection_method = "llm_resolved"
                                _log.info(
                                    "slack.llm_resolved_change_id",
                                    change_id=ctx.change_id,
                                    confidence=resolve_confidence,
                                )
                        except Exception:
                            _log.warning("slack.llm_resolve_failed", exc_info=True)
            except Exception:
                _log.warning("slack.llm_enrichment_failed", exc_info=True)

        if resolve_confidence > 0 and detection_method == "deterministic":
            detection_method = "smart_resolve"

        channel = raw.get("channel") or raw.get("channel_name") or "unknown"
        actor = raw.get("user") or raw.get("user_id") or "unknown"
        ts = raw.get("ts") or raw.get("event_ts")
        atom_id = f"disc_{ctx.org_id}_slack_{channel}_{ts}"

        change_id_confidence = 1.0 if ctx.change_id else 0.0
        if resolve_confidence > 0:
            change_id_confidence = resolve_confidence

        payload: dict[str, Any] = {
            "title": f"[#{channel}] {actor}",
            "summary": text[:512],
            "channel": channel,
            "actor": actor,
            "body": text[:2048],
            "thread_root_id": raw.get("thread_ts"),
            "surface": "slack",
        }
        if refs_dict:
            payload["extracted_refs"] = refs_dict
        if reference_matches:
            payload["reference_matches"] = reference_matches
            payload["related_change_ids"] = [
                m["change_id"] for m in reference_matches if m.get("change_id")
            ]
        if llm_intent:
            payload["intent"] = llm_intent
        if llm_change_summary:
            payload["related_change_summary"] = llm_change_summary
        if llm_people:
            payload["mentioned_people"] = llm_people
        if llm_services:
            payload["mentioned_services"] = llm_services

        atoms: list[dict[str, Any]] = [
            {
                "id": atom_id,
                "org_id": ctx.org_id,
                "type": "discussion",
                "schema_version": "atom.v1",
                "source_system": "slack_extractor",
                "detection_method": detection_method,
                "confidence": 1.0,
                "change_id": ctx.change_id,
                "change_id_confidence": change_id_confidence,
                "event_time": _epoch_to_iso(raw.get("event_time")) or _epoch_to_iso(raw.get("ts")) or _now_iso(),
                "payload": payload,
            }
        ]
        if _INCIDENT_CHANNEL_RE.match(channel):
            atoms.append(
                {
                    "id": f"inc_{ctx.org_id}_{channel}_{ts}",
                    "org_id": ctx.org_id,
                    "type": "incident",
                    "schema_version": "atom.v1",
                    "source_system": "slack_extractor",
                    "detection_method": "deterministic",
                    "confidence": 0.85,
                    "change_id": ctx.change_id,
                    "change_id_confidence": change_id_confidence,
                    "event_time": _epoch_to_iso(raw.get("event_time")) or _epoch_to_iso(raw.get("ts")) or _now_iso(),
                    "evidence": text[:512],
                    "payload": {
                        "title": (text[:120] or channel),
                        "summary": text[:1024],
                        "severity": "high",
                        "affected_services": list(raw.get("affected_services") or []),
                        "affected_paths": list(raw.get("affected_paths") or []),
                        "started_at": raw.get("started_at") or _now_iso(),
                        "source": "slack",
                    },
                }
            )
        return ExtractorResult(atoms=atoms)
