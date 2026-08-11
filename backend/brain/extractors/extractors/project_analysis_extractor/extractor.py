"""Subscribes to `raw.pa`. Transforms PA JSON into atoms (shadow mode default).

Per V1 plan §12 risk: PA runs in fully shadow mode for V1 — JSON output
untouched; Brain emits in parallel.
"""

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


class ProjectAnalysisExtractor(WebhookExtractor):
    name = "project_analysis_extractor"
    consume_topics = ("raw.pa",)
    pii_allowlist = ("path", "repo", "service", "title")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        result = ExtractorResult()
        run_id = raw.get("run_id") or raw.get("source_run_id")

        # Each PA payload includes lists of services / data_stores / threats /
        # findings. We map them 1:1 to atoms.
        for svc in raw.get("services") or []:
            sid = svc.get("id") or f"svc_{ctx.org_id}_{svc.get('name', '')}"
            criticality = svc.get("criticality")
            if criticality is None and svc.get("tier") in {"tier_0", "tier_1", "tier_2", "tier_3"}:
                criticality = svc.get("tier")
            result.atoms.append(
                {
                    "id": sid,
                    "org_id": ctx.org_id,
                    "type": "service",
                    "schema_version": "atom.v1",
                    "source_system": "project_analysis",
                    "source_run_id": run_id,
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "name": svc.get("name", ""),
                        "repo": svc.get("repo"),
                        "path": svc.get("path"),
                        "language": svc.get("language"),
                        "runtime": svc.get("runtime"),
                        "summary": svc.get("summary"),
                        "tier": svc.get("tier", "internal"),
                        "criticality": criticality,
                    },
                }
            )

        for store in raw.get("data_stores") or []:
            result.atoms.append(
                {
                    "id": store.get("id") or f"ds_{ctx.org_id}_{store.get('name', '')}",
                    "org_id": ctx.org_id,
                    "type": "data_store",
                    "schema_version": "atom.v1",
                    "source_system": "project_analysis",
                    "source_run_id": run_id,
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "name": store.get("name", ""),
                        "kind": store.get("kind", "other"),
                        "contains_pii": bool(store.get("contains_pii")),
                        "encryption_at_rest": bool(
                            store.get("encryption_at_rest", True)
                        ),
                        "summary": store.get("summary"),
                    },
                }
            )

        for tb in raw.get("trust_boundaries") or []:
            result.atoms.append(
                {
                    "id": tb.get("id") or f"tb_{ctx.org_id}_{tb.get('name', '')}",
                    "org_id": ctx.org_id,
                    "type": "trust_boundary",
                    "schema_version": "atom.v1",
                    "source_system": "project_analysis",
                    "source_run_id": run_id,
                    "detection_method": "deterministic",
                    "confidence": 0.95,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "name": tb.get("name", ""),
                        "kind": tb.get("kind", "network"),
                        "summary": tb.get("summary"),
                        "upstream_service": tb.get("upstream"),
                        "downstream_service": tb.get("downstream"),
                    },
                }
            )

        for thr in raw.get("threats") or []:
            result.atoms.append(
                {
                    "id": thr.get("id")
                    or f"thr_{ctx.org_id}_{thr.get('title', '')[:30]}",
                    "org_id": ctx.org_id,
                    "type": "threat",
                    "schema_version": "atom.v1",
                    "source_system": "project_analysis",
                    "source_run_id": run_id,
                    "detection_method": "llm",
                    "confidence": float(thr.get("confidence", 0.6)),
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (thr.get("evidence") or thr.get("rationale") or "")[
                        :512
                    ],
                    "payload": {
                        "title": thr.get("title", ""),
                        "severity": thr.get("severity", "medium"),
                        "cwe_id": thr.get("cwe_id"),
                        "mitre_technique_id": thr.get("mitre_id"),
                        "affected_repo": thr.get("repo"),
                        "affected_path": thr.get("path"),
                        "summary": thr.get("summary", ""),
                        "suggested_remediation": thr.get("remediation"),
                    },
                }
            )

        return result
