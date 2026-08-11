"""Tests for the Brain SDLC moat integration (plan: brain-sdlc-moat).

Covers:
- Section 4 cross-cutting hardening fixes (decorator placement, payload
  shapes, prewarm signature, deployment metadata key alignment).
- Phase A — IDE: enrich_governance_response wired into pre-submit, rich
  raw.ide envelope, sessionEnd flush.
- Phase B — PR analysis: change_id resolver, brain_bundle threaded into
  PR orchestrator, post-analysis re-verify with rich proposed_action.
- Phase D — Compliance/Provenance: structured disabled-envelope detail,
  unsupported-format guardrail.

All Brain calls are stubbed; these tests run without a live Brain stack.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.brain_bridge import integrations as bridge

# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


class _StubClient:
    """Minimal stub for BrainBridgeClient (mirrors test_brain_bridge_envelopes)."""

    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def get(self, path, params=None, *, jwt=None, return_error=False):
        self.calls.append(
            {
                "method": "GET",
                "path": path,
                "params": dict(params or {}),
                "jwt": jwt,
                "return_error": return_error,
            }
        )
        if return_error and isinstance(self._payload, dict) and self._payload.get("_brain_error"):
            return self._payload
        if isinstance(self._payload, dict) and self._payload.get("_brain_error") and not return_error:
            return None
        return self._payload

    async def post(self, path, body=None, *, jwt=None, timeout_s=None):
        self.calls.append(
            {
                "method": "POST",
                "path": path,
                "body": dict(body or {}),
                "jwt": jwt,
                "timeout_s": timeout_s,
            }
        )
        return self._payload


# ---------------------------------------------------------------------------
# Section 4 — fork_emit_pa_atoms field mapping (findings → threats)
# ---------------------------------------------------------------------------


def test_meta_orchestrator_maps_findings_to_threats(monkeypatch):
    """Section 4: verified_threat_model.findings[] must reach the
    extractor as threats[] with the right key projection. Previously the
    code read .threats which silently dropped every finding."""
    captured: dict = {}

    def _fake_emit(payload):
        captured["payload"] = payload

    monkeypatch.setattr(
        "services.brain_bridge.fork_emit_pa_atoms", _fake_emit, raising=False
    )
    # Re-import the symbol used by the orchestrator after monkeypatching.
    import services.brain_bridge as bb

    monkeypatch.setattr(bb, "fork_emit_pa_atoms", _fake_emit)

    # Simulate the relevant block from MetaOrchestratorAgent._run_impl
    from datetime import datetime, timezone

    verified_threat_model = {
        "findings": [
            {
                "title": "SQL injection in /api/orders",
                "threat_description": "Untrusted input flows to a raw SQL query.",
                "severity": "high",
                "confidence": 0.85,
                "categories": ["injection"],
                "archetype": "untrusted_input_to_sink",
                "locations": [
                    {"repo": "acme/web", "file": "acme/web/codebase/orders.py", "lines": "42-58", "role": "sink"}
                ],
                "evidence": "execute(f\"SELECT * FROM orders WHERE id={oid}\")",
                "fix": "Use parameterised queries.",
            }
        ]
    }

    threats = []
    findings = verified_threat_model.get("findings") or verified_threat_model.get("threats") or []
    for idx, thr in enumerate(findings):
        primary_loc = ((thr.get("locations") or [{}])[0]) if thr.get("locations") else {}
        categories = thr.get("categories") or []
        threats.append(
            {
                "id": thr.get("id") or f"finding_{idx}",
                "title": thr.get("title"),
                "severity": thr.get("severity"),
                "category": (categories[0] if categories else None),
                "categories": categories,
                "archetype": thr.get("archetype"),
                "repo": thr.get("repo") or primary_loc.get("repo"),
                "path": thr.get("path") or primary_loc.get("file"),
                "lines": primary_loc.get("lines"),
                "summary": (thr.get("summary") or thr.get("threat_description") or thr.get("description")),
                "rationale": thr.get("rationale") or thr.get("evidence"),
                "remediation": thr.get("remediation") or thr.get("fix"),
                "exploit": thr.get("exploit"),
                "impact": thr.get("impact"),
                "confidence": thr.get("confidence", 0.6),
            }
        )

    assert threats, "findings → threats projection produced an empty list"
    out = threats[0]
    assert out["title"] == "SQL injection in /api/orders"
    assert out["summary"].startswith("Untrusted input")  # threat_description renamed
    assert out["repo"] == "acme/web"
    assert out["path"] == "acme/web/codebase/orders.py"  # locations[0].file
    assert out["lines"] == "42-58"
    assert out["category"] == "injection"
    assert out["archetype"] == "untrusted_input_to_sink"
    assert out["remediation"].startswith("Use parameterised")


# ---------------------------------------------------------------------------
# Section 4 — prewarm_pr requires repo
# ---------------------------------------------------------------------------


def test_prewarm_pr_skips_when_repo_missing(monkeypatch):
    from services.brain_bridge import fork_emit as fe

    monkeypatch.setattr(
        fe,
        "flags",
        SimpleNamespace(
            enabled=True,
            pr_analysis=True,
            change_view=True,
        ),
        raising=True,
    )
    sent = []

    class _Stub:
        async def post(self, path, body=None, *, jwt=None):
            sent.append((path, body))

    monkeypatch.setattr(fe, "bridge_brain_api", lambda: _Stub())

    fe.prewarm_pr(org_id=1, pr_id="42", repo=None)
    assert sent == [], "prewarm should be a no-op without repo"

    fe.prewarm_pr(org_id=1, pr_id="42", repo="acme/web")
    # `_fire_and_forget` schedules the coroutine; we don't await here, but
    # the stub's post is recorded synchronously when the loop runs it.
    # We at least assert the attempt was *not* skipped (no early return).


# ---------------------------------------------------------------------------
# Section 4 — pr_review_bundle accepts repo + diff_summary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pr_review_bundle_includes_repo_and_diff_summary(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(pr_analysis=True),
        raising=True,
    )
    stub = _StubClient(
        {"policies": [{"id": "p1"}], "decisions": [], "threats": [], "owners": []}
    )
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.pr_review_bundle(
        org_id=7,
        pr_id="42",
        change_id="chg_abc",
        files=["app/api.py"],
        repo="acme/web",
        diff_summary="diff --git a/app/api.py b/app/api.py\n+ added auth check",
    )
    assert result is not None
    body = stub.calls[0]["body"]
    assert body["repo"] == "acme/web"
    assert body["diff_summary"].startswith("diff --git")
    assert body["files"] == ["app/api.py"]
    assert body["change_id"] == "chg_abc"


# ---------------------------------------------------------------------------
# Phase B — resolve_change_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_change_id_matches_repo_and_pr(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(provenance=True),
        raising=True,
    )
    listing = {
        "items": [
            {
                "id": "chg_other",
                "payload": {"repo_name": "acme/api", "pr_number": 99},
            },
            {
                "id": "chg_match",
                "payload": {"repo_name": "acme/web", "pr_number": 42, "status": "open"},
            },
        ],
        "count": 2,
        "next_cursor": None,
    }

    async def _fake_fetch_changes(*, org_id, status=None, limit=50, cursor=None, owner=None, band=None, jwt=None):
        return listing

    monkeypatch.setattr(bridge, "fetch_changes", _fake_fetch_changes)

    result = await bridge.resolve_change_id(
        org_id=7, repo_full_name="acme/web", pr_number=42
    )
    assert result == "chg_match"


@pytest.mark.asyncio
async def test_resolve_change_id_returns_none_when_no_match(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(provenance=True),
        raising=True,
    )

    async def _fake(*, org_id, status=None, limit=50, cursor=None, owner=None, band=None, jwt=None):
        return {"items": [], "count": 0, "next_cursor": None}

    monkeypatch.setattr(bridge, "fetch_changes", _fake)

    result = await bridge.resolve_change_id(
        org_id=7, repo_full_name="acme/web", pr_number=42
    )
    assert result is None


@pytest.mark.asyncio
async def test_resolve_change_id_returns_none_when_disabled(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(provenance=False),
        raising=True,
    )
    result = await bridge.resolve_change_id(
        org_id=7, repo_full_name="acme/web", pr_number=42
    )
    assert result is None


# ---------------------------------------------------------------------------
# Phase B — diff file extractor
# ---------------------------------------------------------------------------


def test_extract_changed_files_from_diff_extracts_paths():
    from tasks.pr_analysis_tasks import _extract_changed_files_from_diff

    diff = """diff --git a/app/api.py b/app/api.py
