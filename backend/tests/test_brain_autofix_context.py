from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.brain_bridge import autofix_context as ctx
from services.brain_bridge import integrations as bridge


class _StubClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls: list[dict] = []

    async def post(self, path, body, *, access_context=None, timeout_s=None):
        self.calls.append(
            {
                "path": path,
                "body": dict(body),
                "access_context": access_context,
                "timeout_s": timeout_s,
            }
        )
        return self.payload


@pytest.mark.asyncio
async def test_search_atoms_posts_autofix_search_body(monkeypatch):
    stub = _StubClient({"items": [{"atom_id": "a1"}]})
    monkeypatch.setattr(bridge, "flags", SimpleNamespace(autofix=True))
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.search_atoms(
        org_id=7,
        project_id=22,
        repos=["acme/web"],
        query="SQL injection in auth",
        limit=3,
    )

    assert result == {"items": [{"atom_id": "a1"}]}
    assert stub.calls[0]["path"] == "/v1/search"
    assert stub.calls[0]["body"] == {
        "org_id": 7,
        "project_id": "22",
        "repos": ["acme/web"],
        "query": "SQL injection in auth",
        "atom_types": ["code", "decision", "verification"],
        "limit": 3,
    }


@pytest.mark.asyncio
async def test_submit_feedback_posts_autofix_feedback_body(monkeypatch):
    stub = _StubClient({"ok": True})
    monkeypatch.setattr(bridge, "flags", SimpleNamespace(autofix=True))
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.submit_feedback(
        org_id=7,
        feedback={"finding_id": "f1"},
        verdict="true_positive",
    )

    assert result == {"ok": True}
    assert stub.calls[0]["path"] == "/v1/feedback"
    assert stub.calls[0]["body"] == {
        "org_id": 7,
        "finding_id": "f1",
        "verdict": "true_positive",
    }


@pytest.mark.asyncio
async def test_build_autofix_brain_context_returns_empty_when_flag_off(monkeypatch):
    monkeypatch.setattr(ctx, "flags", SimpleNamespace(autofix=False))

    result = await ctx.build_autofix_brain_context(
        org_id=7,
        project_id=22,
        findings=[{"id": "f1", "locations": [{"file": "app/api.py"}]}],
        repos=["acme/web"],
    )

    assert result == {}


@pytest.mark.asyncio
async def test_build_autofix_brain_context_maps_governance_and_search(monkeypatch):
    monkeypatch.setattr(ctx, "flags", SimpleNamespace(autofix=True))
    captured: dict[str, dict] = {}

    async def fake_governance(**kwargs):
        captured["governance"] = kwargs
        return {
            "policies": [{"atom_id": "pol_1", "summary": "Use parameterized SQL"}],
            "threats": [{"atom_id": "thr_1", "summary": "SQL injection on login"}],
            "owners": [{"login": "alice"}],
            "dependencies": ["postgres"],
            "guidance_summary": "Follow the org SQL remediation pattern.",
            "has_tests": True,
        }

    async def fake_search(**kwargs):
        captured["search"] = kwargs
        return {
            "items": [
                {
                    "atom_id": "fix_1",
                    "type": "decision",
                    "summary": "Prior fix used bound parameters",
                    "payload": {
                        "file_path": "app/db.py",
                        "is_hot_path": True,
                        "dependencies": ["sqlalchemy"],
                    },
                },
                {
                    "atom_id": "ver_1",
                    "type": "verification",
                    "summary": "Regression test covers auth SQL injection",
                    "payload": {"file": "tests/test_auth.py"},
                },
            ]
        }

    monkeypatch.setattr(ctx, "enrich_governance_response", fake_governance)
    monkeypatch.setattr(ctx, "search_atoms", fake_search)

    result = await ctx.build_autofix_brain_context(
        org_id=7,
        project_id=22,
        findings=[
            {
                "id": "finding_123",
                "title": "SQL injection",
                "locations": [{"file": "app/api.py"}],
                "evidence": "cursor.execute(request.args['q'])",
            }
        ],
        repos=[{"full_name": "acme/web"}],
    )

    built = result["finding_123"]
    assert captured["governance"]["files"] == ["app/api.py"]
    assert captured["search"]["repos"] == ["acme/web"]
    assert built["prompt_context"]["policies"][0]["summary"] == "Use parameterized SQL"
    assert built["prompt_context"]["prior_fixes"][0]["atom_id"] == "fix_1"
    assert built["prompt_context"]["related_files"] == ["app/db.py", "tests/test_auth.py", "app/api.py"]
    assert built["evidence"]["has_tests"] is True
    assert built["evidence"]["has_owner"] is True
    assert built["evidence"]["is_hot_path"] is True
    assert built["evidence"]["dependencies"] == ["postgres", "sqlalchemy"]
    assert built["cite_atom_ids"] == ["pol_1", "thr_1", "fix_1", "ver_1"]


@pytest.mark.asyncio
async def test_build_autofix_brain_context_fail_opens_on_helper_errors(monkeypatch):
    monkeypatch.setattr(ctx, "flags", SimpleNamespace(autofix=True))

    async def fail(**_kwargs):
        raise TimeoutError("brain down")

    monkeypatch.setattr(ctx, "enrich_governance_response", fail)
    monkeypatch.setattr(ctx, "search_atoms", fail)

    result = await ctx.build_autofix_brain_context(
        org_id=7,
        project_id=22,
        findings=[{"id": "f1", "locations": [{"file": "app/api.py"}]}],
        repos=["acme/web"],
    )

    assert result == {}
