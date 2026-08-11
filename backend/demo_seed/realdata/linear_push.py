"""Push industry ticket fixtures into Linear."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import (
    provider_api_base,
    require_unless_dry_run,
    run_cli,
    token_or_placeholder,
)
from demo_seed.realdata.utils import HttpClient, PushResult, compact_text, idempotency_tag, load_pack

LINEAR_GRAPHQL = "https://api.linear.app/graphql"

ISSUE_CREATE = """
mutation DemoIssueCreate($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { id identifier title url } }
}
"""


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("access_token", "api_key", "token"), "Linear API token", dry_run=dry_run)
    return HttpClient(
        base_url=provider_api_base(secret, LINEAR_GRAPHQL),
        dry_run=dry_run,
        headers={"Authorization": token, "Content-Type": "application/json"},
    )


def _priority(value: Any) -> int:
    priorities = {"urgent": 1, "critical": 1, "high": 2, "medium": 3, "low": 4}
    return priorities.get(str(value or "").lower(), 3)


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create Linear issues for tickets in the industry pack."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="linear", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    team_id = require_unless_dry_run(
        secret.get("default_team_id") or secret.get("team_id"),
        "Linear default_team_id",
        dry_run=dry_run,
        default="dry-run-team",
    )

    for ticket in (pack.get("tickets") or {}).get("tickets", []):
        key = ticket.get("key")
        tag = idempotency_tag(industry, "linear", str(key))
        title = f"[{tag}] {key}: {ticket.get('title')}"
        description = "\n".join(
            [
                f"Demo ticket key: {key}",
                f"Owner: {ticket.get('owner', 'unassigned')}",
                f"Status fixture: {ticket.get('status', 'unknown')}",
                f"Repos: {', '.join(ticket.get('repo_ids') or [])}",
            ]
        )
        body = {
            "query": ISSUE_CREATE,
            "variables": {
                "input": {
                    "teamId": team_id,
                    "title": title,
                    "description": compact_text(description, 2000),
                    "priority": _priority(ticket.get("priority")),
                }
            },
        }
        result.plan("create_issue", key=key, team_id=team_id, tag=tag, title=title)
        if dry_run:
            continue
        try:
            response = client.request_json("POST", "", json_body=body)
            if response.get("errors"):
                raise RuntimeError(response["errors"][0].get("message", "Linear GraphQL error"))
            issue = ((response.get("data") or {}).get("issueCreate") or {}).get("issue") or {}
            result.record("created_issue", key=key, identifier=issue.get("identifier"), url=issue.get("url"))
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("create_issue", exc, key=key)
    return result.as_dict()


def main() -> int:
    return run_cli(provider="linear", category="ticket_orchestration", push_func=push, description="Push demo tickets into Linear")


if __name__ == "__main__":
    raise SystemExit(main())