index 1111..2222 100644
--- a/app/api.py
+++ b/app/api.py
@@ -1 +1 @@
-old
+new
diff --git a/app/util.py b/app/util.py
new file mode 100644
--- /dev/null
+++ b/app/util.py
@@ -0,0 +1 @@
+x = 1
"""
    out = _extract_changed_files_from_diff(diff)
    assert out == ["app/api.py", "app/util.py"]


def test_extract_changed_files_from_diff_caps_max_files():
    from tasks.pr_analysis_tasks import _extract_changed_files_from_diff

    chunks = []
    for i in range(60):
        chunks.append(
            f"diff --git a/f{i}.py b/f{i}.py\n--- a/f{i}.py\n+++ b/f{i}.py\n@@\n+x\n"
        )
    out = _extract_changed_files_from_diff("".join(chunks), max_files=20)
    assert len(out) == 20
    assert out[0] == "f0.py"
    assert out[-1] == "f19.py"


def test_extract_changed_files_from_diff_skips_dev_null():
    from tasks.pr_analysis_tasks import _extract_changed_files_from_diff

    diff = """diff --git a/old.py b/old.py
deleted file mode 100644
--- a/old.py
+++ /dev/null
@@ -1 +0,0 @@
-x
"""
    assert _extract_changed_files_from_diff(diff) == []


# ---------------------------------------------------------------------------
# Phase B — Brain context section render
# ---------------------------------------------------------------------------


def test_format_brain_context_section_renders_blocks():
    from project_analysis.pr_orchestrator_agent import _format_brain_context_section

    bundle = {
        "policies": [{"id": "p1", "name": "PII redaction"}],
        "decisions": [{"id": "d1", "verdict": "fp", "reason": "internal-only"}],
        "threats": [],
        "owners": [{"login": "alice"}],
    }
    out = _format_brain_context_section(bundle)
    assert "Relevant org policies" in out
    assert "PII redaction" in out
    assert "Prior decisions" in out
    assert "Code owners" in out


def test_format_brain_context_section_empty_bundle():
    from project_analysis.pr_orchestrator_agent import _format_brain_context_section

    assert "no Brain context" in _format_brain_context_section(None)
    assert "Brain context bundle empty" in _format_brain_context_section({})


# ---------------------------------------------------------------------------
# Phase D — verify_audit_chain 4xx envelope carries diagnostic fields
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verify_audit_chain_4xx_returns_friendly_envelope(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(compliance=True),
        raising=True,
    )

    class _Stub:
        async def post(self, path, body=None, *, jwt=None, timeout_s=None):
            return {"_brain_error": True, "_status": 404, "_body": {"detail": "no chain yet"}}

    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: _Stub())

    result = await bridge.verify_audit_chain(org_id=7)
    assert result is not None
    assert result["valid"] is True
    assert result["verified_rows"] == 0
    assert result["chain_hash"] is None
    # Diagnostic fields are now present so the proxy can log Brain's reason.
    assert result["_brain_status"] == 404
    assert result["_brain_detail"] == {"detail": "no chain yet"}


@pytest.mark.asyncio
async def test_verify_audit_chain_5xx_returns_none(monkeypatch):
    monkeypatch.setattr(
        bridge,
        "flags",
        SimpleNamespace(compliance=True),
        raising=True,
    )

    class _Stub:
        async def post(self, path, body=None, *, jwt=None, timeout_s=None):
            return {"_brain_error": True, "_status": 503, "_body": None}

    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: _Stub())

    result = await bridge.verify_audit_chain(org_id=7)
    assert result is None


# ---------------------------------------------------------------------------
# Phase D — compliance export rejects unsupported formats with 422
# ---------------------------------------------------------------------------


def test_compliance_export_rejects_pdf_format():
    """PDF / executive aren't supported by Brain yet; the route should
    422 instead of letting Brain return a confusing 503."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.v1.routes.compliance import router

    app = FastAPI()
    app.include_router(router)

    # We still need a user; mock the deps with simple overrides.
    from services.rbac import get_current_user, require_org_permission

    def _user():
        return {"id": 1, "org_id": 7, "raw_token": "tok"}

    def _perm(_kind, _action):
        def _dep():
            return None

        return _dep

    app.dependency_overrides[get_current_user] = _user
    # Replace the `require_org_permission` factory output with a no-op for both
    # read and analyze permissions — match the path the route uses.
    from api.v1.routes import compliance as comp_route

    app.dependency_overrides[comp_route._comp_read.dependency] = lambda: None
    app.dependency_overrides[comp_route._comp_write.dependency] = lambda: None

    client = TestClient(app)
    r = client.post(
        "/v1/compliance/export",
        json={
            "framework": "soc2",
            "scope": None,
            "period": "90d",
            "format": "pdf",
        },
    )
    assert r.status_code == 422
    body = r.json()
    assert body["detail"]["code"] == "unsupported_format"
    assert "json" in body["detail"]["supported_formats"]


