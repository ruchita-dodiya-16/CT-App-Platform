"""Azure DevOps webhook extractor."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)
from extractors.change_correlator.id_minter import CHANGE_ID_HTML_RE, CHANGE_ID_TOKEN_RE


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class AzureDevOpsExtractor(WebhookExtractor):
    name = "azure_devops_extractor"
    consume_topics = ("raw.ado",)
    pii_allowlist = ("repo", "branch", "ref")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        result = ExtractorResult()
        kind = raw.get("kind") or raw.get("eventType")

        if not ctx.change_id:
            body = raw.get("description") or raw.get("body") or ""
            ref = raw.get("sourceRefName") or raw.get("ref") or ""
            for source in (body, ref):
                m = CHANGE_ID_HTML_RE.search(source) or CHANGE_ID_TOKEN_RE.search(source)
                if m:
                    ctx.change_id = m.group(1)
                    break

        repo = raw.get("repository", {}).get("name") or raw.get("repo")
        org_id = ctx.org_id

        if kind in ("git.pullrequest.created", "pr_open"):
            pr = raw.get("resource") or raw
            result.atoms.append(
                {
                    "id": f"dec_{org_id}_pr_ado_{repo}_{pr.get('pullRequestId') or pr.get('id')}",
                    "org_id": org_id,
                    "type": "decision",
                    "schema_version": "atom.v1",
                    "source_system": "azure_devops_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (pr.get("title") or "")[:512],
                    "payload": {
                        "title": pr.get("title", ""),
                        "summary": pr.get("title", ""),
                        "rationale": (pr.get("description") or "")[:1024],
                        "alternatives_considered": [],
                        "actor": (pr.get("createdBy") or {}).get("uniqueName")
                        or "unknown",
                        "repo": repo,
                        "pr_number": pr.get("pullRequestId"),
                        "pr_url": pr.get("url"),
                        "files": list(raw.get("files") or []),
                        "kind": "pr_open",
                    },
                }
            )

        if kind in ("ms.vss-code.git-pullrequest-comment-event", "pr_review"):
            comment = raw.get("resource") or raw
            result.atoms.append(
                {
                    "id": f"rev_ado_{org_id}_{repo}_{comment.get('id', '?')}",
                    "org_id": org_id,
                    "type": "review",
                    "schema_version": "atom.v1",
                    "source_system": "azure_devops_extractor",
                    "detection_method": "deterministic",
                    "confidence": 1.0,
                    "change_id": ctx.change_id,
                    "change_id_confidence": 1.0 if ctx.change_id else 0.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "payload": {
                        "reviewer": (comment.get("author") or {}).get(
                            "uniqueName", "unknown"
                        ),
                        "verdict": "comment",
                        "summary": (comment.get("content") or "")[:512],
                        "repo": repo,
                        "pr_number": comment.get("pullRequestId"),
                        "is_human": True,
                    },
                }
            )

        return result
