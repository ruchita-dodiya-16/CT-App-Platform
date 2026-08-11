"""Push industry documentation fixtures into Notion."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import (
    provider_api_base,
    require_unless_dry_run,
    run_cli,
    token_or_placeholder,
)
from demo_seed.realdata.utils import HttpClient, PushResult, compact_text, idempotency_tag, load_pack

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("access_token", "token"), "Notion access token", dry_run=dry_run)
    return HttpClient(
        base_url=provider_api_base(secret, NOTION_API),
        dry_run=dry_run,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Notion-Version": str(secret.get("notion_version") or NOTION_VERSION),
        },
    )


def _paragraph(text: str) -> dict[str, Any]:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}}


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create Notion pages for docs in the industry pack."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="notion", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    parent_page_id = require_unless_dry_run(
        secret.get("default_parent_page_id") or secret.get("parent_page_id"),
        "Notion parent page id",
        dry_run=dry_run,
        default="dry-run-parent",
    )

    for doc in (pack.get("docs") or {}).get("docs", []):
        doc_id = str(doc.get("id"))
        tag = idempotency_tag(industry, "notion", doc_id)
        title = f"{doc.get('title')} [{tag}]"
        children = [
            _paragraph(f"Demo tag: {tag}"),
            _paragraph(f"Type: {doc.get('type', 'doc')}"),
            _paragraph(f"Owner: {doc.get('owner', 'unassigned')}"),
            _paragraph(f"Related initiatives: {', '.join(doc.get('related_initiatives') or [])}"),
        ]
        result.plan("create_page", doc_id=doc_id, parent_page_id=parent_page_id, title=title, tag=tag)
        if dry_run:
            continue
        try:
            response = client.request_json(
                "POST",
                "/pages",
                json_body={
                    "parent": {"page_id": parent_page_id},
                    "properties": {"title": {"title": [{"text": {"content": compact_text(title, 2000)}}]}},
                    "children": children,
                },
            )
            result.record("created_page", doc_id=doc_id, notion_id=response.get("id"), url=response.get("url"))
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("create_page", exc, doc_id=doc_id)
    return result.as_dict()


def main() -> int:
    return run_cli(provider="notion", category="knowledge_base", push_func=push, description="Push demo docs into Notion")


if __name__ == "__main__":
    raise SystemExit(main())