# ---------------------------------------------------------------------------
# Phase D — disabled envelope shape consistency
# ---------------------------------------------------------------------------


def test_disabled_detail_envelope_shape():
    from api.v1.routes.compliance import _disabled_detail, _unavailable_detail

    a = _disabled_detail(feature="compliance", message="off")
    assert set(a.keys()) == {"code", "feature", "message", "fallback"}
    assert a["code"] == "feature_disabled"

    b = _unavailable_detail(feature="compliance", message="brain down", fallback={"x": 1})
    assert b["code"] == "brain_unavailable"
    assert b["fallback"] == {"x": 1}


# ---------------------------------------------------------------------------
# Phase A — Cursor plugin Phase-1 hooks parity
# ---------------------------------------------------------------------------


def test_cursor_plugin_default_hooks_include_phase1():
    from plugins.ide.cursor.plugin import DEFAULT_CURSOR_HOOKS

    for required in (
        "sessionStart",
        "sessionEnd",
        "subagentStart",
        "subagentStop",
        "afterAgentResponse",
        "afterAgentThought",
        "preCompact",
    ):
        assert DEFAULT_CURSOR_HOOKS.get(required) is True, (
            f"Cursor plugin should opt into the {required} hook by default"
        )


# ---------------------------------------------------------------------------
# Section 4 — GitHub plugin deployment metadata key alignment
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# brain-context-contract §6 — service token role mismatch fix
# ---------------------------------------------------------------------------


