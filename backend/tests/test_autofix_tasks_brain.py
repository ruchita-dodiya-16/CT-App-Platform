from __future__ import annotations

import asyncio
import importlib
import inspect
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _fake_celery_module():
    fake_celery = SimpleNamespace(task=lambda *args, **kwargs: (lambda fn: fn))
    return SimpleNamespace(celery=fake_celery)


def _load_autofix_tasks():
    stubs = {
        "celery_app": _fake_celery_module(),
        "core.redis_pool": MagicMock(get_redis=MagicMock()),
        "database.db": MagicMock(get_db_session=MagicMock()),
        "database.models.autofix_run_models": MagicMock(),
        "database.models.organization_models": MagicMock(),
        "database.models.threat_model_models": MagicMock(),
        "project_analysis.Auto.github.client": MagicMock(GitHubClient=MagicMock()),
        "project_analysis.Auto.github.credentials": MagicMock(GitHubCredentialProvider=MagicMock()),
        "project_analysis.Auto.sla_config": MagicMock(AutoFixSLAConfig=MagicMock()),
        "project_analysis.meta_orchestrator_agent": MagicMock(_ensure_autofix_workspace_env=MagicMock()),
        "project_analysis.workspace": MagicMock(analysis_root=MagicMock()),
        "services.autofix_chat_notify": MagicMock(
            notify_autofix_completed_sync=MagicMock(),
            notify_autofix_interactive_sync=MagicMock(),
        ),
        "services.autofix_run_service": MagicMock(
            collect_merge_shas_from_report=MagicMock(return_value=[]),
            collect_tier2_pending_ids=MagicMock(return_value=[]),
            load_run_result=MagicMock(return_value={}),
            log_audit=MagicMock(),
            mark_completed=MagicMock(),
            mark_completed_merge_pending_ci=MagicMock(),
            mark_failed=MagicMock(),
            mark_running=MagicMock(),
            mark_timeout_partial=MagicMock(),
            update_heartbeat=MagicMock(),
        ),
    }
    sys.modules.pop("tasks.autofix_tasks", None)
    with patch.dict("sys.modules", stubs):
        return importlib.import_module("tasks.autofix_tasks")


def test_autofix_tasks_pass_brain_context_and_verify_callback_to_engine() -> None:
    mod = _load_autofix_tasks()

    standalone_source = inspect.getsource(mod.run_autofix_standalone)
    apply_source = inspect.getsource(mod.apply_tier2_autofix)

    assert "brain_context_by_finding=brain_context_by_finding" in standalone_source
    assert "verify_before_apply=verify_before_apply" in standalone_source
    assert "brain_context_by_finding=brain_context_by_finding" in apply_source
    assert "verify_before_apply=verify_before_apply" in apply_source


def test_build_autofix_brain_context_sync_fail_opens_and_maps_result(monkeypatch) -> None:
    mod = _load_autofix_tasks()
    monkeypatch.setattr(mod, "_brain_autofix_enabled", lambda: True)
    captured: dict = {}

    async def fake_build_autofix_brain_context(**kwargs):
        captured.update(kwargs)
        return {"F1": {"prompt_context": {"policies": []}}}

    bridge_mod = types.ModuleType("services.brain_bridge.autofix_context")
    bridge_mod.build_autofix_brain_context = fake_build_autofix_brain_context

    loop = asyncio.new_event_loop()
    try:
        with patch.dict("sys.modules", {"services.brain_bridge.autofix_context": bridge_mod}):
            result = mod._build_autofix_brain_context_sync(
                loop,
                org_id=7,
                project_id=22,
                findings=[{"id": "F1"}],
                repos=[{"full_name": "acme/web"}],
            )
    finally:
        loop.close()

    assert result == {"F1": {"prompt_context": {"policies": []}}}
    assert captured["org_id"] == 7
    assert captured["project_id"] == 22
    assert captured["repos"] == [{"full_name": "acme/web"}]


