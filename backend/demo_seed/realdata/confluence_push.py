"""Push industry documentation fixtures into Confluence Cloud."""

from __future__ import annotations

from html import escape
from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import (
    provider_api_base,
    require_unless_dry_run,
    run_cli,
    token_or_placeholder,
)
from demo_seed.realdata.utils import HttpClient, PushResult, idempotency_tag, load_pack


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("system_token", "access_token", "api_token", "token"), "Confluence token", dry_run=dry_run)
    site_url = require_unless_dry_run(
        secret.get("site_url") or secret.get("api_base_url"),
        "Confluence site_url",
        dry_run=dry_run,
        default="https://example.atlassian.net/wiki",
    )
    base_url = provider_api_base(secret, site_url)
    if not base_url.endswith("/wiki"):
        base_url = f"{base_url}/wiki"
    return HttpClient(
        base_url=base_url,
        dry_run=dry_run,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": "application/json"},
    )


def _body(doc: Mapping[str, Any], tag: str) -> str:
    initiatives = ", ".join(doc.get("related_initiatives") or [])
    return (
        f"<p><strong>Demo tag:</strong> {escape(tag)}</p>"
        f"<p><strong>Type:</strong> {escape(str(doc.get('type', 'doc')))}</p>"
        f"<p><strong>Owner:</strong> {escape(str(doc.get('owner', 'unassigned')))}</p>"
        f"<p><strong>Related initiatives:</strong> {escape(initiatives)}</p>"
    )


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create Confluence pages for docs in the industry pack."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="confluence", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    docs = pack.get("docs") or {}
    space_key = require_unless_dry_run(
        secret.get("space_key") or docs.get("space_key"),
        "Confluence space_key",
        dry_run=dry_run,
        default=str(docs.get("space_key") or industry).upper(),
    )

    for doc in docs.get("docs", []):
        doc_id = str(doc.get("id"))
        tag = idempotency_tag(industry, "confluence", doc_id)
        title = f"{doc.get('title')} [{tag}]"
        result.plan("upsert_page", doc_id=doc_id, space_key=space_key, title=title, tag=tag)
        if dry_run:
            continue
        try:
            existing = client.request_json(
                "GET",
                "/rest/api/content",
                params={"spaceKey": space_key, "title": title, "expand": "version"},
            ).get("results", [])
            if existing:
                page = existing[0]
                response = client.request_json(
                    "PUT",
                    f"/rest/api/content/{page['id']}",
                    json_body={
                        "id": page["id"],
                        "type": "page",
                        "title": title,
                        "space": {"key": space_key},
                        "version": {"number": int(page.get("version", {}).get("number", 1)) + 1},
                        "body": {"storage": {"value": _body(doc, tag), "representation": "storage"}},
                    },
                )
                result.record("updated_page", doc_id=doc_id, confluence_id=response.get("id"))
            else:
                response = client.request_json(
                    "POST",
                    "/rest/api/content",
                    json_body={
                        "type": "page",
                        "title": title,
                        "space": {"key": space_key},
                        "body": {"storage": {"value": _body(doc, tag), "representation": "storage"}},
                    },
                )
                result.record("created_page", doc_id=doc_id, confluence_id=response.get("id"))
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("upsert_page", exc, doc_id=doc_id)
    return result.as_dict()


def main() -> int:
    return run_cli(
        provider="confluence",
        category="knowledge_base",
        push_func=push,
        description="Push demo docs into Confluence",
    )


if __name__ == "__main__":
    raise SystemExit(main())
