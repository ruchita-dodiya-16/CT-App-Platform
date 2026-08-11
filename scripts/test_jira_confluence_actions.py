#!/usr/bin/env python3
"""
Live integration actions for connected Jira + Confluence on localhost.

Run inside backend container (has DB + plugin registry):
  docker cp scripts/test_jira_confluence_actions.py backend:/tmp/
  docker exec -w /app backend python3 /tmp/test_jira_confluence_actions.py

Or from repo root if PYTHONPATH includes backend:
  ORG_ID=2 python scripts/test_jira_confluence_actions.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone

ORG_ID = int(os.environ.get("ORG_ID", "2"))
CREATE_JIRA_TEST_ISSUE = os.environ.get("CREATE_JIRA_TEST_ISSUE", "1") == "1"


def _section(title: str) -> None:
    print(f"\n{'=' * 60}")
    print(title)
    print('=' * 60)


def _ok(msg: str, detail: str = "") -> None:
    print(f"  OK   {msg}")
    if detail:
        print(f"       {detail}")


def _fail(msg: str, detail: str = "") -> None:
    print(f"  FAIL {msg}")
    if detail:
        print(f"       {detail}")


async def run() -> int:
    # Ensure plugins discovered when run outside container
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
    from plugins.registry import PluginRegistry

    PluginRegistry.discover_and_register()

    from plugins.ticket_orchestration.jira.plugin import plugin as jira
    from plugins.knowledge_base.confluence.plugin import plugin as confluence

    failures = 0
    verify_actions: list[str] = []

    _section(f"Jira integration actions (org_id={ORG_ID})")

    jira_health = await jira.health_check(ORG_ID)
    if jira_health.get("healthy"):
        _ok("Health check", json.dumps(jira_health))
        verify_actions.append(
            f"Jira: Settings → Integrations shows connected site "
            f"'{jira_health.get('integration_identifier')}'"
        )
    else:
        failures += 1
        _fail("Health check", json.dumps(jira_health))

    try:
        projects = await jira.list_projects(ORG_ID)
        _ok(f"List projects ({len(projects)} found)", ", ".join(p["key"] for p in projects[:5]))
        verify_actions.append("Jira: Confirm project keys above match your Jira site projects")
    except Exception as exc:
        failures += 1
        _fail("List projects", str(exc))

    try:
        issues = await jira.search_issues(ORG_ID, "ORDER BY created DESC")
        sample = issues[:3] if issues else []
        _ok(f"Search issues ({len(issues)} total)", ", ".join(i.get("key", "?") for i in sample))
        verify_actions.append("Jira: Open one of the listed issue keys in Jira Cloud and confirm it loads")
    except Exception as exc:
        failures += 1
        _fail("Search issues", str(exc))

    created_key = None
    if CREATE_JIRA_TEST_ISSUE and projects:
        project_key = projects[0]["key"]
        summary = f"[CognitivTrust Test] Connection verify {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
        try:
            created = await jira.create_ticket(ORG_ID, project_key, summary, issue_type="Task")
            created_key = created.get("key")
            _ok(f"Create test issue {created_key}", f"project={project_key} summary={summary[:60]}...")
            verify_actions.append(
                f"Jira: Find issue {created_key} in project {project_key} — "
                f"reporter should be the Atlassian user who connected Jira"
            )
        except Exception as exc:
            failures += 1
            _fail("Create test issue", str(exc))

    _section(f"Confluence integration actions (org_id={ORG_ID})")

    conf_health = await confluence.health_check(ORG_ID)
    if conf_health.get("healthy"):
        _ok("Health check", json.dumps(conf_health))
        verify_actions.append(
            f"Confluence: Settings → Integrations shows connected site "
            f"'{conf_health.get('integration_identifier')}'"
        )
    else:
        failures += 1
        _fail("Health check", json.dumps(conf_health))

    try:
        spaces = await confluence.list_spaces(ORG_ID)
        _ok(f"List spaces ({len(spaces)} found)", ", ".join(f"{s['key']}:{s['name']}" for s in spaces[:5]))
        verify_actions.append("Confluence: Confirm space keys/names above match your Confluence site")
    except Exception as exc:
        failures += 1
        _fail("List spaces", str(exc))

    try:
        pages = await confluence.search_pages(ORG_ID, "a", limit=5)
        _ok(f"Search pages ({len(pages)} results)", ", ".join(p.get("title", "?")[:40] for p in pages[:3]))
        verify_actions.append("Confluence: Open one of the listed page titles in Confluence and confirm it loads")
    except Exception as exc:
        failures += 1
        _fail("Search pages", str(exc))

    _section("What to verify manually")
    for i, action in enumerate(verify_actions, 1):
        print(f"  {i}. {action}")

    if created_key:
        print(f"\n  Optional cleanup: delete or close Jira issue {created_key} after verification.")

    print()
    if failures:
        print(f"Result: {failures} action(s) failed")
        return 1
    print("Result: all live actions succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