def test_augment_findings_qualifies_baseline_locations_and_brain_related_files() -> None:
    mod = _load_autofix_tasks()
    findings = [
        {
            "title": "Existing short repo path",
            "locations": [
                {
                    "repo": "jimil-ct/brain-payment-api",
                    "file": "brain-payment-api/codebase/src/payment.py",
                }
            ],
        },
        {"title": "Architecture-only finding"},
    ]
    brain_context = {
        "finding_1": {"prompt_context": {"related_files": ["brain-payment-api/codebase/src/invoice.py"]}}
    }
    repos = [{"full_name": "jimil-ct/brain-payment-api"}]

    updated = mod._augment_findings_with_brain_related_files(findings, brain_context, repos)

    assert updated == 2
    assert findings[0]["file_path"] == "jimil-ct/brain-payment-api/codebase/src/payment.py"
    assert findings[0]["locations"][0]["file"] == "jimil-ct/brain-payment-api/codebase/src/payment.py"
    assert findings[1]["file_path"] == "jimil-ct/brain-payment-api/codebase/src/invoice.py"
    assert findings[1]["locations"] == [
        {
            "file": "jimil-ct/brain-payment-api/codebase/src/invoice.py",
            "source": "brain_related_files",
        }
    ]


def test_verify_before_apply_callback_blocks_and_skips_missing_change(monkeypatch) -> None:
    mod = _load_autofix_tasks()
    monkeypatch.setattr(mod, "_brain_autofix_enabled", lambda: True)
    calls: list[dict] = []

    async def fake_verify_agent_action(**kwargs):
        calls.append(kwargs)
        return {"verdict": "block", "reason": "policy denied"}

    integrations_mod = types.ModuleType("services.brain_bridge.integrations")
    integrations_mod.verify_agent_action = fake_verify_agent_action

    with patch.dict("sys.modules", {"services.brain_bridge.integrations": integrations_mod}):
        callback = mod._make_autofix_verify_before_apply(org_id=7, project_id=22, run_id="run-1")
        assert callback({"finding": {"id": "F1"}, "diff_unified": "diff"}) is None
        result = callback(
            {
                "finding_id": "F1",
                "finding": {"id": "F1", "change_id": "chg_1"},
                "pattern_id": "hardcoded_secret",
                "diff_unified": "--- a/app.py\n+++ b/app.py\n",
            }
        )

    assert result == {"verdict": "block", "reason": "policy denied"}
    assert calls[0]["change_id"] == "chg_1"
    assert calls[0]["proposed_action"]["kind"] == "code_edit"
    assert calls[0]["proposed_action"]["diff_unified"].startswith("--- a/app.py")


def test_emit_autofix_brain_feedback_posts_successful_outcomes(monkeypatch) -> None:
    mod = _load_autofix_tasks()
    monkeypatch.setattr(mod, "_brain_autofix_enabled", lambda: True)
    calls: list[dict] = []

    async def fake_submit_feedback(**kwargs):
        calls.append(kwargs)
        return {"ok": True}

    integrations_mod = types.ModuleType("services.brain_bridge.integrations")
    integrations_mod.submit_feedback = fake_submit_feedback
    report = {
        "autofix_results": [
            {
                "finding_id": "F1",
                "tier": "TIER_1",
                "strategy": "tier1_applied",
                "confidence": 0.95,
                "validation_results": {"safe": True, "diff_consistency": "pass"},
                "metadata": {
                    "apply_status": "applied_committed_pr_opened",
                    "merge_status": "merged",
                    "patch_hash": "sha256:abc",
                    "brain_context_audit": {"cite_atom_ids": ["atom-1"]},
                },
            },
            {
                "finding_id": "F2",
                "tier": "TIER_3",
                "strategy": "source_unavailable",
                "validation_results": {"safe": False},
                "metadata": {},
            },
        ]
    }

    loop = asyncio.new_event_loop()
    try:
        with patch.dict("sys.modules", {"services.brain_bridge.integrations": integrations_mod}):
            sent = mod._emit_autofix_brain_feedback_sync(
                loop,
                org_id=7,
                project_id=22,
                run_id="run-1",
                report=report,
            )
    finally:
        loop.close()

    assert sent == 1
    assert calls[0]["org_id"] == 7
    assert calls[0]["feedback"]["source"] == "autofix"
    assert calls[0]["feedback"]["finding_id"] == "F1"
    assert calls[0]["feedback"]["cite_atom_ids"] == ["atom-1"]
