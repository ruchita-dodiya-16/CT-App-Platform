"""Intent router unit tests (plan §4.7).

Covers each routing rule in
:mod:`services.brain_bridge.intent_router` so future edits can't
silently change a strategy assignment without flagging a test.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from services.brain_bridge import intent_router as ir


# ─────────────────────────────────────────────────────────────────────────────
# Heuristic routing
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "question, expected_strategy",
    [
        # Compliance keywords.
        ("Are we SOC2 ready?", "compliance_evidence"),
        ("What's our ISO 27001 evidence story?", "compliance_evidence"),
        ("EU AI Act control coverage", "compliance_evidence"),
        ("Show audit trail for prod deploys", "compliance_evidence"),
        # "why" + change reference.
        ("Why did we ship #4231?", "change_view"),
        ("why does chg_abc123 keep failing CI?", "change_view"),
        # Ownership.
        ("who owns auth-service?", "slack_qa"),
        ("owner of billing module", "slack_qa"),
        # Findings.
        ("findings on api-gateway", "slack_qa"),
        ("threats in onboarding flow", "slack_qa"),
        ("vulnerabilities in user-svc", "slack_qa"),
        # Similar.
        ("similar to last week's outage", "slack_qa"),
        ("anything like a stuck migration?", "slack_qa"),
        # Ship-now.
        ("can I ship this right now?", "ship_now"),
        ("ship now", "ship_now"),
        ("safe to deploy?", "ship_now"),
        # Design history.
        ("Why does this code use eventual consistency?", "design_history"),
        ("design history of payment splitter", "design_history"),
        ("ADR for tenant isolation", "design_history"),
        ("RFC for queue choice", "design_history"),
        # Incident response.
        ("what broke yesterday in checkout?", "incident_response"),
        ("incident on payments", "incident_response"),
        ("outage in api gateway", "incident_response"),
        # Expert finder.
        ("expert on neo4j?", "expert_finder"),
        ("who knows the billing schema?", "expert_finder"),
        ("who should review my PR?", "expert_finder"),
        # Org context.
        ("OKR for this quarter", "org_context"),
        ("are we on track for Q3?", "org_context"),
        ("cost of running prod", "org_context"),
        ("customer impact of latency", "org_context"),
        # PR value.
        ("is this PR safe to merge?", "pr_value"),
        ("review this PR", "pr_value"),
        # Fallback.
        ("just tell me something interesting", "brain_query"),
    ],
)
def test_router_picks_expected_strategy(question, expected_strategy):
    decision = ir.route(question=question)
    assert decision.strategy == expected_strategy, (
        f"q={question!r} → {decision.strategy} (rule={decision.matched_rule})"
    )


# ─────────────────────────────────────────────────────────────────────────────
# intent_hint always wins
# ─────────────────────────────────────────────────────────────────────────────
def test_intent_hint_overrides_heuristic():
    # Heuristic would pick ship_now, but the hint pins us to design_history.
    d = ir.route(question="can I ship?", intent_hint="design_history")
    assert d.strategy == "design_history"
    assert d.matched_rule == "intent_hint"


def test_intent_hint_aliases_resolve():
    d = ir.route(question="anything", intent_hint="design-history")
    assert d.strategy == "design_history"


def test_intent_hint_auto_falls_back_to_heuristic():
    d = ir.route(question="ship now", intent_hint="auto")
    assert d.strategy == "ship_now"


# ─────────────────────────────────────────────────────────────────────────────
# Context can supply a change reference even when the question doesn't
# ─────────────────────────────────────────────────────────────────────────────
def test_change_ref_via_context_pr():
    d = ir.route(question="why is this slow?", context={"pr": "owner/repo#321"})
    assert d.strategy == "change_view"


def test_change_ref_via_context_change_id():
    d = ir.route(question="why?", context={"change_id": "chg_abc123"})
    assert d.strategy == "change_view"


def test_change_ref_requires_why_keyword():
    # A generic update with no artifact/status/change wording should not force change_view.
    d = ir.route(question="hello update", context={"pr": "owner/repo#321"})
    assert d.strategy != "change_view"


@pytest.mark.parametrize(
    "question",
    [
        "status update",
        "what artifacts are connected?",
        "summarize the linked sources",
        "list change context",
    ],
)
def test_change_context_questions_use_change_view(question):
    d = ir.route(question=question, context={"change_id": "chg_abc123"})
    assert d.strategy == "change_view"


# ─────────────────────────────────────────────────────────────────────────────
# Overlay inputs are merged correctly
# ─────────────────────────────────────────────────────────────────────────────
def test_compliance_overlay_carries_kind():
    d = ir.route(question="SOC2 readiness?")
    merged = d.merge_inputs({"org_id": 1})
    assert merged["kind"] == "nl_answer"
    assert merged["org_id"] == 1


def test_slack_qa_overlay_carries_intent():
    d = ir.route(question="who owns the auth flow?")
    merged = d.merge_inputs({})
    assert merged["intent"] == "ownership"


def test_list_strategies_includes_fallback_and_all_fusion():
    strategies = set(ir.list_strategies())
    expected = {
        "compliance_evidence",
        "change_view",
        "slack_qa",
        "ship_now",
        "design_history",
        "incident_response",
        "expert_finder",
        "org_context",
        "pr_value",
        "brain_query",
    }
    assert expected.issubset(strategies)


# ─────────────────────────────────────────────────────────────────────────────
# Edge cases
# ─────────────────────────────────────────────────────────────────────────────
def test_empty_question_routes_to_fallback():
    d = ir.route(question="")
    assert d.strategy == "brain_query"


def test_compliance_word_bounded():
    # "socket" should NOT match "soc2".
    d = ir.route(question="socket leak in prod")
    assert d.strategy != "compliance_evidence"
