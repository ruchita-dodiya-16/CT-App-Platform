"""Push industry ticket fixtures into Jira Cloud."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import (
    provider_api_base,
    require_unless_dry_run,
    run_cli,
    token_or_placeholder,
)
from demo_seed.realdata.utils import HttpClient, PushResult, compact_text, idempotency_tag, load_pack


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("system_token", "access_token", "api_token", "token"), "Jira token", dry_run=dry_run)
    site_url = require_unless_dry_run(
        secret.get("site_url") or secret.get("api_base_url"),
        "Jira site_url",
        dry_run=dry_run,
        default="https://example.atlassian.net",
    )
    return HttpClient(
        base_url=provider_api_base(secret, site_url),
        dry_run=dry_run,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": "application/json"},
    )


def _description(ticket: Mapping[str, Any], tag: str) -> dict[str, Any]:
    text = "\n".join(
        [
            f"Demo tag: {tag}",
            f"Fixture key: {ticket.get('key')}",
            f"Owner: {ticket.get('owner', 'unassigned')}",
            f"Status fixture: {ticket.get('status', 'unknown')}",
            f"Repos: {', '.join(ticket.get('repo_ids') or [])}",
        ]
    )
    return {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": compact_text(text, 2000)}]}],
    }


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create Jira issues for tickets in the industry pack."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="jira", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    tickets = pack.get("tickets") or {}
    project_key = require_unless_dry_run(
        secret.get("project_key") or tickets.get("project_key"),
        "Jira project_key",
        dry_run=dry_run,
        default=str(tickets.get("project_key") or industry).upper(),
    )

    for ticket in tickets.get("tickets", []):
        key = ticket.get("key")
        tag = idempotency_tag(industry, "jira", str(key))
        summary = f"[{tag}] {key}: {ticket.get('title')}"
        result.plan("create_issue", key=key, project_key=project_key, tag=tag, summary=summary)
        if dry_run:
            continue
        try:
            response = client.request_json(
                "POST",
                "/rest/api/3/issue",
                json_body={
                    "fields": {
                        "project": {"key": project_key},
                        "summary": summary,
                        "description": _description(ticket, tag),
                        "issuetype": {"name": secret.get("issue_type") or "Task"},
                    }
                },
            )
            result.record("created_issue", fixture_key=key, jira_key=response.get("key"), id=response.get("id"))
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("create_issue", exc, key=key)
    return result.as_dict()


def main() -> int:
    return run_cli(provider="jira", category="ticket_orchestration", push_func=push, description="Push demo tickets into Jira")


if __name__ == "__main__":
    raise SystemExit(main())