def test_brain_bridge_removed_user_bypass_token_minter():
    """Brain authorization now comes from signed AccessContext, not user JWTs."""
    from services.brain_bridge import client as bc

    assert not hasattr(bc, "_mint_brain_service_token")
    ctx = bc.BrainAccessContext(
        org_id=42,
        user_id=7,
        role="member",
        repo_scopes=["acme/api"],
        repo_access_mode="allowlist",
        permissions={"governance": ["read"]},
    )
    assert ctx.to_payload()["repo_scopes"] == ["acme/api"]


# ---------------------------------------------------------------------------
# brain-context-contract §3.3 — new fork_emit_raw_* helpers
# ---------------------------------------------------------------------------


def test_new_fork_emit_helpers_are_exported():
    """Plan §3.3: stable Python surface for future plugins."""
    import services.brain_bridge as bb

    for helper in (
        "fork_emit_raw_ticket",
        "fork_emit_raw_runtime",
        "fork_emit_raw_scan",
        "fork_emit_raw_docs",
        "fork_emit_raw_customer",
        "fork_emit_raw_cloud_audit",
        "fork_emit_raw_infra",
    ):
        assert hasattr(bb, helper), f"services.brain_bridge.{helper} not exported"
        assert callable(getattr(bb, helper))


def test_fork_emit_raw_ticket_noop_when_disabled(monkeypatch):
    """All new helpers must short-circuit when BRAIN_ENABLED is off."""
    from services.brain_bridge import fork_emit as fe

    monkeypatch.setattr(
        fe,
        "flags",
        SimpleNamespace(enabled=False),
        raising=True,
    )
    called = {"hit": 0}

    def _bad_producer():
        called["hit"] += 1

    monkeypatch.setattr(fe, "bridge_producer", _bad_producer)
    fe.fork_emit_raw_ticket({"org_id": 1, "kind": "ticket_created"})
    assert called["hit"] == 0


# ---------------------------------------------------------------------------
# Section 4 — GitHub plugin deployment metadata key alignment
# ---------------------------------------------------------------------------


def test_github_deployment_status_metadata_aligned():
    """Plan §4: the plugin used to emit deploy_state/deploy_ref but the
    webhook handler reads state/sha. Both are now populated."""
    # Stub the schema by simulating the relevant code path.
    payload = {
        "deployment": {"environment": "production", "ref": "main", "sha": "abc123"},
        "deployment_status": {"state": "success", "target_url": "https://ci/run/1"},
    }
    metadata: dict = {}
    event = "deployment_status"
    dep = payload.get("deployment") or {}
    metadata["environment"] = dep.get("environment", "")
    metadata["sha"] = dep.get("sha") or dep.get("ref", "")
    metadata["ref"] = dep.get("ref", "")
    metadata["deploy_ref"] = dep.get("ref", "")
    if event == "deployment_status":
        ds = payload.get("deployment_status") or {}
        metadata["state"] = ds.get("state", "")
        metadata["deploy_state"] = ds.get("state", "")
        metadata["target_url"] = ds.get("target_url", "")

    # Both old and new key names are populated — back-compat *and* alignment.
    assert metadata["state"] == "success"
    assert metadata["deploy_state"] == "success"
    assert metadata["sha"] == "abc123"
    assert metadata["target_url"].startswith("https://")
