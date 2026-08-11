"""Test fixtures for the MCP Security Layer v1 suite.

The fixtures here patch each consumer module's *own* binding of the imported
symbol (per `https://docs.python.org/3/library/unittest.mock.html#where-to-patch`),
which is the only way `monkeypatch.setattr` actually rebinds at the call site.
"""

from __future__ import annotations

import datetime as _datetime

import pytest

import services.mcp_security as _mcp_pkg  # ensures sys.path bootstrap runs


@pytest.fixture
def tmp_workspace(tmp_path, monkeypatch):
    """Reroute every workspace_manager call used by mcp_security to ``tmp_path``."""

    def _org_rules_path(org_id):
        return tmp_path / f"org_{org_id}" / "org_rules.yaml"

    def _project_rules_path(org_id, project_id):
        return tmp_path / f"org_{org_id}" / f"project_{project_id}" / "project_rules.yaml"

    def _ensure_org_workspace(org_id):
        p = tmp_path / f"org_{org_id}"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _ensure_project_workspace(org_id, project_id):
        p = tmp_path / f"org_{org_id}" / f"project_{project_id}"
        p.mkdir(parents=True, exist_ok=True)
        return p

    monkeypatch.setattr(
        "services.mcp_security.context_store.ensure_org_workspace",
        _ensure_org_workspace,
    )
    monkeypatch.setattr(
        "services.mcp_security.decision_store.ensure_org_workspace",
        _ensure_org_workspace,
    )
    monkeypatch.setattr(
        "services.mcp_security.decision_store.ensure_project_workspace",
        _ensure_project_workspace,
    )
    monkeypatch.setattr(
        "services.mcp_security.rules_merger.org_rules_path",
        _org_rules_path,
    )
    monkeypatch.setattr(
        "services.mcp_security.rules_merger.project_rules_path",
        _project_rules_path,
    )

    return tmp_path


@pytest.fixture
def cwd_isolated(tmp_path, monkeypatch):
    """Pin CWD to ``tmp_path`` for zero-config tests."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


class _FrozenDatetime(_datetime.datetime):
    @classmethod
    def utcnow(cls):
        return cls(2026, 4, 20, 12, 0, 0)

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return cls(2026, 4, 20, 12, 0, 0)
        return cls(2026, 4, 20, 12, 0, 0, tzinfo=tz)


@pytest.fixture
def freeze_now(monkeypatch):
    """Freeze the wall clock in every mcp_security module that reads it.

    ``decision_store`` does not import ``datetime`` (record `created_at` is set
    elsewhere) so it is intentionally not patched here.
    """
    targets = [
        "services.mcp_security.context_store.datetime",
        "services.mcp_security.intent_service.datetime",
        "services.mcp_security.plan_check_service.datetime",
        "services.mcp_security.diff_review_service.datetime",
        "services.mcp_security.decision_service.datetime",
    ]
    for target in targets:
        try:
            monkeypatch.setattr(target, _FrozenDatetime)
        except AttributeError:
            pass
    return _FrozenDatetime.utcnow()


@pytest.fixture
def stub_run_json_agent(monkeypatch):
    """Replace the LLM call in every consumer module with a scriptable stub."""

    calls: list[dict] = []
    responses: dict[str, object] = {}

    def _run_json_agent(agent_key, user_message, org_id=None):
        calls.append({"agent_key": agent_key, "user_message": user_message, "org_id": org_id})
        resp = responses.get(agent_key)
        if isinstance(resp, list):
            if not resp:
                raise RuntimeError(f"no more scripted responses for {agent_key}")
            item = resp.pop(0)
            return item() if callable(item) else item
        if isinstance(resp, BaseException):
            raise resp
        if callable(resp):
            return resp()
        return resp

    for target in (
        "services.mcp_security.intent_service.run_json_agent",
        "services.mcp_security.plan_check_service.run_json_agent",
        "services.mcp_security.diff_review_service.run_json_agent",
        "services.mcp_security.graph_review_service.run_json_agent",
    ):
        try:
            monkeypatch.setattr(target, _run_json_agent)
        except AttributeError:
            pass

    class _Stub:
        @property
        def calls(self):
            return calls

        def set_response(self, agent_key, response):
            responses[agent_key] = response

        def set_responses(self, agent_key, response_list):
            responses[agent_key] = list(response_list)

    return _Stub()


@pytest.fixture
def reload_knowledge():
    """Drop the loader cache before and after each test."""
    from services.mcp_security.knowledge.loader import reload_knowledge as _reload

    _reload()
    yield
    _reload()
