"""Governance verdict → GovernanceTraceAtom; policy_create/update → PolicyAtom."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


_VERDICT_KINDS = ("verdict", "policy_check", "ide_hook_verdict")
_POLICY_KINDS = ("policy_create", "policy_update")


class GovernanceExtractor(WebhookExtractor):
    name = "governance_extractor"
    consume_topics = ("raw.governance", "raw.ide")
    pii_allowlist = ("repo", "path", "policy_id", "name", "title", "summary", "body")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        kind = raw.get("kind")

        if kind in _POLICY_KINDS:
            return self._parse_policy(raw, ctx)

        if kind not in _VERDICT_KINDS:
            return ExtractorResult()

        return self._parse_verdict(raw, ctx)

    def _parse_policy(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        """Map a policy_create/policy_update event to a PolicyAtom node."""
        org_id = ctx.org_id
        policy_id = raw.get("policy_id", "unknown")
        atom_id = f"pol_{org_id}_{policy_id}"

        mode = (raw.get("mode") or "monitor").lower()
        enforcement = {"enforce": "block", "monitor": "warn"}.get(mode, "advisory")

        rules = raw.get("rules") or []
        scope_paths = (
            raw.get("scope_paths")
            or raw.get("scope_path_glob")
            or raw.get("scope_path_globs")
            or []
        )
        if isinstance(scope_paths, str):
            scope_paths = [scope_paths]

        rules_summary = "; ".join(
            r.get("pattern", "") if isinstance(r, dict) else str(r)
            for r in rules[:10]
        )

        return ExtractorResult(
            atoms=[
                {
                    "id": atom_id,
                    "org_id": org_id,
                    "type": "policy",
                    "schema_version": "atom.v1",
                    "source_system": "governance_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "event_time": raw.get("updated_at") or raw.get("created_at") or _now_iso(),
                    "evidence": f"Platform governance policy: {raw.get('name', '')}",
                    "payload": {
                        "title": raw.get("name", ""),
                        "summary": raw.get("description", "") or "",
                        "body": rules_summary or None,
                        "enforcement": enforcement,
                        "scope_paths": scope_paths,
                        "scope_path_glob": scope_paths,
                        "references": [],
                        "framework_ids": [],
                        "rules": rules,
                        "priority": raw.get("priority", 0),
                        "mode": mode,
                    },
                }
            ]
        )

    def _parse_verdict(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        """Map a verdict event to a GovernanceTraceAtom node."""
        verdict = (raw.get("verdict") or "warn").lower()
        if verdict not in ("pass", "warn", "block", "skip"):
            verdict = "warn"
        atom_id = (
            raw.get("trace_id")
            or f"gov_{ctx.org_id}_{raw.get('policy_id', '?')}_{int(datetime.now(UTC).timestamp())}"
        )
        return ExtractorResult(
            atoms=[
                {
                    "id": atom_id,
                    "org_id": ctx.org_id,
                    "type": "governance_trace",
                    "schema_version": "atom.v1",
                    "source_system": "governance_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (raw.get("rationale") or raw.get("summary") or "")[
                        :512
                    ],
                    "payload": {
                        "policy_id": raw.get("policy_id", ""),
                        "verdict": verdict,
                        "severity": raw.get("severity", "low"),
                        "actor": raw.get("actor", "unknown"),
                        "surface": raw.get("surface", "ide_hook"),
                        "summary": raw.get("summary", ""),
                        "rationale": raw.get("rationale"),
                        "repo": raw.get("repo"),
                        "paths": raw.get("paths") or [],
                        "pr_number": raw.get("pr_number"),
                        "score": float(raw.get("score", 1.0)),
                        "extras": raw.get("extras") or {},
                    },
                }
            ]
        )
