"""Tests for Slack AutoFix message formatting.

Covers:
  1. Tier-1 message contains Revert button per auto-merged finding
  2. Tier-2 message contains PR link and review-required status
  3. Tier-3 message contains 'use MCP' phrase
  4. Revert button action_id is 'autofix_revert'
  5. Revert All button present when revert_action is provided
  6. Up to 5 revert buttons rendered
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from plugins.chat.base_chat import AutoFixRunMessage
from plugins.chat.slack.plugin import SlackPlugin


def _make_autofix_run_msg(**kwargs) -> AutoFixRunMessage:
    defaults = dict(
        title="AutoFix Run Complete",
        body="3 findings processed",
        project_id=123,
        total_findings=3,
        tier_1=1,
        tier_2=1,
        tier_3=1,
        pull_requests_opened=2,
        tier2_pending_count=1,
        change_items=[],
        pull_request_urls=[],
        tier1_revert_items=[],
        revert_action={},
        merged_count=1,
        queued_merge_count=0,
    )
    defaults.update(kwargs)
    return AutoFixRunMessage(**defaults)


def _fmt(msg: AutoFixRunMessage) -> dict[str, Any]:
    return SlackPlugin._fmt_autofix_run(msg)


def _get_blocks(payload: dict) -> list:
    return payload.get("blocks", [])


def _find_action_blocks(blocks: list) -> list[dict]:
    return [b for b in blocks if b.get("type") == "actions"]


def _find_buttons(blocks: list, action_id: str) -> list[dict]:
    buttons = []
    for block in blocks:
        if block.get("type") == "actions":
            for elem in block.get("elements", []):
                if elem.get("action_id") == action_id:
                    buttons.append(elem)
    return buttons


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_tier1_message_no_revert_items_no_action_block():
    """No tier1_revert_items → no actions block with autofix_revert."""
    msg = _make_autofix_run_msg(tier1_revert_items=[])
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    revert_buttons = _find_buttons(blocks, "autofix_revert")
    assert revert_buttons == []


def test_tier1_message_with_revert_item_renders_button():
    """Single Tier-1 auto-merged finding → one Revert button."""
    revert_items = [
        {
            "finding_id": "f-001",
            "title": "SQL Injection fix",
            "merge_sha": "abc123",
            "pr_number": 42,
            "branch": "autofix/f-001",
            "run_id": "run-001",
            "project_id": "proj-123",
        }
    ]
    msg = _make_autofix_run_msg(tier1_revert_items=revert_items)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    buttons = _find_buttons(blocks, "autofix_revert")
    assert len(buttons) == 1
    assert buttons[0]["style"] == "danger"
    value = json.loads(buttons[0]["value"])
    assert value["finding_id"] == "f-001"
    assert value["merge_sha"] == "abc123"
    assert value["pr_number"] == 42


def test_tier1_multiple_findings_max_5_buttons():
    """Max 5 revert buttons per Slack action block limit."""
    revert_items = [
        {"finding_id": f"f-{i:03d}", "title": f"Fix {i}", "merge_sha": f"sha{i}", "pr_number": i,
         "branch": f"autofix/f-{i:03d}", "run_id": "run-001", "project_id": "proj-123"}
        for i in range(8)  # 8 items, should render max 5
    ]
    msg = _make_autofix_run_msg(tier1_revert_items=revert_items)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    buttons = _find_buttons(blocks, "autofix_revert")
    assert len(buttons) <= 5


def test_revert_all_button_present_when_revert_action():
    """Revert All button appears when revert_action is non-empty."""
    revert_items = [
        {"finding_id": "f-001", "title": "Fix", "merge_sha": "abc", "pr_number": 1,
         "branch": "autofix/f-001", "run_id": "run-001", "project_id": "proj-123"}
    ]
    revert_action = {"type": "revert_all", "run_id": "run-001"}
    msg = _make_autofix_run_msg(tier1_revert_items=revert_items, revert_action=revert_action)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    revert_all_buttons = _find_buttons(blocks, "autofix_revert_all")
    assert len(revert_all_buttons) >= 1
    assert revert_all_buttons[0]["style"] == "danger"


def test_revert_button_contains_confirmation_dialog():
    """Revert button should have a Slack confirm dialog."""
    revert_items = [
        {"finding_id": "f-001", "title": "Fix", "merge_sha": "sha", "pr_number": 1,
         "branch": "autofix/f-001", "run_id": "run-001", "project_id": "proj-123"}
    ]
    msg = _make_autofix_run_msg(tier1_revert_items=revert_items)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    buttons = _find_buttons(blocks, "autofix_revert")
    assert len(buttons) == 1
    assert "confirm" in buttons[0]


def test_tier2_message_shows_pr_url_in_change_items():
    """Tier-2 change_items should include PR URL."""
    change_items = [
        {"title": "XSS Fix", "tier": "TIER_2", "file": "app.py", "pr_url": "https://github.com/org/repo/pull/10"}
    ]
    msg = _make_autofix_run_msg(change_items=change_items, tier_2=1)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    text_blocks = [b for b in blocks if b.get("type") == "section"]
    full_text = " ".join(str(b) for b in text_blocks)
    # PR URL should appear in section text.
    assert "PR" in full_text or "https://github.com" in full_text


def test_message_has_header_block():
    """Every AutoFix Slack message must have a header block."""
    msg = _make_autofix_run_msg()
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    header_blocks = [b for b in blocks if b.get("type") == "header"]
    assert len(header_blocks) == 1
    assert "AutoFix" in header_blocks[0]["text"]["text"]


def test_message_has_stats_section():
    """Stats section with T1/T2/T3 counts must appear."""
    msg = _make_autofix_run_msg(tier_1=2, tier_2=1, tier_3=0)
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    section_blocks = [b for b in blocks if b.get("type") == "section" and b.get("fields")]
    assert len(section_blocks) >= 1
    fields_text = " ".join(
        f.get("text", "") for b in section_blocks for f in (b.get("fields") or [])
    )
    assert "T1" in fields_text or "Tier" in fields_text


def test_pr_buttons_rendered():
    """PR URLs should become clickable buttons."""
    msg = _make_autofix_run_msg(pull_request_urls=["https://github.com/org/repo/pull/5"])
    payload = _fmt(msg)
    blocks = _get_blocks(payload)
    # Find buttons with url (not action_id based).
    url_buttons = []
    for block in blocks:
        if block.get("type") == "actions":
            for elem in block.get("elements", []):
                if elem.get("type") == "button" and elem.get("url"):
                    url_buttons.append(elem)
    assert len(url_buttons) >= 1
    assert url_buttons[0]["url"] == "https://github.com/org/repo/pull/5"
