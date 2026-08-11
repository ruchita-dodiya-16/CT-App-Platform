"""Plan §5 / Phase 2B regression tests.

Each MCP security tool must:

1. *Consume* a typed ``BrainContextBundle`` slice — not just fetch it.
   We assert this by stubbing the Brain fetcher to return a synthetic
   bundle whose markers must show up in the LLM prompt or response
   envelope. Pure "we called Brain" assertions would silently pass
   even if the wiring regressed back to fetch-and-drop.

2. Emit a ``GovernanceTraceAtom`` on verdict via
   :func:`fork_emit_governance_verdict`. We stub the bridge helper and
   assert the route invoked it with the expected ``surface`` /
   ``verdict``.

The tests intentionally avoid the full LLM path — we stub the agent
runners so the route can produce a deterministic verdict. Bundle
shaping happens in :mod:`services.mcp_security.brain_context` which
has its own unit tests; here we only verify wiring.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import HTTPException as _HTTPException
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "wiring@test.com",
    "user_name": "Wiring Tester",
    "roles": [],
    "org_id": 4242,
    "org_role": "owner",
}


class _FakeMember:
    role = "owner"
    is_active = True


def _override_user():
    return FAKE_USER


@pytest.fixture
def auth_client():
    client = TestClient(app)
    app.dependency_overrides[get_current_user] = _override_user
    with (
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=_FakeMember(),
        ),
    ):
        yield client
    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Synthetic brain summaries — same shape as
# ``BrainContextSummaryModel`` / ``brain_context._summarise_bundle``.
# ---------------------------------------------------------------------------


def _summary_with_markers() -> dict[str, Any]:
    """Build a non-empty Brain summary keyed off the BUNDLE_MARKER string.

    Every block carries a unique marker so a test can assert which
    bucket actually reached the LLM prompt / response envelope.
    """
    return {
        "available": True,
        "items_count": 12,
        "decisions": [
            {
                "id": "atom_dec_1",
                "type": "decision",
                "summary": "BUNDLE_MARKER_DEC last week we ruled this out",
            }
        ],
        "threats": [
            {
                "id": "atom_threat_1",
                "type": "threat",
                "category": "broken_object_auth",
                "summary": "BUNDLE_MARKER_THREAT",
                "payload": {
                    "category": "broken_object_auth",
                    "suggested_remediation": "BUNDLE_MARKER_REMEDIATION enforce row-level auth",
                },
            }
        ],
        "policies": [
            {
                "id": "atom_pol_1",
                "type": "policy",
                "summary": "BUNDLE_MARKER_POL must encrypt PII",
            }
        ],
        "related_changes": [],
        "related_files": [],
        "discussions": [],
        "prior_agent_attempts": [],
        "risk_signals": {
            "scope": "org",
            "repo": None,
            "window_days": 30,
            "changes_30d": 0,
            "threats_30d": 0,
            "band": "low",
        },
        "compliance_frameworks": [],
        "dep_advisories": [],
        "code_owners": [],
        "recent_incidents": [],
        "test_coverage": [],
        "hot_paths": [],
        "adrs": [
            {
                "id": "atom_adr_1",
                "type": "adr",
                "summary": "BUNDLE_MARKER_ADR no direct PII access",
            }
        ],
        "rfcs": [],
        "patterns": [
            {
                "id": "atom_pat_1",
                "type": "pattern",
                "summary": "BUNDLE_MARKER_PATTERN good auth helper",
                "payload": {
                    "name": "auth_check_helper",
                    "summary": "Always go through require_authz()",
                    "good_example": "BUNDLE_MARKER_GOOD_EXAMPLE require_authz(actor, obj)",
                },
            }
        ],
        "antipatterns": [
            {
                "id": "atom_anti_1",
                "type": "antipattern",
                "summary": "BUNDLE_MARKER_ANTI never trust User-Agent",
            }
        ],
        "library_recommendations": [],
        "data_classifications": [
            {
                "id": "atom_dc_1",
                "type": "data_classification",
                "summary": "BUNDLE_MARKER_DC PHI in this path",
            }
        ],
        "commitments": [
            {
                "id": "atom_cmt_1",
                "type": "commitment",
                "summary": "BUNDLE_MARKER_CMT SOC2 control X",
            }
        ],
        "defensive_techniques": [],
        "policy_exceptions": [
            {
                "id": "atom_pe_1",
                "type": "policy_exception",
                "summary": "BUNDLE_MARKER_PE waiver until Q3",
            }
        ],
        "on_call": [
            {
                "id": "atom_oc_1",
                "type": "on_call",
                "summary": "BUNDLE_MARKER_OC alice@",
            }
        ],
        "live_activity": [
            {
                "id": "atom_la_1",
                "type": "live_activity",
                "summary": "BUNDLE_MARKER_LA bob editing same file",
            }
        ],
        "secret_leaks": [],
        "licenses": [],
        "typed_bundle": None,
        "meta": {},
    }


def test_brain_summary_includes_ranked_developer_guidance():
    from services.mcp_security.brain_context import _summarise_bundle

    summary = _summarise_bundle(
        {
            "degraded": True,
            "items": [
                {
                    "id": "threat-1",
                    "type": "threat",
                    "summary": "Webhook replay is possible without signature verification",
                    "source_system": "threat_model",
                },
                {
                    "id": "decision-1",
                    "type": "decision",
                    "summary": "Use the shared webhook verifier before mutating orders",
                    "source_system": "adr",
                },
            ],
            "extras": {
                "signals": {
                    "recent_incidents": [
                        {
                            "atom_id": "incident-1",
                            "summary": "Stripe webhook replay attack in staging",
                            "severity": "high",
                        }
                    ],
                    "code_owners": [{"name": "Payments Team"}],
                    "risk_signals": {"band": "high", "changes_30d": 4, "threats_30d": 2},
                }
            },
        },
        repo="jimil-ct/brain-payment-api",
        latency_ms=12,
        available=True,
    )

    guidance = summary["developer_guidance"]
    assert guidance["status"] == "degraded"
    assert "degraded" in guidance["summary"]
    assert guidance["top_signals"][0]["kind"] == "incident"
    assert "Stripe webhook replay" in guidance["top_signals"][0]["summary"]
    assert any("plan/diff review" in action for action in guidance["recommended_actions"])
    assert "Do not enumerate empty buckets" in guidance["presentation"]


def test_brain_summary_guidance_is_safe_when_unavailable():
    from services.mcp_security.brain_context import _summarise_bundle

    summary = _summarise_bundle(
        None,
        repo=None,
        latency_ms=0,
        available=False,
    )

    guidance = summary["developer_guidance"]
    assert guidance["status"] == "unavailable"
    assert guidance["top_signals"] == []
    assert "Do not block on Brain availability" in guidance["recommended_actions"]


# ---------------------------------------------------------------------------
# 1. secure_intent — bundle.compliance + bundle.ownership.live_activity
#    must end up in the rendered brief; verdict must emit governance trace.
# ---------------------------------------------------------------------------


def test_secure_intent_consumes_compliance_and_live_activity(
    auth_client, stub_run_json_agent, tmp_workspace
):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["user→backend"],
            "object_id_in_path": True,
        },
    )
    captured: list[dict] = []
    with (
        patch(
            "services.mcp_security.intent_service.fetch_brain_context",
            return_value=_summary_with_markers(),
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: captured.append(dict(payload)),
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/intent",
            json={"task": "test intent", "files_touched": ["src/app/file.py"]},
        )

    assert resp.status_code == 200
    body = resp.json()

    # 1a. typed bundle slices appear in the rendered brief.
    brief = body["brief_text"]
    assert "BUNDLE_MARKER_PE" in brief, brief
    assert "BUNDLE_MARKER_DC" in brief, brief
    assert "BUNDLE_MARKER_LA" in brief, brief

    # 1b. governance trace fired with surface=mcp.secure_intent.
    assert captured, "no GovernanceTraceAtom emitted"
    emit = captured[-1]
    assert emit["surface"] == "mcp.secure_intent"
    assert emit["kind"] == "verdict"


# ---------------------------------------------------------------------------
# 2. secure_plan_check — bundle.security.architecture_rules /
#    bundle.history.pattern / antipattern / bundle.compliance must reach the
#    LLM prompt; suggested_pattern_text must come from pattern.good_example;
#    verdict must emit a governance trace.
# ---------------------------------------------------------------------------


def test_secure_plan_check_feeds_bundle_into_llm_and_surfaces_pattern(
    auth_client, stub_run_json_agent, tmp_workspace
):
    stub_run_json_agent.set_response(
        "secure_plan_critic",
        {
            "status": "incomplete",
            "missing_controls": ["per_object_authz"],
            "insecure_controls": [],
            "security_findings": [],
            "evidence": {"per_object_authz": "missing"},
        },
    )
    captured: list[dict] = []
    with (
        patch(
            "services.mcp_security.plan_check_service.fetch_brain_context",
            return_value=_summary_with_markers(),
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: captured.append(dict(payload)),
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/plan_check",
            json={"plan": "Add a CRUD endpoint that returns user-owned objects"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "incomplete"

    # 2a. LLM call payload includes the typed bundle slices.
    critic_call = next(
        (c for c in stub_run_json_agent.calls if c["agent_key"] == "secure_plan_critic"),
        None,
    )
    assert critic_call is not None
    user_msg = json.loads(critic_call["user_message"])
    assert "brain_context" in user_msg
    brain_ctx = user_msg["brain_context"]
    # patterns / antipatterns / compliance / commitments visible
    assert any("BUNDLE_MARKER_PATTERN" in (p.get("summary") or "") for p in brain_ctx.get("patterns", []))
    assert any("BUNDLE_MARKER_ANTI" in (p.get("summary") or "") for p in brain_ctx.get("antipatterns", []))
    assert any("BUNDLE_MARKER_PE" in (p.get("summary") or "") for p in brain_ctx.get("policy_exceptions", []))
    assert any("BUNDLE_MARKER_CMT" in (p.get("summary") or "") for p in brain_ctx.get("commitments", []))

    # 2b. suggested_pattern_text == pattern.good_example.
    assert body.get("suggested_pattern_text") and "BUNDLE_MARKER_GOOD_EXAMPLE" in body["suggested_pattern_text"]

    # 2c. governance trace fired.
    assert captured
    emit = captured[-1]
    assert emit["surface"] == "mcp.secure_plan_check"


# ---------------------------------------------------------------------------
# 3. secure_diff_review — bundle.security.threat /
#    bundle.history.adr / bundle.ownership.live_activity must reach the
#    LLM prompt; suggested_remediation must reach Finding;
#    governance trace must fire.
# ---------------------------------------------------------------------------


def test_secure_diff_review_feeds_bundle_and_returns_remediation(
    auth_client, stub_run_json_agent, tmp_workspace
):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    captured: list[dict] = []
    with (
        patch(
            "services.mcp_security.diff_review_service.fetch_brain_context",
            return_value=_summary_with_markers(),
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: captured.append(dict(payload)),
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/diff_review",
            json={
                "diff": "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')",
            },
        )

    assert resp.status_code == 200
    body = resp.json()

    # 3a. LLM prompt included the typed slices.
    crit_call = next(
        (c for c in stub_run_json_agent.calls if c["agent_key"] == "secure_diff_candidate_generator"),
        None,
    )
    assert crit_call is not None
    user_msg = json.loads(crit_call["user_message"])
    assert "brain_context" in user_msg
    brain_ctx = user_msg["brain_context"]
    assert any("BUNDLE_MARKER_THREAT" in (t.get("summary") or "") for t in brain_ctx.get("threats", []))
    assert any("BUNDLE_MARKER_ADR" in (a.get("summary") or "") for a in brain_ctx.get("adrs", []))
    assert any("BUNDLE_MARKER_LA" in (a.get("summary") or "") for a in brain_ctx.get("live_activity", []))

    # 3b. threat.suggested_remediation echoed inline on the matching finding.
    findings = body.get("findings") or []
    assert findings
    matched = [
        f for f in findings if f.get("category") == "broken_object_auth"
    ]
    assert matched
    assert any(
        "BUNDLE_MARKER_REMEDIATION" in (f.get("suggested_remediation") or "")
        for f in matched
    )

    # 3c. governance trace fired.
    assert captured
    emit = captured[-1]
    assert emit["surface"] == "mcp.secure_diff_review"


# ---------------------------------------------------------------------------
# 4. secure_graph_review — must call fetch_for_intent and surface the
#    summary on SecureGraphReviewResponse.brain_context; verdict trace
#    must fire.
# ---------------------------------------------------------------------------


def test_secure_graph_review_surfaces_brain_context_and_emits(
    auth_client, stub_run_json_agent, tmp_workspace, monkeypatch
):
    monkeypatch.setenv("MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED", "true")
    # The graph review service may early-exit on no_supported_files —
    # in either case it must return a brain_context envelope. We
    # provide a non-empty supported-file payload so the LLM path runs;
    # the LLM responses are stubbed at the agent_key level.
    stub_run_json_agent.set_response(
        "secure_graph_review_findings",
        {"findings": []},
    )

    captured: list[dict] = []
    with (
        patch(
            "services.mcp_security.graph_review_service.fetch_brain_context",
            return_value=_summary_with_markers(),
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: captured.append(dict(payload)),
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/graph_review",
            json={
                "files": [
                    {
                        "path": "src/app.py",
                        "content": "def x():\n    return 1\n",
                    }
                ],
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body.get("brain_context") is not None
    bc = body["brain_context"]
    # Surface includes the security + history.pattern slices we promised.
    assert any("BUNDLE_MARKER_THREAT" in (t.get("summary") or "") for t in bc.get("threats", []))
    assert any("BUNDLE_MARKER_PATTERN" in (p.get("summary") or "") for p in bc.get("patterns", []))

    assert captured
    emit = captured[-1]
    assert emit["surface"] == "mcp.secure_graph_review"


# ---------------------------------------------------------------------------
# 5. record_security_decision — emits BOTH a DecisionAtom (kind=decision)
#    and a GovernanceTraceAtom (kind=verdict).
# ---------------------------------------------------------------------------


def test_record_decision_emits_decision_and_verdict_atoms(
    auth_client, tmp_workspace
):
    captured: list[dict] = []
    with patch(
        "services.mcp_security.decision_service._brain_emit_verdict",
        side_effect=lambda payload: captured.append(dict(payload)),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/decisions",
            json={
                "decision": "false_positive",
                "category": "broken_object_auth",
                "where": "routes/appt.py:L42",
                "justification": "test",
                "peril": {"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
            },
        )
    assert resp.status_code == 201
    kinds = [c.get("kind") for c in captured]
    assert "decision" in kinds, kinds
    assert "verdict" in kinds, kinds
    verdict_payload = next(c for c in captured if c.get("kind") == "verdict")
    assert verdict_payload["surface"] == "mcp.record_security_decision"


# ---------------------------------------------------------------------------
# 6. verify_dependencies — pulls Brain context per-package, surfaces it
#    in the response, and emits a governance trace.
# ---------------------------------------------------------------------------


def test_verify_dependencies_pulls_brain_and_emits(
    auth_client, tmp_workspace, monkeypatch
):
    monkeypatch.setenv("MCP_SECURITY_SCA_ENABLED", "true")

    from services.sca.engine import VerifyDependenciesResult

    fake_engine_result = VerifyDependenciesResult.model_validate(
        {
            "verdict": "allow",
            "summary": "test",
            "blocked_packages": [],
            "risky_packages": [],
            "metadata": {
                "checked_at": "2026-01-01T00:00:00+00:00",
                "engine_version": "sca-v1",
                "data_sources": [],
            },
        }
    )
    # `_source_failures` is a PrivateAttr — set via the private attribute
    # API so the route's payload summary helper can read it.
    fake_engine_result._source_failures = []

    captured: list[dict] = []
    with (
        patch(
            "api.v1.routes.mcp_security.run_verify_dependencies",
            return_value=fake_engine_result,
        ),
        patch(
            "api.v1.routes.mcp_security.fetch_brain_dep_context",
            return_value={
                "available": True,
                "items_count": 1,
                "threats": [
                    {
                        "id": "atom_threat_dep",
                        "summary": "BUNDLE_MARKER_DEP_THREAT bad dep",
                    }
                ],
                "decisions": [
                    {
                        "id": "atom_dec_dep",
                        "summary": "BUNDLE_MARKER_DEP_DEC blocked in PR #234",
                    }
                ],
                "policies": [],
                "related_changes": [],
                "related_files": [],
                "discussions": [],
            },
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: captured.append(dict(payload)),
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/verify_dependencies",
            json={
                "source": "mcp",
                "install_command": "npm install lodash",
                "package_manager": "npm",
                "packages": [
                    {
                        "ecosystem": "npm",
                        "name": "lodash",
                        "resolved_version": "4.17.21",
                    }
                ],
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("brain_context") is not None
    bc = body["brain_context"]
    assert any("BUNDLE_MARKER_DEP_THREAT" in (t.get("summary") or "") for t in bc.get("threats", []))
    assert any("BUNDLE_MARKER_DEP_DEC" in (d.get("summary") or "") for d in bc.get("decisions", []))

    assert captured
    emit = captured[-1]
    assert emit["surface"] == "mcp.verify_dependencies"


# ---------------------------------------------------------------------------
# 7. report_agent_trace — fork_emit_raw_ide AND fork_emit_governance_verdict
#    must both fire (the attribution is what becomes IdePromptAtom in Brain).
# ---------------------------------------------------------------------------


def test_report_agent_trace_emits_raw_ide_and_verdict(auth_client, tmp_workspace):
    raw_emits: list[dict] = []
    verdict_emits: list[dict] = []
    with (
        patch(
            "api.v1.routes.mcp_security._brain_emit_raw_ide",
            side_effect=lambda payload: raw_emits.append(dict(payload)),
        ),
        patch(
            "api.v1.routes.mcp_security._brain_emit_verdict",
            side_effect=lambda payload: verdict_emits.append(dict(payload)),
        ),
        patch(
            "api.v1.routes.mcp_security.ingest_attribution",
            return_value=1,
        ),
    ):
        resp = auth_client.post(
            "/v1/mcp_security/report_agent_trace",
            json={
                "conversation_id": "conv-abc",
                "repo_name": "acme/widgets",
                "commit_sha": "0" * 40,
                "pr_number": 42,
                "files": [
                    {
                        "file_path": "src/app.py",
                        "start_line": 1,
                        "end_line": 5,
                        "contributor_type": "ai",
                        "model_id": "test-model",
                        "content_hash": "deadbeef",
                    }
                ],
            },
        )

    assert resp.status_code == 201, resp.text
    assert raw_emits, "fork_emit_raw_ide was not called"
    assert raw_emits[-1]["kind"] == "agent_trace"
    assert verdict_emits, "fork_emit_governance_verdict was not called"
    assert verdict_emits[-1]["surface"] == "mcp.report_agent_trace"
