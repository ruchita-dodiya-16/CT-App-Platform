"""Tests for tasks.chainable_task — generic kwargs-driven chaining."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib
from unittest.mock import MagicMock, patch


def _load_chainable_module():
    fake_celery = MagicMock()
    with patch.dict("sys.modules", {"celery_app": MagicMock(celery=fake_celery)}):
        import tasks.chainable_task as mod

        importlib.reload(mod)
        return mod, fake_celery


class TestNoChaining:
    def test_no_chain_next_is_silent_noop(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain("parent", {"ok": True}, {k: None for k in mod._CHAIN_KEYS})
        fake_celery.send_task.assert_not_called()

    def test_empty_chain_next_is_noop(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "parent", {"ok": True}, {"chain_next": "  ", **{k: None for k in mod._CHAIN_KEYS if k != "chain_next"}}
        )
        fake_celery.send_task.assert_not_called()


class TestConditionalGate:
    def test_chain_if_key_not_in_result_skips_dispatch(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            {"ok": False},
            {
                "chain_next": "t.next",
                "chain_if_key": "ok",
                "chain_kwargs": None,
                "chain_context": None,
                "chain_max_depth": None,
                "chain_allow_loop": None,
            },
        )
        fake_celery.send_task.assert_not_called()

    def test_chain_if_key_truthy_allows_dispatch(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            {"ok": True},
            {
                "chain_next": "t.next",
                "chain_if_key": "ok",
                "chain_kwargs": {},
                "chain_context": {},
                "chain_max_depth": None,
                "chain_allow_loop": None,
            },
        )
        fake_celery.send_task.assert_called_once()

    def test_no_chain_if_key_always_dispatches(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            {"something": "irrelevant"},
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {},
                "chain_context": {},
                "chain_max_depth": None,
                "chain_allow_loop": None,
            },
        )
        fake_celery.send_task.assert_called_once()


class TestDepthGuard:
    def test_blocks_when_depth_equals_max(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            None,
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {},
                "chain_context": {"chain_depth": 4},
                "chain_max_depth": 4,
                "chain_allow_loop": False,
            },
        )
        fake_celery.send_task.assert_not_called()

    def test_allow_loop_bypasses_depth_block(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            None,
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {},
                "chain_context": {"chain_depth": 99},
                "chain_max_depth": 4,
                "chain_allow_loop": True,
            },
        )
        fake_celery.send_task.assert_called_once()

    def test_depth_incremented_in_forward_kwargs(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            None,
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {},
                "chain_context": {"chain_depth": 1, "chain_id": "abc"},
                "chain_max_depth": 4,
                "chain_allow_loop": False,
            },
        )
        _, dispatch_kwargs = fake_celery.send_task.call_args
        ctx = dispatch_kwargs["kwargs"]["chain_context"]
        assert ctx["chain_depth"] == 2
        assert ctx["chain_id"] == "abc"


class TestResultMerge:
    def test_result_dict_is_merged_into_forward_kwargs(self):
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            {"ok": True, "project_id": 42},
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {"job_id": "j1"},
                "chain_context": {},
                "chain_max_depth": 4,
                "chain_allow_loop": False,
            },
        )
        _, dispatch_kwargs = fake_celery.send_task.call_args
        fwd = dispatch_kwargs["kwargs"]
        assert fwd["project_id"] == 42
        assert fwd["job_id"] == "j1"

    def test_explicit_chain_kwargs_override_result(self):
        """chain_kwargs take precedence over result values."""
        mod, fake_celery = _load_chainable_module()
        mod._maybe_chain(
            "t",
            {"ok": True, "project_id": 99},
            {
                "chain_next": "t.next",
                "chain_if_key": None,
                "chain_kwargs": {"project_id": 7},
                "chain_context": {},
                "chain_max_depth": 4,
                "chain_allow_loop": False,
            },
        )
        _, dispatch_kwargs = fake_celery.send_task.call_args
        assert dispatch_kwargs["kwargs"]["project_id"] == 7


class TestChainableTaskBase:
    def _task_with_headers(self, task_cls, headers):
        """Instantiate task and patch its request.headers."""
        t = task_cls()
        mock_request = MagicMock()
        mock_request.headers = headers
        with patch.object(type(t), "request", new_callable=lambda: property(lambda self: mock_request)):
            pass
        # Use patch context manager inline in each test instead
        return t, mock_request

    def test_chain_meta_not_passed_to_task_body(self):
        """chain_* keys arrive via request.headers, never in the body kwargs."""
        mod, fake_celery = _load_chainable_module()

        received_kwargs = {}

        class MyTask(mod.ChainableTask):
            name = "t.my"

            def run(self, **kw):
                received_kwargs.update(kw)
                return {"ok": True}

        t = MyTask()
        mock_req = MagicMock()
        mock_req.headers = {
            "chain_next": "t.other",
            "chain_kwargs": {},
            "chain_context": {},
            "chain_if_key": None,
            "chain_max_depth": None,
            "chain_allow_loop": None,
        }
        with patch.object(type(t), "request", new_callable=lambda: property(lambda _self: mock_req)):
            t.__call__(x=1)

        assert "chain_next" not in received_kwargs
        assert received_kwargs.get("x") == 1

    def test_chain_not_triggered_without_chain_next(self):
        mod, fake_celery = _load_chainable_module()

        class MyTask(mod.ChainableTask):
            name = "t.plain"

            def run(self, **kw):
                return {"ok": True}

        t = MyTask()
        mock_req = MagicMock()
        mock_req.headers = {}
        with patch.object(type(t), "request", new_callable=lambda: property(lambda _self: mock_req)):
            t.__call__(x=2)

        fake_celery.send_task.assert_not_called()

    def test_apply_async_moves_chain_keys_to_headers(self):
        """apply_async must strip chain_* from kwargs and put them in headers."""
        mod, fake_celery = _load_chainable_module()

        class MyTask(mod.ChainableTask):
            name = "t.async"

            def run(self, x):
                return {"ok": True}

        t = MyTask()
        captured = {}

        def fake_super_apply(self_or_cls, args=None, kwargs=None, **opts):
            captured["kwargs"] = kwargs
            captured["headers"] = opts.get("headers", {})

        with patch.object(mod.Task, "apply_async", fake_super_apply):
            t.apply_async(
                args=(),
                kwargs={
                    "x": 1,
                    "chain_next": "t.other",
                    "chain_if_key": "ok",
                    "chain_kwargs": {"a": 1},
                },
            )

        # chain_* must NOT appear in kwargs sent to the worker signature
        assert "chain_next" not in captured["kwargs"]
        assert "chain_if_key" not in captured["kwargs"]
        assert captured["kwargs"] == {"x": 1}

        # chain_* must be in headers
        assert captured["headers"]["chain_next"] == "t.other"
        assert captured["headers"]["chain_if_key"] == "ok"
