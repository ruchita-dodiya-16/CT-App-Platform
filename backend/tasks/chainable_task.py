"""Kwargs-driven task chaining via a reusable Celery ``Task`` base class.

Usage — dispatch any task with these reserved kwargs:

    some_task.delay(
        ...normal task args...,
        chain_next="tasks.my_module.my_next_task",  # Celery task name to enqueue after
        chain_kwargs={"extra": "data"},             # kwargs forwarded to the next task
        chain_context={"chain_id": "...", ...},     # loop-prevention state (auto-created if absent)
        chain_if_key="ok",                          # optional: only chain when result[key] is truthy
        chain_max_depth=4,                          # optional override (default 4)
        chain_allow_loop=False,                     # set True only to bypass depth guard
    )

``ChainableTask`` strips every ``chain_*`` kwarg before the task body receives
its arguments, so task functions need zero awareness of chaining.

``chain_kwargs`` is merged into the forwarded kwargs and also receives the
updated ``chain_context`` (with incremented ``chain_depth``).
"""

from __future__ import annotations

import logging
import uuid
from copy import deepcopy
from typing import Any, Dict

from celery import Task

from celery_app import celery

logger = logging.getLogger(__name__)

DEFAULT_CHAIN_MAX_DEPTH = 4

_CHAIN_KEYS = frozenset(
    {"chain_next", "chain_kwargs", "chain_context", "chain_if_key", "chain_max_depth", "chain_allow_loop"}
)


class ChainableTask(Task):
    """Generic base task that reads ``chain_*`` kwargs and may enqueue a follow-up.

    Rules (all enforced here, none inside task bodies):
    - ``chain_next`` absent / empty → silent no-op.
    - ``chain_if_key`` set → only chain when ``result[chain_if_key]`` is truthy.
    - Depth ≥ ``chain_max_depth`` and ``chain_allow_loop`` is False → blocked (logged).

    Implementation note
    -------------------
    Celery validates kwargs against the task signature inside ``apply_async``
    (before the message reaches the worker), so we cannot leave ``chain_*``
    keys in ``kwargs``.  Instead ``apply_async`` moves them into the task
    *headers* (a side-channel that Celery never validates against the
    signature).  ``__call__`` then reads them back from ``self.request.headers``
    before invoking the task body.
    """

    abstract = True

    def apply_async(self, args=None, kwargs=None, **options):
        kwargs = dict(kwargs or {})
        meta = _pop_chain_meta(kwargs)
        # Only populate headers when there is something to chain.
        if any(v is not None for v in meta.values()):
            headers = dict(options.pop("headers", None) or {})
            headers.update(meta)
            options["headers"] = headers
        return super().apply_async(args=args, kwargs=kwargs, **options)

    def __call__(self, *args, **kwargs):
        # Retrieve chain meta that was stashed in headers at dispatch time.
        meta = {k: (self.request.headers or {}).get(k) for k in _CHAIN_KEYS}
        result = self.run(*args, **kwargs)
        _maybe_chain(self.name, result, meta)
        return result


# ─────────────────────────────────────────────
# Internals
# ─────────────────────────────────────────────


def _pop_chain_meta(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Remove and return all ``chain_*`` keys from kwargs in-place."""
    return {k: kwargs.pop(k, None) for k in _CHAIN_KEYS}


def _maybe_fail_pending_prs_on_gate_failure(task_name: str, meta: Dict[str, Any], result: Any) -> None:
    """When a baseline task fails the gate check, fail all waiting PR runs.

    Only fires when chain_kwargs contains a ``project_id``, indicating this
    was a baseline→PR-fan-out chain. Exceptions are swallowed so they never
    mask the original task result.
    """
    chain_kwargs = meta.get("chain_kwargs") or {}
    project_id = chain_kwargs.get("project_id")
    if not project_id:
        return
    error = (
        (result or {}).get("error", "Baseline analysis failed")
        if isinstance(result, dict)
        else "Baseline analysis failed"
    )
    try:
        from services.pr_analysis_service import PRAnalysisService

        count = PRAnalysisService.fail_pending_baseline_runs(int(project_id), f"Baseline chain gate failed: {error}")
        if count:
            logger.warning(
                "Chain gate failure: failed %d PENDING_BASELINE runs for project=%s task=%s",
                count,
                project_id,
                task_name,
            )
    except Exception as exc:
        logger.warning(
            "Could not fail pending PR runs after gate failure for project=%s: %s",
            project_id,
            exc,
        )


def _maybe_chain(task_name: str, result: Any, meta: Dict[str, Any]) -> None:
    next_task = (meta.get("chain_next") or "").strip()
    if not next_task:
        return  # no-op — nothing to do

    # Conditional guard: only proceed when result contains the expected truthy key
    gate_key = (meta.get("chain_if_key") or "").strip()
    if gate_key:
        if not (isinstance(result, dict) and result.get(gate_key)):
            # Gate failed — if chain_kwargs has project_id, fail any waiting PR runs
            # as a safety net so they don't stay stuck in PENDING_BASELINE forever.
            _maybe_fail_pending_prs_on_gate_failure(task_name, meta, result)
            return

    ctx = deepcopy(meta.get("chain_context") or {})
    ctx.setdefault("chain_id", str(uuid.uuid4()))
    depth = int(ctx.get("chain_depth", 0) or 0)
    max_depth = int(meta.get("chain_max_depth") or ctx.get("chain_max_depth") or DEFAULT_CHAIN_MAX_DEPTH)
    allow_loop = bool(meta.get("chain_allow_loop"))

    if depth >= max_depth and not allow_loop:
        logger.warning(
            "Task chain blocked (depth limit): task=%s next=%s depth=%s max=%s",
            task_name,
            next_task,
            depth,
            max_depth,
        )
        return

    # Merge result dict into chain_kwargs so downstream tasks can use values
    # produced by this task (e.g. project_id resolved inside the task body).
    result_overlay = dict(result) if isinstance(result, dict) else {}
    forward_kwargs = {**result_overlay, **deepcopy(meta.get("chain_kwargs") or {})}
    forward_kwargs["chain_context"] = {
        **ctx,
        "chain_depth": depth + 1,
        "chain_max_depth": max_depth,
        "triggered_by": task_name,
    }

    logger.info(
        "Task chain dispatched: task=%s next=%s chain_id=%s depth=%s→%s",
        task_name,
        next_task,
        ctx["chain_id"],
        depth,
        depth + 1,
    )
    try:
        celery.send_task(next_task, kwargs=forward_kwargs)
    except Exception:
        logger.exception("Task chain dispatch failed: task=%s next=%s", task_name, next_task)
