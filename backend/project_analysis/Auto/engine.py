from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient
    from project_analysis.Auto.llm.gateway import LLMGateway

from project_analysis.Auto.ai_reasoner import ClaudeAIReasoner
from project_analysis.Auto.applier import (
    DRY_RUN,
    GitManager,
    PRCreator,
    apply_patch,
)
from project_analysis.Auto.classifier import FindingClassifier
from project_analysis.Auto.codemods.base import PatchResult
from project_analysis.Auto.confidence import score_confidence_detailed
from project_analysis.Auto.developer_prompt import build_developer_prompt
from project_analysis.Auto.diff_utils import apply_unified_diff
from project_analysis.Auto.exploit_context import ExploitContextExtractor
from project_analysis.Auto.fix_intent_builder import build_fix_intent
from project_analysis.Auto.fix_planner import FixPlanner
from project_analysis.Auto.intent_resolution import resolve_pattern_from_intent
from project_analysis.Auto.models import (
    AutoFixResult,
    FixPattern,
    FixType,
    MatchConditions,
    PatternFixability,
    Tier,
    ValidationResults,
    ValidationRules,
    skipped_validation_results,
)
from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.models import (
    STAGE_APPLY,
    STAGE_CLASSIFY,
    STAGE_PATCH,
    STAGE_TIER,
    STAGE_VALIDATE,
    STAGE_WATCHDOG,
    StageResult,
    StageStatus,
)
from project_analysis.Auto.orchestration.stage_recorder import StageRecorder
from project_analysis.Auto.orchestration.tracing import traced_stage_sync
from project_analysis.Auto.policy.defaults import max_tier1_changed_lines, max_tier1_files
from project_analysis.Auto.tiering import assign_tier, assign_tier_detailed
from project_analysis.Auto.validators import run_strict_validation

logger = logging.getLogger(__name__)


class _FindingTimeoutError(Exception):
    """Raised internally when a per-finding deadline is exceeded."""

    def __init__(self, strategy: str = "per_finding_timeout_no_patch") -> None:
        super().__init__(strategy)
        self.strategy = strategy


def _build_tier1_rollback_metadata(
    *,
    finding_id: str,
    pr_number: int,
    pr_url: str,
    base_branch: str,
    head_branch: str,
    merge_commit_sha: str,
    head_commit_sha_before_merge: str,
) -> dict[str, Any]:
    """Build the ``autofix_rollback`` dict stored on every successfully auto-merged Tier-1 finding.

    Run-id is left empty here and backfilled by the Celery task layer once
    the job_id is available, keeping ``AutoFixEngine`` decoupled from task IDs.
    """
    return {
        "run_id": "",  # backfilled by autofix_tasks after engine.run()
        "finding_id": finding_id,
        "tier": "TIER_1",
        "auto_merge_status": "merged",
        "pr_number": pr_number,
        "pr_url": pr_url,
        "base_branch": base_branch,
        "head_branch": head_branch,
        "merge_commit_sha": merge_commit_sha,
        "applied_commit_sha": merge_commit_sha,
        "head_commit_sha_before_merge": head_commit_sha_before_merge,
        "revert_status": "available",
        "revert_pr_number": None,
        "revert_pr_url": "",
        "revert_commit_sha": "",
        "revert_reason": "",
        "revert_error": "",
        "idempotency_key": f"autofix_revert:::{finding_id}:{merge_commit_sha}",
    }


class AutoFixEngine:
    def __init__(
        self,
        project_id: int,
        enable_ai_reasoner: bool = True,
        ai_reasoner: ClaudeAIReasoner | None = None,
        approved_tier2_finding_ids: set[str] | None = None,
        budget_manager: BudgetManager | None = None,
        github_client: GitHubClient | None = None,
        llm_gateway: LLMGateway | None = None,
        policy_evidence: Any | None = None,
        brain_context_by_finding: dict[str, dict[str, Any]] | None = None,
        verify_before_apply: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
        auto_merge: bool = False,
        run_id: str = "",
    ) -> None:
        self.project_id = project_id
        self.run_id = run_id
        self.classifier = FindingClassifier()
        self.exploit_extractor = ExploitContextExtractor()
        self.fix_planner = FixPlanner()
        self.dry_run = os.getenv("AUTOFIX_DRY_RUN", str(DRY_RUN)).strip().lower() in {"1", "true", "yes"}
        _raw_patterns = os.getenv("AUTOFIX_ALLOWED_PATTERNS", "").strip()
        self.allowed_auto_fix_patterns: set[str] | None = (
            {item.strip().lower() for item in _raw_patterns.split(",") if item.strip()} if _raw_patterns else None
        )
        self.approved_tier2_finding_ids = {
            str(x).strip() for x in (approved_tier2_finding_ids or set()) if str(x).strip()
        }
        self._budget_manager = budget_manager
        self._github_client = github_client
        self._auto_merge = auto_merge
        self._llm_gateway = llm_gateway
        self._default_policy_evidence = policy_evidence
        self._brain_context_by_finding: dict[str, dict[str, Any]] = {
            str(k): v for k, v in (brain_context_by_finding or {}).items() if isinstance(v, dict)
        }
        self._verify_before_apply = verify_before_apply
        self._current_policy_evidence: Any | None = None
        self._stage_recorder: StageRecorder | None = None
        # VFS source reader — lazy-init on first use; shared across all findings in a run
        self._source_reader: Any | None = None
        _org_id_raw = os.getenv("PROJECT_ANALYSIS_ORG_ID", "").strip()
        self._org_id: int | None = int(_org_id_raw) if _org_id_raw.isdigit() else None
        # Per-repo apply lock: serialises branch/commit/PR operations per repo so
        # parallel findings targeting the same repo don't create conflicting branches.
        self._repo_apply_locks: dict[str, threading.Lock] = {}
        self._repo_apply_locks_meta = threading.Lock()
        if ai_reasoner is not None:
            self.ai_reasoner = ai_reasoner
        else:
            self.ai_reasoner = ClaudeAIReasoner() if enable_ai_reasoner else None

    @contextmanager
    def with_stage_recording(self, recorder: StageRecorder):
        """Attach a per-finding stage recorder for ``_process_finding`` (D1-T2)."""
        prev = self._stage_recorder
        self._stage_recorder = recorder
        try:
            yield
        finally:
            self._stage_recorder = prev

    def _process_finding_staged(
        self,
        finding: dict[str, Any],
        index: int,
        policy_evidence: Any | None = None,
    ) -> tuple[AutoFixResult, list[StageResult]]:
        """Run ``_process_finding`` with stage timing; returns result + stage rows."""
        recorder = StageRecorder(enabled=True)
        with self.with_stage_recording(recorder):
            result = self._process_finding(finding, index, policy_evidence=policy_evidence)
        return result, recorder.get_results()

    def _sr_finish_watchdog(self, git_meta: dict[str, Any] | None = None) -> None:
        r = self._stage_recorder
        if not r:
            return
        wd_on = os.getenv("AUTOFIX_ENABLE_WATCHDOG", "").strip().lower() in ("1", "true", "yes")
        with traced_stage_sync("watchdog"):
            r.start_stage(STAGE_WATCHDOG)
            meta: dict[str, Any] = {
                "watchdog_status": "disabled" if not wd_on else "not_configured",
                "watchdog_window_id": None,
            }

            if wd_on and git_meta and git_meta.get("apply_status") == "applied_committed_pr_opened":
                meta = self._try_start_watchdog(git_meta)

            r.finish_stage(STAGE_WATCHDOG, StageStatus.SUCCEEDED, metadata=meta)

    def _try_start_watchdog(self, git_meta: dict[str, Any]) -> dict[str, Any]:
        """Attempt to start a background watchdog window for a successfully opened PR."""
        try:
            from project_analysis.Auto.watchdog.auto_revert import AutoRevert
            from project_analysis.Auto.watchdog.config import watchdog_policy_from_env
            from project_analysis.Auto.watchdog.models import WatchdogWindow
            from project_analysis.Auto.watchdog.monitors.ci_status import CIStatusMonitor
            from project_analysis.Auto.watchdog.persistence import InMemoryWatchdogPersistence
            from project_analysis.Auto.watchdog.service import WatchdogService

            pr_number = git_meta.get("pr_number")
            head_sha = git_meta.get("head_sha")
            branch = git_meta.get("branch", "")

            if not pr_number or not head_sha:
                logger.warning("Watchdog enabled but pr_number/head_sha missing from git_meta")
                return {"watchdog_status": "skipped_missing_pr_metadata", "watchdog_window_id": None}

            if self._github_client is None:
                logger.warning("Watchdog enabled but no GitHubClient available")
                return {"watchdog_status": "skipped_no_github_client", "watchdog_window_id": None}

            policy = watchdog_policy_from_env()
            persistence = InMemoryWatchdogPersistence()
            monitors = [CIStatusMonitor(self._github_client)]
            auto_revert = AutoRevert(self._github_client, persistence, dry_run=policy.dry_run)
            service = WatchdogService(monitors, auto_revert, persistence)

            window = WatchdogWindow(
                pr_number=pr_number,
                head_sha=head_sha,
                branch=branch,
                finding_id=git_meta.get("finding_id", ""),
                project_id=self.project_id,
                policy=policy,
            )

            window_id = service.start_background_window(window)
            logger.info("Watchdog window started: %s for PR #%s", window_id, pr_number)
            return {"watchdog_status": "watching", "watchdog_window_id": window_id}
        except Exception as exc:
            logger.warning("Failed to start watchdog: %s", exc)
            return {"watchdog_status": "start_failed", "watchdog_window_id": None}

    def _sr_skip_stages(self, names: tuple[str, ...], reason: str) -> None:
        r = self._stage_recorder
        if not r:
            return
        for n in names:
            r.skip_stage(n, reason)

    def run(self, validated_payload: dict[str, Any]) -> dict[str, Any]:
        from project_analysis.Auto.llm.cost_guard import reset_run_cost_guard

        reset_run_cost_guard()
        findings = validated_payload.get("findings") or validated_payload.get("verified_findings") or []
        self._batch_prefetch_sources(findings)
        results: list[dict[str, Any]] = []
        for idx, finding in enumerate(findings):
            try:
                result = self._process_finding(finding=finding, index=idx)
            except Exception as exc:
                logger.exception("AutoFix processing failed for finding index=%s: %s", idx, exc)
                result = self._no_fix_result(
                    finding_id=f"finding_{idx + 1}",
                    strategy="processing_error",
                    finding=findings[idx],
                )
            results.append(result.to_dict())

        _results_dicts = results
        _tier_counts: dict[str, int] = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
        _prs_opened = 0
        _auto_merges = 0
        _merges_pending = 0
        for _r in _results_dicts:
            _t = str(_r.get("tier") or "").upper()
            if _t in _tier_counts:
                _tier_counts[_t] += 1
            _meta = _r.get("metadata") or {}
            if _meta.get("pr_url") or _meta.get("pr_number"):
                _prs_opened += 1
            _ms = str(_meta.get("merge_status") or "")
            if _ms == "merged":
                _auto_merges += 1
            elif _ms == "queued":
                _merges_pending += 1
        return {
            "project_id": self.project_id,
            "total_findings": len(findings),
            "processed_findings": len(_results_dicts),
            "autofix_results": _results_dicts,
            "llm_run_metadata": self._build_llm_run_meta(),
            "run_summary": {
                "tier_1_count": _tier_counts["TIER_1"],
                "tier_2_count": _tier_counts["TIER_2"],
                "tier_3_count": _tier_counts["TIER_3"],
                "timeout_count": 0,
                "prs_opened": _prs_opened,
                "auto_merges_completed": _auto_merges,
                "auto_merges_pending_ci": _merges_pending,
                "elapsed_seconds": None,
                "concurrency": 1,
                "sla_deadline_seconds": None,
            },
        }

    def run_and_save(
        self,
        validated_payload: dict[str, Any],
        output_path: Path | None = None,
        deadline_monotonic: float | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        target = output_path or self._analysis_root() / "autofix_results.json"
        if deadline_monotonic is not None:
            report = self.run_parallel(
                validated_payload=validated_payload,
                deadline_monotonic=deadline_monotonic,
                output_path=target,
                job_id=job_id or self.run_id,
            )
        else:
            report = self.run(validated_payload=validated_payload)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(report, indent=2), encoding="utf-8")
        logger.info("AutoFix results saved: %s", target)
        return report

    # ------------------------------------------------------------------
    # Parallel execution path (SLA-aware)
    # ------------------------------------------------------------------

    def run_parallel(
        self,
        validated_payload: dict[str, Any],
        deadline_monotonic: float,
        output_path: Path | None = None,
        job_id: str = "",
    ) -> dict[str, Any]:
        """Process findings in parallel with bounded concurrency and SLA deadline.

        Up to ``AUTOFIX_FINDING_CONCURRENCY`` (default 5) findings run
        simultaneously.  Results are preserved in original finding order.
        One finding failure produces a Tier-3 result — it never fails the run.
        A per-finding timeout of ``AUTOFIX_PER_FINDING_TIMEOUT_SECONDS`` applies.
        The run stops accepting new findings when the SLA deadline is near.
        """
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer
        from project_analysis.Auto.llm.cost_guard import reset_run_cost_guard
        from project_analysis.Auto.sla_config import AutoFixSLAConfig

        sla_cfg = AutoFixSLAConfig.from_env()
        concurrency = sla_cfg.finding_concurrency
        per_finding_timeout = sla_cfg.per_finding_timeout_seconds
        # Reserve a buffer for finalisation / PR operations after the finding loop.
        deadline_buffer = 60.0

        reset_run_cost_guard()
        findings = validated_payload.get("findings") or validated_payload.get("verified_findings") or []
        total = len(findings)

        target = output_path or self._analysis_root() / "autofix_results.json"
        target.parent.mkdir(parents=True, exist_ok=True)

        checkpointer = AutoFixCheckpointer(
            output_path=target,
            job_id=job_id or self.run_id,
            total_findings=total,
        )

        # Warm the VFS cache once for all findings before spawning threads.
        self._batch_prefetch_sources(findings)

        run_start = time.monotonic()
        # Normalise all findings upfront (cheap, single-threaded).
        from project_analysis.Auto.finding_normalizer import normalize_finding_for_autofix

        normalised: list[dict[str, Any]] = []
        for idx, f in enumerate(findings):
            try:
                normalised.append(normalize_finding_for_autofix(f, index=idx))
            except Exception:
                normalised.append(f)

        results_ordered: list[dict[str, Any] | None] = [None] * total
        timeout_count = 0

        # Bounded-submit loop: only keep `concurrency` futures in-flight at once.
        # This prevents earlier deadline expiry for findings that sit in the pool
        # queue while waiting for a worker thread to pick them up.
        # Each finding gets a fresh processing deadline measured from the moment
        # a worker thread actually starts working on it (worker_started_at).
        # We pass queued_at_mono so the worker can measure queue wait time.
        with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="autofix_worker") as pool:
            future_to_idx: dict[Future[Any], int] = {}
            next_to_submit = 0

            def _submit_next() -> None:
                nonlocal next_to_submit
                while len(future_to_idx) < concurrency and next_to_submit < total:
                    remaining = deadline_monotonic - time.monotonic()
                    if remaining < deadline_buffer:
                        logger.warning(
                            "run_parallel: SLA deadline near (%.1fs remaining) — skipping findings %d-%d",
                            remaining,
                            next_to_submit,
                            total - 1,
                        )
                        break
                    idx = next_to_submit
                    next_to_submit += 1
                    queued_at_mono = time.monotonic()
                    fut = pool.submit(
                        self._process_finding_with_timeout,
                        finding=normalised[idx],
                        index=idx,
                        queued_at_mono=queued_at_mono,
                        deadline_monotonic=deadline_monotonic,
                        deadline_buffer=deadline_buffer,
                        per_finding_timeout=per_finding_timeout,
                        queue_wait_timeout=sla_cfg.queue_wait_timeout_seconds,
                        llm_repair_loop_timeout=sla_cfg.llm_repair_loop_timeout_seconds,
                    )
                    future_to_idx[fut] = idx

            # Seed the pool.
            _submit_next()

            while future_to_idx:
                # Wait for any one future to complete, then slot in a new one.
                done_fut = next(as_completed(future_to_idx))
                idx = future_to_idx.pop(done_fut)
                try:
                    result_dict = done_fut.result()
                except Exception as exc:
                    logger.exception("run_parallel: finding idx=%d raised: %s", idx, exc)
                    result_dict = self._no_fix_result(
                        finding_id=f"finding_{idx + 1}",
                        strategy="processing_error",
                        finding=normalised[idx] if idx < len(normalised) else {},
                    ).to_dict()

                # Fix: timeout_count reads top-level strategy, not metadata.strategy.
                strategy_str = str(result_dict.get("strategy") or "")
                if "per_finding_timeout" in strategy_str or "queue_wait_timeout" in strategy_str:
                    timeout_count += 1

                results_ordered[idx] = result_dict
                checkpointer.checkpoint_finding(idx, result_dict)
                # Submit the next finding now that a slot freed up.
                _submit_next()

        # Fill any skipped findings (SLA cut them off) with Tier-3 advisory.
        for idx in range(total):
            if results_ordered[idx] is None:
                result_dict = self._no_fix_result(
                    finding_id=f"finding_{idx + 1}",
                    strategy="sla_deadline_skipped",
                    finding=normalised[idx] if idx < len(normalised) else {},
                ).to_dict()
                results_ordered[idx] = result_dict
                checkpointer.checkpoint_finding(idx, result_dict)

        # Build LLM metadata.
        _llm_run_meta = self._build_llm_run_meta()

        elapsed = round(time.monotonic() - run_start, 1)
        processed_results = [r for r in results_ordered if r is not None]
        tier_counts = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
        prs_opened = 0
        auto_merges_completed = 0
        auto_merges_pending_ci = 0
        for r in processed_results:
            t = str(r.get("tier") or "").upper()
            if t in tier_counts:
                tier_counts[t] += 1
            meta = r.get("metadata") or {}
            if meta.get("pr_url") or meta.get("pr_number"):
                prs_opened += 1
            ms = str(meta.get("merge_status") or "")
            if ms == "merged":
                auto_merges_completed += 1
            elif ms == "queued":
                auto_merges_pending_ci += 1

        report = {
            "project_id": self.project_id,
            "total_findings": total,
            "processed_findings": len([r for r in results_ordered if r is not None]),
            "autofix_results": processed_results,
            "llm_run_metadata": _llm_run_meta,
            "run_summary": {
                "tier_1_count": tier_counts["TIER_1"],
                "tier_2_count": tier_counts["TIER_2"],
                "tier_3_count": tier_counts["TIER_3"],
                "timeout_count": timeout_count,
                "prs_opened": prs_opened,
                "auto_merges_completed": auto_merges_completed,
                "auto_merges_pending_ci": auto_merges_pending_ci,
                "elapsed_seconds": elapsed,
                "concurrency": concurrency,
                "sla_deadline_seconds": sla_cfg.total_sla_seconds,
            },
        }

        checkpointer.finalize(report)
        return report

    def _process_finding_with_timeout(
        self,
        finding: dict[str, Any],
        index: int,
        # New deadline parameters — per-finding deadline is computed at thread entry
        # so findings that wait in the pool queue get a fair processing budget.
        queued_at_mono: float = 0.0,
        deadline_monotonic: float = 0.0,
        deadline_buffer: float = 60.0,
        per_finding_timeout: float = 300.0,
        queue_wait_timeout: float = 1800.0,
        llm_repair_loop_timeout: float = 240.0,
        # Legacy single-deadline parameter retained for callers that pass it directly.
        finding_deadline: float | None = None,
    ) -> dict[str, Any]:
        """Wrap ``_process_finding`` with a per-finding SLA deadline.

        The processing deadline is measured from ``worker_started_at`` (the moment
        this thread begins executing), NOT from enqueue time.  This prevents findings
        that wait in the pool queue from expiring before a worker ever picks them up.

        A separate queue_wait_timeout enforces a cap on how long a finding may sit
        in the queue; if exceeded the finding gets strategy="queue_wait_timeout".

        If the deadline is exceeded before the finding completes, returns a
        Tier-2 or Tier-3 result depending on whether a patch was generated.
        The deadline is checked at key stage boundaries — we cannot forcibly
        interrupt a blocking LLM call mid-flight, but the LLM gateway has its
        own per-call timeout (``AUTOFIX_LLM_TIMEOUT_SECONDS``) so the worst-
        case overrun is bounded by the LLM call timeout.
        """
        finding_id = str(finding.get("id") or finding.get("finding_id") or f"finding_{index + 1}")
        worker_started_at = time.monotonic()

        # Measure queue wait; fail fast if the finding sat too long in the queue.
        queue_wait_seconds = 0.0
        if queued_at_mono > 0:
            queue_wait_seconds = worker_started_at - queued_at_mono
            if queue_wait_seconds > queue_wait_timeout:
                logger.warning(
                    "_process_finding_with_timeout: finding_id=%s waited %.1fs in queue "
                    "(limit %.0fs) — queue_wait_timeout",
                    finding_id,
                    queue_wait_seconds,
                    queue_wait_timeout,
                )
                result = self._no_fix_result(
                    finding_id=finding_id,
                    strategy="queue_wait_timeout",
                    finding=finding,
                )
                d = result.to_dict()
                d.setdefault("metadata", {}).update(
                    {
                        "timeout_stage": "queue_wait",
                        "queue_wait_seconds": round(queue_wait_seconds, 1),
                        "worker_started_at": round(worker_started_at, 3),
                    }
                )
                return d

        # Compute the actual processing deadline from worker_started_at.
        if finding_deadline is None:
            caps = [worker_started_at + per_finding_timeout]
            if deadline_monotonic > 0:
                caps.append(deadline_monotonic - deadline_buffer / 2)
            finding_deadline = min(caps)

        # LLM repair loop deadline derived from finding_deadline or independent budget.
        llm_deadline: float | None = None
        if llm_repair_loop_timeout > 0:
            llm_deadline = min(
                worker_started_at + llm_repair_loop_timeout,
                finding_deadline,
            )

        start = worker_started_at
        try:
            result = self._process_finding(
                finding=finding,
                index=index,
                finding_deadline=finding_deadline,
                llm_repair_loop_deadline=llm_deadline,
            )
            d = result.to_dict()
        except _FindingTimeoutError as exc:
            elapsed = round(time.monotonic() - start, 1)
            logger.info(
                "_process_finding_with_timeout: per-finding timeout for finding_id=%s elapsed=%.1fs strategy=%s",
                finding_id,
                elapsed,
                exc.strategy,
            )
            d = self._no_fix_result(
                finding_id=finding_id,
                strategy=exc.strategy,
                finding=finding,
            ).to_dict()
            d.setdefault("metadata", {})["timeout_stage"] = "processing"
        except Exception:
            elapsed = round(time.monotonic() - start, 1)
            logger.exception(
                "_process_finding_with_timeout: error for finding_id=%s elapsed=%.1fs",
                finding_id,
                elapsed,
            )
            d = self._no_fix_result(
                finding_id=finding_id,
                strategy="processing_error",
                finding=finding,
            ).to_dict()

        completed_at = time.monotonic()
        d.setdefault("metadata", {}).update(
            {
                "worker_started_at": round(worker_started_at, 3),
                "completed_at": round(completed_at, 3),
                "processing_seconds": round(completed_at - worker_started_at, 1),
                "queue_wait_seconds": round(queue_wait_seconds, 1),
            }
        )
        return d

    def _locate_source_via_search(self, finding: dict[str, Any]) -> Any | None:
        """Run the Source Locator for findings that have no direct path hints.

        Returns a ``SourceResolution`` or None when the locator is unavailable.
        """
        try:
            from project_analysis.Auto.source_locator import locate_source
            from project_analysis.Auto.source_reader import AutoFixSourceReader

            reader = AutoFixSourceReader(project_id=self.project_id)
            repo_full_name = getattr(self, "_repo_full_name", None) or (
                finding.get("repo") or finding.get("repository") or ""
            )
            return locate_source(
                finding=finding,
                project_id=self.project_id,
                source_reader=reader,
                repo_full_name=str(repo_full_name),
            )
        except Exception as exc:
            logger.debug("_locate_source_via_search failed: %s", exc)
            return None

    def _get_repo_apply_lock(self, repo_full_name: str) -> threading.Lock:
        """Return (or create) the per-repo apply lock."""
        with self._repo_apply_locks_meta:
            if repo_full_name not in self._repo_apply_locks:
                self._repo_apply_locks[repo_full_name] = threading.Lock()
            return self._repo_apply_locks[repo_full_name]

    @staticmethod
    def _build_llm_run_meta() -> dict[str, Any]:
        meta: dict[str, Any] = {"provider": "none", "model": "", "enabled": False}
        try:
            from project_analysis.Auto.llm.config import LLMConfig

            cfg = LLMConfig.from_env()
            meta = {
                "provider": cfg.provider,
                "model": cfg.model or "",
                "enabled": cfg.enabled,
                "is_real_provider": cfg.provider != "fake" and cfg.enabled,
            }
            if not cfg.enabled:
                logger.info("AutoFix: LLM is disabled (AUTOFIX_LLM_ENABLED=0)")
            elif cfg.provider == "fake":
                logger.warning("AutoFix: running with fake LLM provider — patches are placeholders")
        except Exception:
            pass
        try:
            from project_analysis.Auto.llm.cost_guard import get_run_cost_guard

            meta["cost_guard"] = get_run_cost_guard().to_metadata()
        except Exception:
            pass
        return meta

    def _brain_context_for_finding(
        self,
        finding: dict[str, Any],
        *,
        finding_id: str,
        index: int,
    ) -> dict[str, Any]:
        if not self._brain_context_by_finding:
            return {}
        candidate_ids = (
            finding_id,
            str(finding.get("id") or ""),
            str(finding.get("finding_id") or ""),
            f"finding_{index}",
            f"finding_{index + 1}",
        )
        for candidate in candidate_ids:
            if candidate and isinstance(self._brain_context_by_finding.get(candidate), dict):
                return self._brain_context_by_finding[candidate]
        return {}

    @staticmethod
    def _brain_prompt_context(brain_context: dict[str, Any]) -> dict[str, Any]:
        prompt_context = brain_context.get("prompt_context") if isinstance(brain_context, dict) else None
        return dict(prompt_context) if isinstance(prompt_context, dict) and prompt_context else {}

    @staticmethod
    def _brain_context_audit_metadata(brain_context: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(brain_context, dict) or not brain_context:
            return {}
        evidence = brain_context.get("evidence") if isinstance(brain_context.get("evidence"), dict) else {}
        prompt_context = (
            brain_context.get("prompt_context") if isinstance(brain_context.get("prompt_context"), dict) else {}
        )
        cite_atom_ids = [
            str(atom_id)[:120] for atom_id in (brain_context.get("cite_atom_ids") or []) if str(atom_id).strip()
        ][:25]
        audit: dict[str, Any] = {
            "has_prompt_context": bool(prompt_context),
            "evidence_keys": sorted(str(k) for k in evidence.keys())[:25],
            "prompt_context_keys": sorted(str(k) for k in prompt_context.keys())[:25],
        }
        if cite_atom_ids:
            audit["cite_atom_ids"] = cite_atom_ids
        if "source" in brain_context:
            audit["source"] = str(brain_context.get("source") or "")[:80]
        return {"brain_context_audit": audit}

    @staticmethod
    def _policy_evidence_from_brain_context(brain_context: dict[str, Any]) -> Any | None:
        evidence = brain_context.get("evidence") if isinstance(brain_context, dict) else None
        if not isinstance(evidence, dict) or not evidence:
            return None
        try:
            from project_analysis.Auto.llm.evidence import inject

            dependencies_raw = evidence.get("dependencies") or ()
            if isinstance(dependencies_raw, str):
                dependencies = (dependencies_raw,)
            elif isinstance(dependencies_raw, (list, tuple, set)):
                dependencies = tuple(str(dep) for dep in list(dependencies_raw)[:25])
            else:
                dependencies = ()
            unhealthy_raw = evidence.get("unhealthy_sources") or ()
            if isinstance(unhealthy_raw, str):
                unhealthy_sources = (unhealthy_raw,)
            elif isinstance(unhealthy_raw, (list, tuple, set)):
                unhealthy_sources = tuple(str(src) for src in list(unhealthy_raw)[:25])
            else:
                unhealthy_sources = ()
            metadata = {
                "source": "brain_context",
                "cite_atom_count": len(brain_context.get("cite_atom_ids") or []),
            }
            return inject(
                has_tests=bool(evidence.get("has_tests")),
                has_owner=bool(evidence.get("has_owner")),
                is_hot_path=bool(evidence.get("is_hot_path")),
                recent_incidents=bool(evidence.get("recent_incidents")),
                dependencies=dependencies,
                route_hint=str(evidence.get("route_hint") or "") or None,
                entrypoint_hint=str(evidence.get("entrypoint_hint") or "") or None,
                prior_autofix_attempts=int(evidence.get("prior_autofix_attempts") or 0),
                partial=bool(evidence.get("partial", False)),
                source="context_graph",
                unhealthy_sources=unhealthy_sources,
                metadata=metadata,
            )
        except Exception as exc:
            logger.debug("AutoFix brain evidence injection failed: %s", exc)
            return None

    def _process_finding(
        self,
        finding: dict[str, Any],
        index: int,
        policy_evidence: Any | None = None,
        finding_deadline: float | None = None,
        llm_repair_loop_deadline: float | None = None,
    ) -> AutoFixResult:
        r = self._stage_recorder
        explicit_policy_evidence = policy_evidence if policy_evidence is not None else self._default_policy_evidence
        ev_summary = explicit_policy_evidence
        self._current_policy_evidence = ev_summary

        # Check per-finding deadline before expensive work begins.
        if finding_deadline is not None and time.monotonic() > finding_deadline:
            raise _FindingTimeoutError("per_finding_timeout_no_patch")

        if r:
            with traced_stage_sync("classify"):
                r.start_stage(STAGE_CLASSIFY)
        from project_analysis.Auto.finding_normalizer import normalize_finding_for_autofix

        finding = normalize_finding_for_autofix(finding, index=index)
        finding_id = str(finding.get("id") or finding.get("finding_id") or f"finding_{index + 1}")
        brain_context = self._brain_context_for_finding(finding, finding_id=finding_id, index=index)
        brain_prompt_context = self._brain_prompt_context(brain_context)
        brain_audit_metadata = self._brain_context_audit_metadata(brain_context)
        if ev_summary is None:
            ev_summary = self._policy_evidence_from_brain_context(brain_context)
        self._current_policy_evidence = ev_summary
        exploit_ctx = self.exploit_extractor.extract(finding, finding_id)
        fix_plan = self.fix_planner.plan(exploit_ctx)

        # VFS-primary source resolution: try VFS first, fall back to disk.
        source_ctx = self._read_source(finding)
        if source_ctx is not None:
            source_file = self._source_ctx_to_path(source_ctx)
            language = source_ctx.language or self._language_from_path(source_file)
            original_code: str | None = source_ctx.source_text
        else:
            source_file = self._resolve_source_path(finding)
            language = self._language_from_path(source_file)
            original_code = self._safe_read_source(source_file)

        # True when we have usable source content (VFS ctx or real on-disk file).
        _source_available = source_ctx is not None or (source_file is not None and source_file.is_file())
        # Metadata collected before v2_meta is formally initialized (e.g. language mismatch).
        _early_mismatch_meta: dict[str, Any] = {}

        fix_intent = build_fix_intent(fix_plan, finding, source_file)
        if str(fix_intent.location.get("intent_bounds") or "pass") == "fail":
            if r:
                r.finish_stage(STAGE_CLASSIFY, StageStatus.SUCCEEDED)
                self._sr_skip_stages(
                    (STAGE_PATCH, STAGE_VALIDATE, STAGE_TIER, STAGE_APPLY),
                    "intent_bounds_invalid",
                )
                self._sr_finish_watchdog()
            result = self._no_fix_result(
                finding_id=finding_id,
                strategy="intent_bounds_invalid",
                pattern_id="",
                exploit_context=exploit_ctx.to_dict(),
                fix_intent=fix_intent.to_dict(),
                finding=finding,
                source_file=source_file,
                original_code=original_code,
                source_ctx=source_ctx,
            )
            result.metadata.update(brain_audit_metadata)
            return result
        intent_ib = str(fix_intent.location.get("intent_bounds") or "pass")
        pattern: FixPattern | None = None
        if _source_available:
            intent_pattern = resolve_pattern_from_intent(fix_intent, language)
            classifier_pattern = self.classifier.classify(finding)
            if (
                intent_pattern is not None
                and classifier_pattern is not None
                and intent_pattern.id == "hardcoded_secret"
                and classifier_pattern.id != intent_pattern.id
                and self._pattern_supports_language(classifier_pattern, language)
            ):
                # Intent MOVE_TO_ENV is broad for runtime findings; prefer a more specific classifier hit.
                pattern = classifier_pattern
            elif intent_pattern is not None and self._pattern_supports_language(intent_pattern, language):
                pattern = intent_pattern
            elif classifier_pattern is not None and self._pattern_supports_language(classifier_pattern, language):
                pattern = classifier_pattern
            elif intent_pattern is not None or classifier_pattern is not None:
                # Pattern found but no codemod for this language.  Do NOT Tier-3
                # here — pass the mismatch info as context to the Patch Generator
                # Agent via the repair loop.  pattern stays None so the repair-loop
                # path at line 380+ handles it with full LLM context.
                _mismatch_pattern_id = (classifier_pattern.id if classifier_pattern else "") or (
                    intent_pattern.id if intent_pattern else ""
                )
                # Store temporarily; merged into v2_meta after it is initialized below.
                _early_mismatch_meta = {
                    "pattern_language_mismatch": True,
                    "mismatch_pattern_id": _mismatch_pattern_id,
                    "mismatch_language": language,
                }
                logger.debug(
                    "AutoFix: pattern_language_mismatch finding=%s pattern=%s lang=%s — "
                    "routing to Patch Generator Agent",
                    finding_id,
                    _mismatch_pattern_id,
                    language,
                )
        v2_meta: dict[str, Any] = {
            "fix_plan": fix_plan.to_dict(),
            "source_origin": source_ctx.source_origin
            if source_ctx is not None
            else ("local_fallback" if source_file is not None and source_file.is_file() else "unknown"),
        }
        v2_meta.update(brain_audit_metadata)
        # Merge any early-detected metadata (e.g. pattern_language_mismatch) that
        # was collected before v2_meta was initialized.
        if _early_mismatch_meta:
            v2_meta.update(_early_mismatch_meta)
        if source_ctx is not None and source_ctx.debug_metadata:
            v2_meta["source_debug"] = source_ctx.debug_metadata
        if not _source_available:
            # --- Source Locator: try to discover source files via VFS search ---
            _source_resolution = self._locate_source_via_search(finding)
            if _source_resolution is not None and _source_resolution.status in (
                "resolved",
                "medium_confidence",
            ):
                # Resolution found via search — use it.
                v2_meta.update(_source_resolution.to_metadata())
                if _source_resolution.primary_source is not None:
                    source_ctx = _source_resolution.primary_source
                    source_file = self._source_ctx_to_path(source_ctx)
                    language = source_ctx.language or self._language_from_path(source_file)
                    original_code = source_ctx.source_text
                    _source_available = True
                elif _source_resolution.primary_path:
                    # Update finding with discovered path and retry disk resolve.
                    _augmented = {**finding, "file_path": _source_resolution.primary_path}
                    source_file = self._resolve_source_path(_augmented)
                    language = self._language_from_path(source_file)
                    original_code = self._safe_read_source(source_file)
                    _source_available = source_file is not None and source_file.is_file()
                # For medium_confidence, record that tier is capped at 2.
                if _source_resolution.status == "medium_confidence":
                    v2_meta["source_resolution_tier_cap"] = "TIER_2"
            else:
                _sr_meta: dict[str, Any] = {}
                if _source_resolution is not None:
                    _sr_meta = _source_resolution.to_metadata()

            if not _source_available:
                if r:
                    r.finish_stage(STAGE_CLASSIFY, StageStatus.SUCCEEDED)
                    self._sr_skip_stages(
                        (STAGE_PATCH, STAGE_VALIDATE, STAGE_TIER, STAGE_APPLY),
                        "source_unavailable",
                    )
                    self._sr_finish_watchdog()
                result = self._no_fix_result(
                    finding_id=finding_id,
                    strategy="source_unavailable",
                    pattern_id=pattern.id if pattern else "",
                    exploit_context=exploit_ctx.to_dict(),
                    fix_intent=fix_intent.to_dict(),
                    finding=finding,
                    source_file=source_file,
                    original_code=original_code,
                    source_ctx=source_ctx,
                )
                if _source_resolution is not None:
                    result.metadata.update(_source_resolution.to_metadata())
                result.metadata.update(brain_audit_metadata)
                return result
        if original_code is None:
            original_code = self._resolve_source_text(
                source_file,
                original_code=original_code,
                source_ctx=source_ctx,
            )
            if original_code is None:
                raise FileNotFoundError(f"source unavailable on disk: {source_file}")
        if r:
            r.finish_stage(STAGE_CLASSIFY, StageStatus.SUCCEEDED)
        if pattern is None:
            # 0. Try learned codemode registry before LLM.
            learned_result = self._try_learned_codemode(
                finding_id=finding_id,
                finding=finding,
                source_file=source_file,
                language=language,
                file_content=original_code or "",
                exploit_ctx=exploit_ctx,
            )
            if learned_result is not None:
                learned_result.metadata.update(brain_audit_metadata)
                if r:
                    self._sr_finish_watchdog(git_meta=learned_result.metadata)
                return learned_result

            # 1. Use the repair loop (generate → simulate → repair) when enabled.
            from project_analysis.Auto.policy.defaults import use_repair_loop

            if use_repair_loop() and self._resolve_llm_gateway() is not None:
                if r:
                    with traced_stage_sync("patch"):
                        r.start_stage(STAGE_PATCH)
                    with traced_stage_sync("validate"):
                        r.start_stage(STAGE_VALIDATE)
                    with traced_stage_sync("tier"):
                        r.start_stage(STAGE_TIER)
                    with traced_stage_sync("apply"):
                        r.start_stage(STAGE_APPLY)
                out = self._run_repair_loop_for_finding(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id="unknown_pattern",
                    source_file=source_file,
                    language=language,
                    file_content=original_code or "",
                    fix_intent=str(fix_intent.to_dict() if fix_intent else ""),
                    base_result=None,
                    exploit_ctx=exploit_ctx,
                    source_ctx=source_ctx,
                    brain_context=brain_prompt_context,
                    brain_context_audit_metadata=brain_audit_metadata,
                    llm_repair_loop_deadline=llm_repair_loop_deadline,
                )
                if r:
                    r.finish_stage(
                        STAGE_APPLY,
                        StageStatus.SUCCEEDED,
                        metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                    )
                    self._sr_finish_watchdog(git_meta=out.metadata)
                return out

            if r:
                with traced_stage_sync("patch"):
                    r.start_stage(STAGE_PATCH)
            ai_patch = self._attempt_ai_patch(
                finding=finding,
                source_file=source_file,
                language=language,
                file_content=original_code,
                fix_intent=fix_intent,
            )
            if not ai_patch.success:
                if r:
                    r.finish_stage(STAGE_PATCH, StageStatus.FAILED, error="ai_patch_failed")
                    self._sr_skip_stages(
                        (STAGE_VALIDATE, STAGE_TIER, STAGE_APPLY),
                        "no_pattern_match",
                    )
                    self._sr_finish_watchdog()
                result = self._no_fix_result(
                    finding_id=finding_id,
                    strategy="no_pattern_match",
                    exploit_context=exploit_ctx.to_dict(),
                    fix_intent=fix_intent.to_dict(),
                    finding=finding,
                    source_file=source_file,
                    original_code=original_code,
                )
                result.metadata.update(brain_audit_metadata)
                return result
            unknown_pattern = self._unknown_pattern()
            if r:
                r.finish_stage(STAGE_PATCH, StageStatus.SUCCEEDED)
                with traced_stage_sync("validate"):
                    r.start_stage(STAGE_VALIDATE)
            validation, ev = self._validate_patch(
                language=language,
                patch_result=ai_patch,
                finding=finding,
                exploit_context=exploit_ctx,
                intent_bounds=intent_ib,
            )
            if r:
                r.finish_stage(STAGE_VALIDATE, StageStatus.SUCCEEDED)
                with traced_stage_sync("tier"):
                    r.start_stage(STAGE_TIER)
            _conf_decision = score_confidence_detailed(
                pattern=unknown_pattern,
                validation=validation,
                diff=ai_patch.diff,
                ai_assisted=True,
                exploit_validation=ev,
                exploit_type=exploit_ctx.exploit_type,
                evidence=ev_summary,
            )
            confidence = _conf_decision.score
            _tier_decision = assign_tier_detailed(
                pattern=unknown_pattern,
                validation=validation,
                confidence=_conf_decision,
                has_patch=ai_patch.success,
                ai_assisted=True,
                exploit_status=ev.status,
                exploit_type=exploit_ctx.exploit_type,
                severity=str(finding.get("severity") or ""),
                diff=ai_patch.diff,
                evidence=ev_summary,
            )
            tier_out = assign_tier(
                pattern=unknown_pattern,
                validation=validation,
                confidence=confidence,
                has_patch=ai_patch.success,
                ai_assisted=True,
                exploit_status=ev.status,
                exploit_type=exploit_ctx.exploit_type,
                severity=str(finding.get("severity") or ""),
                diff=ai_patch.diff,
                evidence=ev_summary,
            )
            tier = tier_out.tier
            tier_reason = tier_out.tier_reason
            v2_meta["confidence_decision"] = _conf_decision.to_dict()
            v2_meta["tier_decision"] = _tier_decision.to_dict()
            if r:
                r.finish_stage(STAGE_TIER, StageStatus.SUCCEEDED)
            result_meta = {"file_path": source_file.as_posix(), **ai_patch.metadata, **v2_meta}
            result_meta = self._merge_tier3_developer_assist(
                tier,
                result_meta,
                finding,
                source_file,
                original_code or "",
                exploit_ctx.to_dict(),
                fix_intent.to_dict(),
                "ai_assisted_unknown",
            )
            base_result = AutoFixResult(
                finding_id=finding_id,
                pattern_id="unknown_pattern",
                tier=tier,
                patch=ai_patch.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="ai_assisted_unknown",
                metadata=result_meta,
                exploit_context=exploit_ctx.to_dict(),
                fix_intent=fix_intent.to_dict(),
                exploit_validation=ev.to_dict(),
                tier_reason=tier_reason,
            )
            if r:
                with traced_stage_sync("apply"):
                    r.start_stage(STAGE_APPLY)
            if tier == Tier.TIER_2 and ai_patch.success:
                if finding_id in self.approved_tier2_finding_ids:
                    # Pre-approved: apply patch and open a merge-ready PR.
                    out = self._auto_apply_tier2_if_approved(
                        finding_id=finding_id,
                        finding=finding,
                        pattern_id="unknown_pattern",
                        patch_result=ai_patch,
                        confidence=confidence,
                        validation=validation,
                        source_file=source_file,
                        base_result=base_result,
                        exploit_ctx=exploit_ctx,
                    )
                else:
                    # Not pre-approved: auto-open a review PR without merging.
                    _tier1_reason = ", ".join(str(r) for r in (base_result.tier_reason if base_result else ()))
                    _sim_summary = str(
                        (base_result.metadata or {}).get("pre_tier_simulation", {}).get("reasoning", "Not available.")
                        if base_result
                        else "Not available."
                    )
                    out = self._auto_open_tier2_pr(
                        finding_id=finding_id,
                        finding=finding,
                        pattern_id="unknown_pattern",
                        patch_result=ai_patch,
                        confidence=confidence,
                        validation=validation,
                        source_file=source_file,
                        base_result=base_result,
                        exploit_ctx=exploit_ctx,
                        source_ctx=source_ctx,
                        tier1_skip_reason=_tier1_reason or "Patch requires human review.",
                        simulation_result_summary=_sim_summary,
                    )
                if r:
                    r.finish_stage(
                        STAGE_APPLY,
                        StageStatus.SUCCEEDED,
                        metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                    )
                    self._sr_finish_watchdog(git_meta=out.metadata)
                return out
            out = self._auto_apply_tier1_if_allowed(
                finding_id=finding_id,
                finding=finding,
                pattern_id="unknown_pattern",
                tier=tier,
                patch_result=ai_patch,
                confidence=confidence,
                validation=validation,
                strategy="ai_assisted_unknown",
                source_file=source_file,
                base_result=base_result,
                exploit_ctx=exploit_ctx,
                source_ctx=source_ctx,
            )
            if r:
                r.finish_stage(
                    STAGE_APPLY,
                    StageStatus.SUCCEEDED,
                    metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                )
                self._sr_finish_watchdog(git_meta=out.metadata)
            return out
            # No registered codemod pattern. Use unknown_pattern so the full
            # v2 pipeline (deterministic stages → repair_loop_v2 → advisory)
            # runs via _apply_codemod_v2 instead of the old _attempt_ai_patch
            # shortcut that bypassed generate_patch() entirely.
            pattern = self._unknown_pattern()
            v2_meta["pattern_from_unknown"] = True
        if not self._pattern_supports_language(pattern, language):
            # Pattern codemod is language-specific but file language doesn't match.
            # Do NOT Tier-3 — fall back to the repair loop with the pattern name
            # as context so the Patch Generator Agent can still attempt a fix.
            _mismatch_pid = pattern.id
            v2_meta["pattern_language_mismatch"] = True
            v2_meta["mismatch_pattern_id"] = _mismatch_pid
            v2_meta["mismatch_language"] = language
            logger.debug(
                "AutoFix: pattern_language_mismatch finding=%s pattern=%s lang=%s — routing to Patch Generator Agent",
                finding_id,
                _mismatch_pid,
                language,
            )
            from project_analysis.Auto.policy.defaults import use_repair_loop as _use_repair_loop_mismatch

            if _use_repair_loop_mismatch() and self._resolve_llm_gateway() is not None:
                if r:
                    with traced_stage_sync("patch"):
                        r.start_stage(STAGE_PATCH)
                    with traced_stage_sync("validate"):
                        r.start_stage(STAGE_VALIDATE)
                    with traced_stage_sync("tier"):
                        r.start_stage(STAGE_TIER)
                    with traced_stage_sync("apply"):
                        r.start_stage(STAGE_APPLY)
                out = self._run_repair_loop_for_finding(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id=_mismatch_pid,
                    source_file=source_file,
                    language=language,
                    file_content=original_code or "",
                    fix_intent=str(fix_intent.to_dict() if fix_intent else ""),
                    base_result=None,
                    exploit_ctx=exploit_ctx,
                    source_ctx=source_ctx,
                    brain_context=brain_prompt_context,
                    brain_context_audit_metadata=brain_audit_metadata,
                    llm_repair_loop_deadline=llm_repair_loop_deadline,
                )
                if r:
                    r.finish_stage(
                        STAGE_APPLY,
                        StageStatus.SUCCEEDED,
                        metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                    )
                    self._sr_finish_watchdog(git_meta=out.metadata)
                return out
            # LLM gateway unavailable — fall through to Tier-3 advisory only.
            if r:
                with traced_stage_sync("patch"):
                    r.start_stage(STAGE_PATCH)
                    r.finish_stage(STAGE_PATCH, StageStatus.FAILED, error="pattern_language_mismatch_no_llm")
                self._sr_skip_stages(
                    (STAGE_VALIDATE, STAGE_TIER, STAGE_APPLY),
                    "pattern_language_mismatch_no_llm",
                )
                self._sr_finish_watchdog()
            result = self._no_fix_result(
                finding_id=finding_id,
                pattern_id=pattern.id,
                strategy="pattern_language_mismatch_no_llm",
                exploit_context=exploit_ctx.to_dict(),
                fix_intent=fix_intent.to_dict(),
                finding=finding,
                source_file=source_file,
                original_code=original_code,
            )
            result.metadata.update(brain_audit_metadata)
            return result

        v2_meta["pattern_fixability"] = self._pattern_fixability_dict(pattern)
        if r:
            with traced_stage_sync("patch"):
                r.start_stage(STAGE_PATCH)
        patch_result = self._apply_codemod(
            pattern=pattern,
            finding=finding,
            source_file=source_file,
            original_code=original_code,
        )
        from project_analysis.Auto.policy.defaults import use_repair_loop as _use_repair_loop_codemod

        if _use_repair_loop_codemod() and self._resolve_llm_gateway() is not None:
            codemod_hint: dict[str, Any] | None = None
            if patch_result.success and patch_result.diff.strip():
                codemod_hint = {
                    "success": True,
                    "diff": patch_result.diff,
                    "explanation": str(patch_result.metadata.get("reason") or ""),
                    "metadata": dict(patch_result.metadata),
                }
                v2_meta["deterministic_codemod_hint"] = True
                logger.info(
                    "AutoFix: codemod produced patch for finding=%s — invoking Patch Generator Agent with hint",
                    finding_id,
                )
            else:
                v2_meta["deterministic_codemod_failed"] = True
                v2_meta["deterministic_failure_reason"] = str(
                    patch_result.metadata.get("reason")
                    or patch_result.metadata.get("fallback_reason")
                    or "codemod_failed"
                )
                codemod_hint = {
                    "success": False,
                    "failure_reason": v2_meta["deterministic_failure_reason"],
                }
                logger.info(
                    "AutoFix: codemod miss for finding=%s pattern=%s — routing to Patch Generator Agent",
                    finding_id,
                    pattern.id,
                )
            if r:
                r.finish_stage(
                    STAGE_PATCH,
                    StageStatus.SUCCEEDED if patch_result.success else StageStatus.FAILED,
                    error=None if patch_result.success else "deterministic_codemod_failed",
                )
                with traced_stage_sync("validate"):
                    r.start_stage(STAGE_VALIDATE)
                with traced_stage_sync("tier"):
                    r.start_stage(STAGE_TIER)
                with traced_stage_sync("apply"):
                    r.start_stage(STAGE_APPLY)
            out = self._run_repair_loop_for_finding(
                finding_id=finding_id,
                finding=finding,
                pattern_id=pattern.id,
                source_file=source_file,
                language=language,
                file_content=original_code or "",
                fix_intent=str(fix_intent.to_dict() if fix_intent else ""),
                base_result=None,
                exploit_ctx=exploit_ctx,
                codemod_hint=codemod_hint,
                source_ctx=source_ctx,
                brain_context=brain_prompt_context,
                brain_context_audit_metadata=brain_audit_metadata,
                llm_repair_loop_deadline=llm_repair_loop_deadline,
            )
            if r:
                r.finish_stage(
                    STAGE_APPLY,
                    StageStatus.SUCCEEDED,
                    metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                )
                self._sr_finish_watchdog(git_meta=out.metadata)
            return out
        if r:
            r.finish_stage(STAGE_PATCH, StageStatus.SUCCEEDED if patch_result.success else StageStatus.FAILED)
            with traced_stage_sync("validate"):
                r.start_stage(STAGE_VALIDATE)
        validation, ev = self._validate_patch(
            language=language,
            patch_result=patch_result,
            finding=finding,
            exploit_context=exploit_ctx,
            intent_bounds=intent_ib,
        )
        # [D2-T4] Use policy-v2 detailed evaluators so ConfidenceDecision and
        # TierDecision metadata can be stored in the result.  The public API
        # (score_confidence / assign_tier) return types are unchanged.
        #
        # Detect LLM-generated patches from v2 repair loop (unknown_pattern
        # redirected path, or bounded/hybrid LLM stages).  When the patch was
        # produced by an LLM, set ai_assisted=True and carry simulation_passed
        # from the repair_loop_v2 metadata so the evaluator can promote to Tier 1.
        _patch_is_llm = str(patch_result.metadata.get("generated_by", "")) == "llm" or str(
            patch_result.metadata.get("patch_source", "")
        ).startswith(("llm", "bounded_llm", "hybrid_llm"))
        _sim_passed_from_v2: bool | None = (
            bool(patch_result.metadata["simulation_passed"]) if "simulation_passed" in patch_result.metadata else None
        )
        if _sim_passed_from_v2 is not None:
            v2_meta["repair_loop_v2_simulation_passed"] = _sim_passed_from_v2

        _conf_decision = score_confidence_detailed(
            pattern=pattern,
            validation=validation,
            diff=patch_result.diff,
            ai_assisted=_patch_is_llm,
            exploit_validation=ev,
            exploit_type=exploit_ctx.exploit_type,
            evidence=ev_summary,
        )
        confidence = _conf_decision.score
        _tier_decision = assign_tier_detailed(
            pattern=pattern,
            validation=validation,
            confidence=_conf_decision,
            has_patch=patch_result.success,
            ai_assisted=_patch_is_llm,
            exploit_status=ev.status,
            exploit_type=exploit_ctx.exploit_type,
            severity=str(finding.get("severity") or ""),
            diff=patch_result.diff,
            evidence=ev_summary,
            simulation_passed=_sim_passed_from_v2,
            simulation_confidence=float(patch_result.metadata.get("simulation_confidence", 0.0) or 0.0)
            if _sim_passed_from_v2 is not None
            else None,
            exploit_validation=ev,
        )
        confidence = _conf_decision.score
        tier_out = assign_tier(
            pattern=pattern,
            validation=validation,
            confidence=confidence,
            has_patch=patch_result.success,
            ai_assisted=_patch_is_llm,
            exploit_status=ev.status,
            exploit_type=exploit_ctx.exploit_type,
            severity=str(finding.get("severity") or ""),
            diff=patch_result.diff,
            evidence=ev_summary,
            simulation_passed=_sim_passed_from_v2,
            simulation_confidence=float(patch_result.metadata.get("simulation_confidence", 0.0) or 0.0)
            if _sim_passed_from_v2 is not None
            else None,
            exploit_validation=ev,
        )
        tier = tier_out.tier
        tier_reason = tier_out.tier_reason
        # Store policy-v2 decision metadata (additive — existing fields unchanged).
        v2_meta["confidence_decision"] = _conf_decision.to_dict()
        v2_meta["tier_decision"] = _tier_decision.to_dict()
        # strategy label: use "ai_assisted_unknown" whenever we routed through the
        # unknown_pattern synthetic placeholder, regardless of whether LLM produced
        # a patch (advisory paths also carry this label for audit traceability).
        strategy = "ai_assisted_unknown" if v2_meta.get("pattern_from_unknown") else pattern.fix_type.value.lower()
        # Tier 2 AI refinement: only run when the current patch is deterministic
        # and repair_loop_v2 has NOT already been through the LLM cycle.
        # When v2 already produced an LLM patch (even Tier 2), skip the additional
        # _attempt_ai_patch refinement to avoid redundant LLM calls.
        _should_do_tier2_refinement = (
            tier == Tier.TIER_2 and not _patch_is_llm and not v2_meta.get("pattern_from_unknown")
        )
        tier2_refinement = _should_do_tier2_refinement
        if r and not tier2_refinement:
            r.finish_stage(STAGE_VALIDATE, StageStatus.SUCCEEDED)
            r.finish_stage(STAGE_TIER, StageStatus.SUCCEEDED)

        # Tier 2: mandatory AI refinement when enabled (replace deterministic patch with AI version when successful).
        if tier == Tier.TIER_2:
            ai_patch = self._attempt_ai_patch(
                finding=finding,
                source_file=source_file,
                language=language,
                file_content=original_code,
                fix_intent=fix_intent,
            )
            if ai_patch.success:
                ai_validation, ai_ev = self._validate_patch(
                    language=language,
                    patch_result=ai_patch,
                    finding=finding,
                    exploit_context=exploit_ctx,
                    intent_bounds=intent_ib,
                )
                ai_conf_decision = score_confidence_detailed(
                    pattern=pattern,
                    validation=ai_validation,
                    diff=ai_patch.diff,
                    ai_assisted=True,
                    exploit_validation=ai_ev,
                    exploit_type=exploit_ctx.exploit_type,
                    evidence=ev_summary,
                )
                ai_confidence = ai_conf_decision.score
                # Run in-memory simulation BEFORE tier assignment so the
                # policy evaluator can use simulation_passed when deciding
                # whether an LLM patch qualifies for Tier-1.
                ai_sim_result = self._run_pre_tier_llm_simulation(
                    patch_result=ai_patch,
                    finding=finding,
                    source_file=source_file,
                    language=language,
                )
                ai_sim_passed: bool | None = ai_sim_result.simulation_complete if ai_sim_result is not None else None

                ai_tier_decision = assign_tier_detailed(
                    pattern=pattern,
                    validation=ai_validation,
                    confidence=ai_conf_decision,
                    has_patch=ai_patch.success,
                    ai_assisted=True,
                    exploit_status=ai_ev.status,
                    exploit_type=exploit_ctx.exploit_type,
                    severity=str(finding.get("severity") or ""),
                    diff=ai_patch.diff,
                    evidence=ev_summary,
                    simulation_passed=ai_sim_passed,
                    simulation_confidence=float((ai_sim_result.confidence if ai_sim_result is not None else 0.0) or 0.0)
                    if ai_sim_passed is not None
                    else None,
                    exploit_validation=ai_ev,
                )
                ai_tier_out = assign_tier(
                    pattern=pattern,
                    validation=ai_validation,
                    confidence=ai_confidence,
                    has_patch=ai_patch.success,
                    ai_assisted=True,
                    exploit_status=ai_ev.status,
                    exploit_type=exploit_ctx.exploit_type,
                    severity=str(finding.get("severity") or ""),
                    diff=ai_patch.diff,
                    evidence=ev_summary,
                    simulation_passed=ai_sim_passed,
                    simulation_confidence=float((ai_sim_result.confidence if ai_sim_result is not None else 0.0) or 0.0)
                    if ai_sim_passed is not None
                    else None,
                    exploit_validation=ai_ev,
                )
                ai_tier = ai_tier_out.tier
                # Tier-1 is now allowed for LLM-assisted patches when policy
                # enables it and simulation passes.  The policy evaluator reads
                # simulation_passed from the FixCandidateSummary built above.
                validation = ai_validation
                confidence = ai_confidence
                tier = ai_tier
                tier_reason = ai_tier_out.tier_reason
                ev = ai_ev
                strategy = "ai_assisted_refinement"
                if ai_sim_result is not None:
                    v2_meta["pre_tier_simulation"] = ai_sim_result.to_dict()
                v2_meta["confidence_decision"] = ai_conf_decision.to_dict()
                v2_meta["tier_decision"] = ai_tier_decision.to_dict()
                patch_result = PatchResult(
                    original_code=ai_patch.original_code,
                    modified_code=ai_patch.modified_code,
                    diff=ai_patch.diff,
                    success=ai_patch.success,
                    metadata={**ai_patch.metadata, "tier2_ai_refinement": "applied"},
                )
            else:
                tier_reason = (*tier_reason, "tier2_ai_refinement_failed")
                patch_result = PatchResult(
                    original_code=patch_result.original_code,
                    modified_code=patch_result.modified_code,
                    diff=patch_result.diff,
                    success=patch_result.success,
                    metadata={**patch_result.metadata, "tier2_ai_refinement": "failed"},
                )
        if r and tier2_refinement:
            r.finish_stage(STAGE_VALIDATE, StageStatus.SUCCEEDED)
            r.finish_stage(STAGE_TIER, StageStatus.SUCCEEDED)
        logger.info(
            "AutoFix transform finding=%s pattern=%s success=%s tier=%s confidence=%s",
            finding_id,
            pattern.id,
            patch_result.success,
            tier.value,
            confidence,
        )
        result_meta = {
            "file_path": source_file.as_posix(),
            "finding_title": str(finding.get("title") or "")[:220],
            **patch_result.metadata,
            **v2_meta,
        }

        # For LLM patches: run the deterministic tier classifier to populate
        # full metadata (simulation_summary, downgrade_reasons, auto_merge_allowed,
        # requires_human_review, advisory_only).
        if str(result_meta.get("generated_by", "")) == "llm" and patch_result.success:
            result_meta = self._enrich_llm_patch_metadata(
                result_meta=result_meta,
                tier=tier,
                patch_result=patch_result,
                finding=finding,
                validation=validation,
                v2_meta=v2_meta,
            )

        result_meta = self._attach_tier2_approval_metadata(
            tier=tier,
            metadata=result_meta,
            finding_id=finding_id,
            has_patch=patch_result.success,
            source_file=source_file,
        )
        result_meta = self._merge_tier3_developer_assist(
            tier,
            result_meta,
            finding,
            source_file,
            original_code or "",
            exploit_ctx.to_dict(),
            fix_intent.to_dict(),
            strategy,
        )
        base_result = AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern.id,
            tier=tier,
            patch=patch_result.diff,
            confidence=confidence,
            validation_results=validation,
            strategy=strategy,
            metadata=result_meta,
            exploit_context=exploit_ctx.to_dict(),
            fix_intent=fix_intent.to_dict(),
            exploit_validation=ev.to_dict(),
            tier_reason=tier_reason,
        )
        if r:
            with traced_stage_sync("apply"):
                r.start_stage(STAGE_APPLY)
        if tier == Tier.TIER_2 and patch_result.success:
            if finding_id in self.approved_tier2_finding_ids:
                # Pre-approved: apply and open a merge-ready PR.
                out = self._auto_apply_tier2_if_approved(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id=pattern.id,
                    patch_result=patch_result,
                    confidence=confidence,
                    validation=validation,
                    source_file=source_file,
                    base_result=base_result,
                    exploit_ctx=exploit_ctx,
                )
            else:
                # Always open a review PR for every valid Tier-2 patch.
                _tier1_reason = ", ".join(str(r) for r in tier_reason)
                _sim_summary = str(
                    (result_meta or {}).get("pre_tier_simulation", {}).get("reasoning", "Not available.")
                )
                out = self._auto_open_tier2_pr(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id=pattern.id,
                    patch_result=patch_result,
                    confidence=confidence,
                    validation=validation,
                    source_file=source_file,
                    base_result=base_result,
                    exploit_ctx=exploit_ctx,
                    source_ctx=source_ctx,
                    tier1_skip_reason=_tier1_reason or "Patch requires human review.",
                    simulation_result_summary=_sim_summary,
                )
            if r:
                r.finish_stage(
                    STAGE_APPLY,
                    StageStatus.SUCCEEDED,
                    metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
                )
                self._sr_finish_watchdog(git_meta=out.metadata)
            return out
        out = self._auto_apply_tier1_if_allowed(
            finding_id=finding_id,
            finding=finding,
            pattern_id=pattern.id,
            tier=tier,
            patch_result=patch_result,
            confidence=confidence,
            validation=validation,
            strategy=strategy,
            source_file=source_file,
            base_result=base_result,
            exploit_ctx=exploit_ctx,
            source_ctx=source_ctx,
        )
        if r:
            r.finish_stage(
                STAGE_APPLY,
                StageStatus.SUCCEEDED,
                metadata={"apply_status": str((out.metadata or {}).get("apply_status", ""))},
            )
            self._sr_finish_watchdog(git_meta=out.metadata)
        return out

    @staticmethod
    def _safe_read_source(source_file: Path | None) -> str | None:
        if source_file is None or not source_file.is_file():
            return None
        try:
            return source_file.read_text(encoding="utf-8")
        except OSError:
            return None

    # ------------------------------------------------------------------
    # VFS source reader integration
    # ------------------------------------------------------------------

    def _get_source_reader(self) -> Any:
        """Return the per-run AutoFixSourceReader, lazy-initializing on first call."""
        if self._source_reader is None:
            from project_analysis.Auto.source_reader import AutoFixSourceReader

            self._source_reader = AutoFixSourceReader(
                project_id=self.project_id,
                org_id=self._org_id,
            )
        return self._source_reader

    def _read_source(self, finding: dict[str, Any]) -> Any | None:
        """Read source for *finding* via VFS-primary reader.

        Returns an ``AutoFixSourceContext`` on success, or ``None`` when the
        source cannot be obtained through VFS or local fallback.
        """
        try:
            return self._get_source_reader().read_source_for_finding(finding)
        except Exception as exc:
            logger.warning(
                "AutoFix source reader error for finding id=%s project_id=%s: %s",
                finding.get("id", "?"),
                self.project_id,
                exc,
            )
            return None

    def _source_ctx_to_path(self, ctx: Any) -> Path:
        """Return a ``Path`` representing the source file for *ctx*.

        When the source was read from the local filesystem (materialized or
        local-fallback), the original disk path is returned unchanged so that
        downstream code (codemods, git-stage, apply_patch) can access it
        without any temp-file indirection.

        When the source came purely from VFS, the returned path encodes the
        full finding path (``owner/repo/codebase/src/file.ts``) for correct
        diff headers and PR path generation.  This path is **not** on disk;
        use ``_ensure_source_on_disk()`` before passing to codemods.
        """
        if ctx.disk_path is not None:
            return ctx.disk_path
        return Path(ctx.finding_path_posix())

    def _ensure_source_on_disk(self, source_file: Path, content: str | None) -> Path:
        """Return a real on-disk path for *source_file*.

        If the file already exists (local-clone or pre-materialized mode) it is
        returned unchanged.  If it does not exist but *content* is available (VFS
        mode), the content is written to a temporary file whose basename matches
        *source_file* so language detection and simulation workspaces stay correct.
        """
        if source_file.is_file():
            return source_file
        if content is None:
            return source_file  # codemod will fail naturally with a clear error
        import tempfile

        tmp_dir = Path(tempfile.mkdtemp(prefix="autofix_vfs_"))
        tmp_file = tmp_dir / source_file.name
        try:
            tmp_file.write_text(content, encoding="utf-8")
        except OSError as exc:
            logger.warning("AutoFix _ensure_source_on_disk: temp write failed: %s", exc)
            return source_file
        logger.debug(
            "AutoFix _ensure_source_on_disk: wrote temp file %s for %s",
            tmp_file,
            source_file,
        )
        return tmp_file

    def _resolve_source_text(
        self,
        source_file: Path | None,
        *,
        original_code: str | None = None,
        source_ctx: Any | None = None,
    ) -> str | None:
        """Return source text from memory (VFS ctx) or disk without assuming *source_file* exists."""
        if original_code is not None:
            return original_code
        if source_ctx is not None and getattr(source_ctx, "source_text", None) is not None:
            return source_ctx.source_text
        return self._safe_read_source(source_file)

    def _resolve_apply_path(
        self,
        source_file: Path,
        content: str | None,
        source_ctx: Any | None = None,
    ) -> Path:
        """Return an on-disk path for apply/git operations (materialize VFS content when needed)."""
        if source_file.is_file():
            return source_file
        if source_ctx is not None and getattr(source_ctx, "disk_path", None) is not None:
            disk_path = source_ctx.disk_path
            if disk_path.is_file():
                return disk_path
        return self._ensure_source_on_disk(source_file, content)

    @staticmethod
    def _repo_relative_path_for(source_file: Path, source_ctx: Any | None = None) -> str | None:
        """Return inner repo path for GitHub API commits and diff header matching."""
        if source_ctx is not None and getattr(source_ctx, "path_inside_repo", None):
            return str(source_ctx.path_inside_repo).replace("\\", "/")
        try:
            from project_analysis.Auto.vfs_source_materializer import parse_repo_qualified_path

            parsed = parse_repo_qualified_path(source_file.as_posix())
            if parsed is not None:
                return parsed[1]
        except Exception:
            pass
        return None

    def _batch_prefetch_sources(self, findings: list[dict[str, Any]]) -> None:
        """Batch-read finding sources from VFS before per-finding processing.

        Warms the source reader cache so individual ``_read_source()`` calls hit
        in-memory results.  Failures are non-fatal and logged at INFO level.
        """
        if not findings:
            return
        try:
            reader = self._get_source_reader()
            reader.batch_prefetch(findings)
        except Exception as exc:
            logger.info(
                "AutoFix batch_prefetch_sources non-fatal error project_id=%s: %s",
                self.project_id,
                exc,
            )

    @staticmethod
    def _pattern_fixability_dict(pattern: FixPattern) -> dict[str, Any]:
        fb = pattern.fixability
        return {
            "deterministic_possible": fb.deterministic_possible,
            "requires_ai_refinement": fb.requires_ai_refinement,
            "safe_auto_apply": fb.safe_auto_apply,
        }

    @staticmethod
    def _merge_tier3_developer_assist(
        tier: Tier,
        metadata: dict[str, Any],
        finding: dict[str, Any],
        source_file: Path,
        original_code: str,
        exploit_ctx: dict[str, Any],
        fix_intent: dict[str, Any],
        strategy: str,
    ) -> dict[str, Any]:
        if tier != Tier.TIER_3 or metadata.get("developer_prompt"):
            return metadata

        # Extract structured fields from repair_loop_v2 metadata when present.
        sim_reasoning = str(metadata.get("simulation_reasoning") or "")
        sim_risks = list(metadata.get("simulation_risks") or [])
        tier_reason_list = list(metadata.get("tier_decision", {}).get("reasons", []))
        autofix_stop_reason = ""
        for r in tier_reason_list:
            if r and r not in ("tier3_advisory_only", "tier2_review_required"):
                autofix_stop_reason = str(r).replace("_", " ")
                break

        return {
            **metadata,
            "developer_prompt": build_developer_prompt(
                finding,
                source_file,
                original_code or None,
                exploit_ctx,
                fix_intent,
                reason=strategy,
                autofix_stop_reason=autofix_stop_reason,
                security_reasoning=sim_reasoning,
                simulation_risks=sim_risks if sim_risks else None,
            ),
        }

    def _apply_codemod(
        self,
        pattern: FixPattern,
        finding: dict[str, Any],
        source_file: Path,
        original_code: str | None = None,
    ) -> PatchResult:
        if pattern.codemod_function is None:
            return PatchResult(
                original_code="",
                modified_code="",
                diff="",
                success=False,
                metadata={"reason": "no_codemod_function"},
            )
        # In VFS mode the source_file path may not exist on disk; ensure the
        # codemod can read the file by writing a temp copy when needed.
        actual_path = self._ensure_source_on_disk(source_file, original_code)
        return pattern.codemod_function(str(actual_path), finding, {"project_id": self.project_id})

    def _resolve_llm_gateway(self) -> Any | None:
        """Return injected gateway or build one from ``AUTOFIX_LLM_*`` env when enabled."""
        if self._llm_gateway is not None:
            return self._llm_gateway
        try:
            from project_analysis.Auto.llm.config import LLMConfig
            from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway
            from project_analysis.Auto.llm.gateway import LiteLLMGateway

            config = LLMConfig.from_env()
            if not config.enabled:
                return None
            if config.provider == "fake":
                return FakeLLMGateway()
            return LiteLLMGateway(
                model=config.model,
                timeout=config.timeout_seconds,
                max_tokens=config.max_tokens_per_run,
            )
        except ImportError:
            return None

    def _build_llm_validate_fn(self, language: str, finding: dict[str, Any]) -> Any:
        def _validate(
            _language: str,
            original_code: str,
            modified_code: str,
            diff: str,
            _finding: dict[str, Any],
        ) -> tuple[Any, Any]:
            return run_strict_validation(
                language=_language,
                original_code=original_code,
                modified_code=modified_code,
                diff=diff,
                finding=_finding,
            )

        return _validate

    @staticmethod
    def _llm_decision_to_patch_result(
        decision: Any,
        file_content: str,
    ) -> PatchResult:
        """Convert ``LLMDecision`` into engine ``PatchResult`` with LLM metadata.

        Normalized metadata fields (consistent with AST codemod metadata):
          patch_source       : "llm"
          llm_candidate_count: total candidates (selected + rejected)
          llm_repair_rounds  : repair round of the selected candidate
          llm_safety_passed  : whether the selected candidate passed safety
        """
        candidate_count = 0
        if decision is not None:
            candidate_count = len(decision.rejected_candidates) + (1 if decision.selected_candidate else 0)

        legacy = decision.to_legacy_patch() if decision is not None else None
        if legacy is None:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={
                    "reason": "llm_no_candidate",
                    "llm_decision": decision.to_dict() if decision is not None else {},
                    "patch_source": "llm",
                    "llm_candidate_count": candidate_count,
                    "llm_repair_rounds": 0,
                    "llm_safety_passed": False,
                },
            )
        diff = str(legacy.get("diff", ""))
        modified = apply_unified_diff(file_content, diff)
        if modified is None:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff=diff,
                success=False,
                metadata={
                    "reason": "llm_diff_not_applicable",
                    "llm_decision": decision.to_dict(),
                    "patch_source": "llm",
                    "llm_candidate_count": candidate_count,
                    "llm_repair_rounds": legacy.get("repair_round", 0),
                    "llm_safety_passed": False,
                },
            )

        selected = decision.selected_candidate
        safety_passed = selected.metadata.get("safety_status") == "pass" if selected is not None else False

        metadata: dict[str, Any] = {
            "patch_source": "llm",
            "llm_candidate_count": candidate_count,
            "llm_repair_rounds": legacy.get("repair_round", 0),
            "llm_safety_passed": safety_passed,
            "ai_explanation": str(legacy.get("explanation", "")),
            "ai_confidence": float(legacy.get("confidence", 0.0)),
            "changed_lines": int(legacy.get("changed_lines", 0)),
            "generated_by": "llm",
            # allowed_tier comes from LLMDecision (default "TIER_2").
            # The policy evaluator in _process_finding assigns the final tier
            # after simulation — this field is pre-classification advisory only.
            "allowed_tier": str(legacy.get("allowed_tier", "TIER_2")),
            "llm_model": legacy.get("llm_model", ""),
            "prompt_version": legacy.get("prompt_version", ""),
            "repair_round": legacy.get("repair_round", 0),
            "llm_decision": decision.to_dict(),
            # Full metadata fields for audit trail (populated by engine after simulation).
            "simulation_summary": {},
            "validation_summary": {},
            "downgrade_reasons": [],
            "auto_merge_allowed": False,
            "requires_human_review": True,
            "advisory_only": False,
        }
        if selected is not None:
            safety = selected.metadata.get("safety_result")
            if safety is not None:
                metadata["llm_safety_result"] = safety
        return PatchResult(
            original_code=file_content,
            modified_code=modified,
            diff=diff,
            success=True,
            metadata=metadata,
        )

    def _attempt_llm_pipeline_patch(
        self,
        finding: dict[str, Any],
        source_file: Path,
        language: str,
        file_content: str,
        fix_intent: Any | None = None,
    ) -> PatchResult:
        """Run D2 ``run_llm_fix_pipeline`` and return a ``PatchResult``."""
        from project_analysis.Auto.llm.budget import BudgetTracker
        from project_analysis.Auto.llm.config import LLMConfig
        from project_analysis.Auto.llm.contracts import LLMFixRequest
        from project_analysis.Auto.llm.evidence import from_finding
        from project_analysis.Auto.llm.repair_loop import run_llm_fix_pipeline
        from project_analysis.Auto.policy.contracts import EvidenceSummary as PolicyEvidenceSummary

        gateway = self._resolve_llm_gateway()
        if gateway is None:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={
                    "reason": "llm_gateway_unavailable",
                    "patch_source": "llm",
                    "llm_candidate_count": 0,
                    "llm_repair_rounds": 0,
                    "llm_safety_passed": False,
                    "llm_budget_decision": "gateway_unavailable",
                },
            )

        config = LLMConfig.from_env()
        if self._llm_gateway is None and not config.enabled:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={
                    "reason": "llm_disabled",
                    "patch_source": "llm",
                    "llm_candidate_count": 0,
                    "llm_repair_rounds": 0,
                    "llm_safety_passed": False,
                    "llm_budget_decision": "disabled",
                },
            )

        fix_intent_raw = fix_intent.to_dict() if fix_intent is not None and hasattr(fix_intent, "to_dict") else None
        evidence = self._current_policy_evidence or self._default_policy_evidence
        if evidence is None or not isinstance(evidence, PolicyEvidenceSummary):
            evidence = from_finding(finding)

        llm_request = LLMFixRequest(
            finding=finding,
            source_path=source_file,
            source_code=file_content,
            fix_intent=fix_intent_raw,
            evidence=evidence,
            language=language,
            max_candidates=config.max_candidates,
        )
        budget = BudgetTracker(
            max_tokens=config.max_tokens_per_run,
            max_cost_usd=config.max_cost_usd,
            max_candidates=config.max_candidates,
            max_repair_rounds=config.max_repair_rounds,
        )
        validate_fn = self._build_llm_validate_fn(language=language, finding=finding)

        try:
            decision = run_llm_fix_pipeline(
                request=llm_request,
                gateway=gateway,
                config=config,
                budget=budget,
                validate_fn=validate_fn,
            )
        except Exception as exc:
            logger.warning("LLM fix pipeline failed: %s", exc)
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={
                    "reason": "llm_pipeline_error",
                    "error": str(exc)[:200],
                    "patch_source": "llm",
                    "llm_candidate_count": 0,
                    "llm_repair_rounds": 0,
                    "llm_safety_passed": False,
                    "llm_budget_decision": "error",
                },
            )

        patch = self._llm_decision_to_patch_result(decision, file_content)
        patch.metadata["llm_budget"] = budget.to_dict()
        patch.metadata["llm_budget_decision"] = "exceeded" if budget.exceeded else "ok"
        return patch

    def _try_learned_codemode(
        self,
        finding_id: str,
        finding: dict[str, Any],
        source_file: Path,
        language: str,
        file_content: str,
        exploit_ctx: Any | None = None,
    ) -> AutoFixResult | None:
        """Search the codemode registry and try applying a deterministic learned fix.

        Returns an ``AutoFixResult`` when a learned codemode matches and its
        deterministic application validates successfully.  Returns ``None`` to
        fall through to the LLM repair loop.
        """
        try:
            from project_analysis.Auto.codemods.learned_registry import get_global_registry

            registry = get_global_registry()
            matches = registry.search(
                threat_type=str(finding.get("threat_type") or finding.get("archetype") or ""),
                language=language,
                cwe=str(finding.get("cwe") or ""),
                exploit_type=str(finding.get("exploit_type") or ""),
                vulnerable_api=str(finding.get("control_point") or ""),
                top_k=3,
            )
        except Exception as exc:
            logger.debug("_try_learned_codemode: registry search failed: %s", exc)
            return None

        if not matches:
            return None

        for ranked in matches:
            cm = ranked.codemode
            if not cm.patch_template.strip():
                continue
            logger.info(
                "_try_learned_codemode: trying codemode %s (score=%.2f) for finding %s",
                cm.id,
                ranked.score,
                finding_id,
            )
            try:
                from project_analysis.Auto.validators import run_strict_validation

                patched = apply_unified_diff(file_content, cm.patch_template)
                if patched is None or patched == file_content:
                    continue

                diff = cm.patch_template
                validation, ev = run_strict_validation(
                    language=language,
                    original_code=file_content,
                    modified_code=patched,
                    diff=diff,
                    finding=finding,
                )
                if not validation.passed:
                    logger.debug("_try_learned_codemode: validation failed for %s", cm.id)
                    continue

                from project_analysis.Auto.codemods.base import PatchResult as _PR

                patch_result = _PR(
                    original_code=file_content,
                    modified_code=patched,
                    diff=diff,
                    success=True,
                    metadata={
                        "patch_source": "learned_codemode",
                        "codemode_id": cm.id,
                        "codemode_confidence": cm.confidence,
                        "codemode_origin": cm.origin,
                        "generated_by": "deterministic_codemode",
                    },
                )
                from project_analysis.Auto.registry import PATTERN_REGISTRY

                _learned_pattern = PATTERN_REGISTRY.get(f"learned:{cm.id}") or self._unknown_pattern()
                tier_out = assign_tier(
                    pattern=_learned_pattern,
                    validation=validation,
                    confidence=cm.confidence,
                    has_patch=True,
                    ai_assisted=False,
                    exploit_status=ev.status,
                    diff=diff,
                )
                tier = tier_out.tier
                result = self._auto_apply_tier1_if_allowed(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id=f"learned:{cm.id}",
                    tier=tier,
                    patch_result=patch_result,
                    confidence=cm.confidence,
                    validation=validation,
                    strategy="learned_codemode",
                    source_file=source_file,
                    base_result=None,
                    exploit_ctx=exploit_ctx,
                )

                # Update confidence on success.
                strategy = (result.metadata or {}).get("apply_status", "")
                if "applied" in strategy or "merged" in strategy:
                    try:
                        get_global_registry().promote(cm.id, reason="successful_deterministic_apply")
                    except Exception:
                        pass

                return result
            except Exception as exc:
                logger.debug("_try_learned_codemode: apply failed for %s: %s", cm.id, exc)
                continue

        return None

    def _run_repair_loop_for_finding(
        self,
        finding_id: str,
        finding: dict[str, Any],
        pattern_id: str,
        source_file: Path,
        language: str,
        file_content: str,
        fix_intent: str,
        base_result: Any | None = None,
        exploit_ctx: Any | None = None,
        codemod_hint: dict[str, Any] | None = None,
        source_ctx: Any | None = None,
        brain_context: dict[str, Any] | None = None,
        brain_context_audit_metadata: dict[str, Any] | None = None,
        llm_repair_loop_deadline: float | None = None,
    ) -> AutoFixResult:
        """Run the patch-generation → simulation → repair loop for one finding.

        This replaces the old ``_attempt_ai_patch`` shortcut that bypassed the
        simulation loop.  When no deterministic codemod matches, this method is
        called from ``_process_finding``.

        The repair loop:
          1. Calls PatchAgent to generate a patch (attempts 1..N).
          2. Applies each patch to an isolated temp workspace.
          3. Calls SimulationAgent to verify behavior/security safety.
          4. On pass → returns Tier-1 eligible result.
          5. On failure → retries with feedback up to max_attempts.
          6. After all attempts: classifies as Tier-2 (safe-but-needs-review) or
             Tier-3 (behavior-breaking / developer prompt).
        """
        brain_context = brain_context if isinstance(brain_context, dict) else None
        brain_context_audit_metadata = brain_context_audit_metadata or {}
        gateway = self._resolve_llm_gateway()
        if gateway is None:
            # Gateway unavailable — return a Tier-3 advisory.
            v2 = self._v2_from_base(base_result)
            tr = () if base_result is None else base_result.tier_reason
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_3,
                patch="",
                confidence=0.0,
                validation_results=skipped_validation_results(),
                strategy="repair_loop_gateway_unavailable",
                metadata={
                    "file_path": source_file.as_posix(),
                    "reason": "llm_gateway_unavailable",
                    "patch_source": "llm",
                    "developer_prompt": self._build_tier3_developer_prompt(
                        finding=finding,
                        source_file=source_file,
                        reason="llm_gateway_unavailable",
                    ),
                    **brain_context_audit_metadata,
                },
                tier_reason=(*tr, "repair_loop_gateway_unavailable"),
                **v2,
            )

        from project_analysis.Auto.policy.defaults import repair_loop_v2_enabled as _repair_loop_v2_enabled

        loop_result: Any
        parse_recovery: dict[str, Any] = {}
        if _repair_loop_v2_enabled():
            from project_analysis.Auto.llm.repair_loop_v2 import run_repair_loop_v2

            v2_result = run_repair_loop_v2(
                finding=finding,
                source_code=file_content,
                source_file=source_file,
                language=language,
                gateway=gateway,
                fix_intent=fix_intent,
                validate_fn=self._build_llm_validate_fn(language, finding),
                codemod_hint=codemod_hint,
                brain_context=brain_context,
                llm_deadline=llm_repair_loop_deadline,
            )
            parse_recovery = dict(v2_result.parse_recovery_metadata)
            repair_attempt_count = int(
                getattr(v2_result, "patch_attempt_count", 0) or getattr(v2_result, "llm_repair_attempts", 0) or 0
            )
            from project_analysis.Auto.simulation.models import PatchSimulationResult, RepairLoopResult

            loop_result = RepairLoopResult(
                success=v2_result.success and v2_result.tier1_eligible,
                best_patch_diff=v2_result.diff,
                best_simulation=PatchSimulationResult(
                    passed=v2_result.tier1_eligible,
                    confidence=v2_result.simulation_confidence,
                    behavior_preserved=True,
                    output_changed=False,
                    business_logic_integrity=True,
                    security_fixed=v2_result.success,
                    recommended_tier="TIER_1" if v2_result.tier1_eligible else "TIER_2",
                    failure_reasons=[v2_result.failure_reason] if v2_result.failure_reason else [],
                    raw_agent_summary=v2_result.simulation_reasoning,
                ),
                all_attempts=[],
                recommended_tier="TIER_1"
                if v2_result.tier1_eligible
                else ("TIER_2" if v2_result.success else "TIER_3"),
                termination_reason=v2_result.failure_reason or v2_result.simulation_status,
            )
            if v2_result.success and not v2_result.tier1_eligible:
                loop_result = RepairLoopResult(
                    success=False,
                    best_patch_diff=v2_result.diff,
                    best_simulation=loop_result.best_simulation,
                    all_attempts=[],
                    recommended_tier="TIER_2",
                    termination_reason=v2_result.failure_reason or "simulation_uncertain",
                )
        else:
            repair_attempt_count = 0
            from project_analysis.Auto.policy.defaults import repair_loop_max_attempts
            from project_analysis.Auto.simulation.repair_loop import run_repair_loop

            max_attempts = repair_loop_max_attempts()
            loop_result = run_repair_loop(
                finding=finding,
                source_file=source_file,
                language=language,
                file_content=file_content,
                fix_intent=fix_intent,
                gateway=gateway,
                max_attempts=max_attempts,
            )
            repair_attempt_count = len(loop_result.all_attempts)

        v2 = self._v2_from_base(base_result)
        tr = () if base_result is None else base_result.tier_reason

        if loop_result.success:
            patch_result = self._patch_result_from_repair_diff(
                file_content=file_content,
                diff=loop_result.best_patch_diff,
                source_file=source_file,
                source_ctx=source_ctx,
                metadata={
                    "patch_source": "repair_loop_llm",
                    "repair_loop_attempts": repair_attempt_count,
                    "simulation_passed": True,
                    "simulation_confidence": loop_result.best_simulation.confidence,
                    "generated_by": "llm",
                    "parse_recovery": parse_recovery,
                    **brain_context_audit_metadata,
                },
            )
            if patch_result is None:
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_3,
                    patch=loop_result.best_patch_diff,
                    confidence=0.0,
                    validation_results=skipped_validation_results(),
                    strategy="repair_loop_diff_does_not_apply",
                    metadata={
                        "file_path": source_file.as_posix(),
                        "patch_source": "repair_loop_llm",
                        "apply_error": "diff_does_not_apply",
                        "repair_loop_attempts": repair_attempt_count,
                        **brain_context_audit_metadata,
                    },
                    tier_reason=(*tr, "repair_loop_diff_does_not_apply"),
                    **v2,
                )
            from project_analysis.Auto.validators import run_strict_validation

            validation, ev = run_strict_validation(
                language=language,
                original_code=file_content,
                modified_code=patch_result.modified_code,
                diff=patch_result.diff,
                finding=finding,
            )
            confidence = min(0.95, loop_result.best_simulation.confidence)
            from project_analysis.Auto.registry import PATTERN_REGISTRY

            _tier_pattern = PATTERN_REGISTRY.get(pattern_id) or self._unknown_pattern()
            tier_out = assign_tier(
                pattern=_tier_pattern,
                validation=validation,
                confidence=confidence,
                has_patch=True,
                ai_assisted=True,
                exploit_status=ev.status,
                exploit_type=exploit_ctx.exploit_type if exploit_ctx is not None else None,
                severity=str(finding.get("severity") or ""),
                diff=loop_result.best_patch_diff,
                evidence=self._current_policy_evidence,
                simulation_passed=True,
                simulation_confidence=loop_result.best_simulation.confidence,
                exploit_validation=ev,
            )
            tier = tier_out.tier
            if tier == Tier.TIER_2:
                return self._auto_open_tier2_pr(
                    finding_id=finding_id,
                    finding=finding,
                    pattern_id=pattern_id,
                    patch_result=patch_result,
                    confidence=confidence,
                    validation=validation,
                    source_file=source_file,
                    base_result=base_result,
                    exploit_ctx=exploit_ctx,
                    source_ctx=source_ctx,
                    tier1_skip_reason="Repair loop: patch safe but requires review.",
                    simulation_result_summary=loop_result.best_simulation.raw_agent_summary[:500],
                )
            return self._auto_apply_tier1_if_allowed(
                finding_id=finding_id,
                finding=finding,
                pattern_id=pattern_id,
                tier=tier,
                patch_result=patch_result,
                confidence=confidence,
                validation=validation,
                strategy="repair_loop_llm",
                source_file=source_file,
                base_result=base_result,
                exploit_ctx=exploit_ctx,
                source_ctx=source_ctx,
            )

        # Loop failed.
        if loop_result.recommended_tier == "TIER_2":
            # Patch was safe but couldn't be verified — open a review PR with the best patch.
            if loop_result.best_patch_diff.strip():
                patch_result = self._patch_result_from_repair_diff(
                    file_content=file_content,
                    diff=loop_result.best_patch_diff,
                    source_file=source_file,
                    source_ctx=source_ctx,
                    metadata={
                        "patch_source": "repair_loop_llm_unverified",
                        "repair_loop_attempts": repair_attempt_count,
                        "simulation_passed": False,
                        "generated_by": "llm",
                        **brain_context_audit_metadata,
                    },
                )
                if patch_result is not None:
                    from project_analysis.Auto.validators import run_strict_validation

                    validation, ev = run_strict_validation(
                        language=language,
                        original_code=file_content,
                        modified_code=patch_result.modified_code,
                        diff=patch_result.diff,
                        finding=finding,
                    )
                    patch_result = PatchResult(
                        original_code=patch_result.original_code,
                        modified_code=patch_result.modified_code,
                        diff=patch_result.diff,
                        success=validation.syntax and validation.passed,
                        metadata=patch_result.metadata,
                    )
                if patch_result is not None and patch_result.success:
                    return self._auto_open_tier2_pr(
                        finding_id=finding_id,
                        finding=finding,
                        pattern_id=pattern_id,
                        patch_result=patch_result,
                        confidence=0.4,
                        validation=validation,
                        source_file=source_file,
                        base_result=base_result,
                        exploit_ctx=exploit_ctx,
                        source_ctx=source_ctx,
                        tier1_skip_reason=(
                            f"Repair loop failed ({loop_result.termination_reason}): "
                            "simulation could not verify safety."
                        ),
                        simulation_result_summary=loop_result.best_simulation.raw_agent_summary[:500],
                    )

        # Tier-3: return developer prompt; optionally create a draft advisory PR when a
        # partial patch exists that may help the developer.
        developer_prompt = loop_result.developer_guidance or self._build_tier3_developer_prompt(
            finding=finding,
            source_file=source_file,
            reason=loop_result.termination_reason,
        )
        tier3_partial_patch = loop_result.best_patch_diff or ""
        tier3_meta: dict[str, Any] = {
            "file_path": source_file.as_posix(),
            "patch_source": "repair_loop_llm",
            "repair_loop_termination": loop_result.termination_reason,
            "repair_loop_attempts": repair_attempt_count,
            "developer_prompt": developer_prompt,
            "repair_loop_audit": loop_result.to_dict(),
            **brain_context_audit_metadata,
        }

        # Attempt a draft advisory PR when a partial patch exists.
        if tier3_partial_patch.strip() and self._github_client is not None and not self.dry_run:
            try:
                from project_analysis.Auto.applier.pr_creator import PRCreator

                apply_path = self._resolve_apply_path(source_file, None, source_ctx=source_ctx)
                repo_root = self._detect_repo_root(apply_path)
                branch_name = (
                    f"autofix/tier3/{self.run_id}/{finding_id}" if self.run_id else f"autofix/tier3/{finding_id}"
                )
                creator = PRCreator(
                    repo_root=repo_root or apply_path.parent,
                    github_client=self._github_client,
                )
                existing_pr = creator.get_existing_pr_url(branch_name)
                if not existing_pr:
                    pr_result = creator.create_draft_pr(
                        branch_name=branch_name,
                        diff=tier3_partial_patch,
                        title=f"[AutoFix Advisory] {finding.get('title', finding_id)}",
                        body=(
                            "⚠️ **Advisory Draft PR** — This patch was generated by AutoFix Tier-3 "
                            "and requires manual review before merging.\n\n"
                            f"**Developer guidance:**\n\n{developer_prompt}\n\n"
                            "This PR was **not** automatically merged. Please review carefully."
                        ),
                    )
                    if pr_result:
                        tier3_meta["draft_pr_url"] = str(pr_result.get("url") or pr_result.get("html_url") or "")
                        tier3_meta["draft_pr_number"] = pr_result.get("number")
                        logger.info("Tier-3 advisory draft PR created for finding %s", finding_id)
                else:
                    tier3_meta["draft_pr_url"] = existing_pr
            except Exception as exc:
                logger.debug("Tier-3 draft PR creation failed: %s", exc)

        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_3,
            patch=tier3_partial_patch,
            confidence=0.0,
            validation_results=skipped_validation_results(),
            strategy="repair_loop_escalated_tier3",
            metadata=tier3_meta,
            tier_reason=(*tr, "repair_loop_tier3_escalation"),
            **v2,
        )

    def _apply_diff_to_content(self, original: str, diff: str) -> str | None:
        """Apply a unified diff to file content.  Returns None on failure."""
        if not diff.strip():
            return original
        try:
            return apply_unified_diff(original, diff)
        except Exception:
            return None

    def _canonicalize_patch_for_apply(
        self,
        original: str,
        modified: str,
        diff: str,
        source_file: Path,
        source_ctx: Any | None = None,
    ) -> str:
        """Regenerate a canonical unified diff from original + modified content."""
        from project_analysis.Auto.codemods.base import to_unified_diff

        repo_rel = self._repo_relative_path_for(source_file, source_ctx)
        candidates: list[str] = []
        if repo_rel:
            candidates.append(to_unified_diff(original, modified, repo_rel))
        candidates.append(to_unified_diff(original, modified, source_file.as_posix()))
        candidates.append(to_unified_diff(original, modified, source_file.name))
        for candidate in candidates:
            if candidate.strip() and apply_unified_diff(original, candidate) is not None:
                return candidate
        return diff

    def _patch_result_from_repair_diff(
        self,
        *,
        file_content: str,
        diff: str,
        source_file: Path,
        source_ctx: Any | None,
        metadata: dict[str, Any],
    ) -> PatchResult | None:
        """Build a PatchResult from repair-loop diff; None when diff does not apply."""
        patched = self._apply_diff_to_content(file_content, diff)
        if patched is None:
            return None
        canonical_diff = self._canonicalize_patch_for_apply(
            file_content,
            patched,
            diff,
            source_file,
            source_ctx,
        )
        return PatchResult(
            original_code=file_content,
            modified_code=patched,
            diff=canonical_diff,
            success=True,
            metadata=dict(metadata),
        )

    def _apply_patch_with_fallbacks(
        self,
        apply_path: Path,
        patch_result: PatchResult,
        repo_rel: str | None,
        *,
        source_file: Path | None = None,
        source_ctx: Any | None = None,
        write_to_disk: bool = True,
    ) -> Any:
        """Apply patch via LLM diff, canonical diff, then direct content write."""
        from project_analysis.Auto.applier.apply_patch import PatchApplyResult, apply_patch

        original_sha = hashlib.sha256(patch_result.original_code.encode("utf-8")).hexdigest()
        attempts: list[dict[str, str]] = []
        canonical_source = source_file or apply_path

        for label, diff in (
            ("llm_diff", patch_result.diff),
            (
                "canonical_diff",
                self._canonicalize_patch_for_apply(
                    patch_result.original_code,
                    patch_result.modified_code,
                    patch_result.diff,
                    canonical_source,
                    source_ctx,
                ),
            ),
        ):
            if not diff.strip():
                continue
            apply_result = apply_patch(
                apply_path,
                diff,
                expected_original_sha256=original_sha,
                file_content=patch_result.original_code,
                write_to_disk=write_to_disk,
                repo_relative_path=repo_rel,
            )
            attempts.append({"strategy": label, "error": str(apply_result.error or "")})
            if apply_result.success:
                apply_result.metadata["apply_strategy"] = label
                apply_result.metadata["apply_attempts"] = attempts
                return apply_result

        if patch_result.modified_code != patch_result.original_code:
            if write_to_disk:
                apply_path.parent.mkdir(parents=True, exist_ok=True)
                apply_path.write_text(patch_result.modified_code, encoding="utf-8")
            attempts.append({"strategy": "direct_content_write", "error": ""})
            return PatchApplyResult(
                success=True,
                file_path=apply_path,
                original_content=patch_result.original_code,
                modified_content=patch_result.modified_code,
                metadata={"apply_strategy": "direct_content_write", "apply_attempts": attempts},
            )

        return PatchApplyResult(
            success=False,
            file_path=apply_path,
            original_content=patch_result.original_code,
            modified_content=patch_result.original_code,
            error=attempts[-1]["error"] if attempts else "patch_does_not_match_file",
            metadata={"apply_attempts": attempts},
        )

    def _build_tier3_developer_prompt(
        self,
        *,
        finding: dict[str, Any],
        source_file: Path,
        reason: str = "",
    ) -> str:
        """Build a Tier-3 developer prompt for the given finding."""
        try:
            return build_developer_prompt(
                title=str(finding.get("title", "Security finding")),
                finding=finding,
                source_file=str(source_file),
                archetype=str(finding.get("threat_type", "")),
                snippet="",
                reason=reason,
            )
        except Exception:
            return (
                f"Use MCP to inspect the repository context and fix the security finding "
                f"`{finding.get('title', 'unknown')}` in `{source_file}`.\n"
                f"Reason: {reason}"
            )

    def _attempt_ai_patch(
        self,
        finding: dict[str, Any],
        source_file: Path,
        language: str,
        file_content: str,
        fix_intent: Any | None = None,
    ) -> PatchResult:
        gateway = self._resolve_llm_gateway()
        if gateway is not None:
            llm_patch = self._attempt_llm_pipeline_patch(
                finding=finding,
                source_file=source_file,
                language=language,
                file_content=file_content,
                fix_intent=fix_intent,
            )
            if llm_patch.success or self._llm_gateway is not None:
                return llm_patch

        if self.ai_reasoner is None:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={"reason": "ai_reasoner_disabled"},
            )
        ai_input = dict(finding)
        ai_input["_autofix_language"] = language
        ai_input["_autofix_file_path"] = source_file.as_posix()
        if fix_intent is not None and hasattr(fix_intent, "to_dict"):
            ai_input["_fix_intent"] = fix_intent.to_dict()
        suggestion = self.ai_reasoner.generate_patch_with_ai_sync(finding=ai_input, file_content=file_content)
        if not suggestion:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff="",
                success=False,
                metadata={"reason": "ai_no_suggestion"},
            )
        diff = str(suggestion.get("diff", ""))
        modified = apply_unified_diff(file_content, diff)
        if modified is None:
            return PatchResult(
                original_code=file_content,
                modified_code=file_content,
                diff=diff,
                success=False,
                metadata={"reason": "ai_diff_not_applicable"},
            )
        metadata: dict[str, Any] = {
            "ai_explanation": str(suggestion.get("explanation", "")),
            "ai_confidence": float(suggestion.get("confidence", 0.0)),
            "changed_lines": int(suggestion.get("changed_lines", 0)),
        }
        for key in ("generated_by", "allowed_tier", "llm_model", "prompt_version", "repair_round"):
            if key in suggestion:
                metadata[key] = suggestion[key]
        return PatchResult(
            original_code=file_content,
            modified_code=modified,
            diff=diff,
            success=True,
            metadata=metadata,
        )

    @staticmethod
    def _validate_patch(
        language: str,
        patch_result: PatchResult,
        finding: dict[str, Any],
        exploit_context: Any | None = None,
        intent_bounds: str = "pass",
    ) -> tuple[ValidationResults, Any]:
        from project_analysis.Auto.v2_models import ExploitContext as EC

        candidate_code = patch_result.modified_code if patch_result.success else patch_result.original_code
        ctx = exploit_context if isinstance(exploit_context, EC) else None
        return run_strict_validation(
            language=language,
            original_code=patch_result.original_code,
            modified_code=candidate_code,
            diff=patch_result.diff,
            finding=finding,
            exploit_context=ctx,
            intent_bounds=intent_bounds,
        )

    @staticmethod
    def _score_ai_only_confidence(
        ai_confidence: float,
        validation: ValidationResults,
        exploit_validation: Any | None = None,
    ) -> float:
        from project_analysis.Auto.v2_models import ExploitValidation as EV

        score = max(0.0, min(1.0, ai_confidence))
        if validation.passed:
            score += 0.05
        else:
            if validation.syntax != "pass":
                score -= 0.2
            if validation.static != "pass":
                score -= 0.15
            if validation.semantic != "pass":
                score -= 0.1
        if isinstance(exploit_validation, EV):
            score += (exploit_validation.confidence - 0.5) * 0.14
        return round(max(0.0, min(1.0, score)), 4)

    @staticmethod
    def _language_from_path(path: Path | None) -> str:
        if path is None:
            return "unknown"
        name = path.name.lower()
        suffix = path.suffix.lower()
        # Dockerfile and variants (Dockerfile, Dockerfile.prod, etc.)
        if name == "dockerfile" or name.startswith("dockerfile."):
            return "dockerfile"
        # docker-compose and kubernetes/helm YAML
        if name in {"docker-compose.yml", "docker-compose.yaml"}:
            return "yaml"
        if suffix in {".py"}:
            return "python"
        if suffix in {".js", ".jsx"}:
            return "javascript"
        if suffix in {".ts", ".tsx"}:
            return "typescript"
        if suffix == ".java":
            return "java"
        if suffix == ".go":
            return "go"
        # Config / infrastructure files
        if suffix in {".yml", ".yaml"}:
            return "yaml"
        if suffix in {".json"}:
            return "json"
        if suffix in {".toml"}:
            return "toml"
        if suffix in {".env"} or name in {".env", ".env.example", ".env.local", ".env.test"}:
            return "env"
        if suffix in {".conf", ".cfg", ".ini"}:
            return "config"
        if suffix in {".tf"}:
            return "terraform"
        if suffix in {".sh", ".bash"}:
            return "shell"
        if suffix in {".rb"}:
            return "ruby"
        if suffix in {".rs"}:
            return "rust"
        if suffix in {".cs"}:
            return "csharp"
        if suffix in {".php"}:
            return "php"
        return "unknown"

    def _resolve_source_path(self, finding: dict[str, Any]) -> Path | None:
        locations = finding.get("locations") or []
        if not locations:
            return None
        first = locations[0]
        file_hint = str(first.get("file", "")).strip()
        repo_hint = str(first.get("repo", "")).strip()
        candidates: list[Path] = []
        repos_root = self._repos_root()

        if file_hint:
            path_hint = Path(file_hint)
            if path_hint.is_absolute():
                candidates.append(path_hint)
            else:
                normalized_hint = file_hint.replace("\\", "/")
                candidates.append(self._project_root() / file_hint)
                candidates.append(repos_root / file_hint)
                if repo_hint:
                    for repo_dir_name in self._repo_dir_name_candidates(repo_hint):
                        candidates.append(repos_root / repo_dir_name / file_hint)
                        candidates.append(repos_root / repo_dir_name / "codebase" / file_hint)
                if "/codebase/" in normalized_hint:
                    repo_prefix, suffix = normalized_hint.split("/codebase/", 1)
                    suffix = suffix.lstrip("/")
                    for repo_dir_name in self._repo_dir_name_candidates(repo_prefix):
                        candidates.append(repos_root / repo_dir_name / "codebase" / suffix)
                    candidates.append(self._project_root() / suffix)
                    candidates.append(repos_root / suffix)
                    for codebase_dir in repos_root.glob("*/codebase"):
                        candidates.append(codebase_dir / suffix)

        for candidate in candidates:
            if candidate.is_file():
                return candidate

        # Zero-clone mode: materialize from registered VFS when no local clone exists.
        if file_hint:
            from project_analysis.Auto.vfs_source_materializer import materialize_single_source_sync

            org_id_raw = os.getenv("PROJECT_ANALYSIS_ORG_ID", "").strip()
            org_id = int(org_id_raw) if org_id_raw.isdigit() else None
            materialized = materialize_single_source_sync(
                self.project_id,
                file_hint,
                org_id=org_id,
            )
            if materialized is not None and materialized.is_file():
                return materialized
        return None

    @staticmethod
    def _repo_dir_name_candidates(repo_name: str) -> list[str]:
        raw = (repo_name or "").strip().replace("\\", "/")
        if not raw:
            return []
        variants = [
            raw,
            raw.replace("/", "_"),
            raw.replace("/", "-"),
            raw.split("/")[-1],
        ]
        deduped: list[str] = []
        for item in variants:
            cleaned = item.strip().strip("/")
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)
        return deduped

    def _project_root(self) -> Path:
        return Path(os.getenv("PROJECT_ANALYSIS_PROJECT_ROOT", Path.cwd() / "project_workspace" / str(self.project_id)))

    def _repos_root(self) -> Path:
        return self._project_root() / "repos"

    def _analysis_root(self) -> Path:
        return self._project_root() / "analysis"

    @staticmethod
    def _v2_from_base(base: AutoFixResult | None) -> dict[str, Any]:
        if base is None:
            return {"exploit_context": None, "fix_intent": None, "exploit_validation": None}
        return {
            "exploit_context": base.exploit_context,
            "fix_intent": base.fix_intent,
            "exploit_validation": base.exploit_validation,
        }

    def _blocked_by_verify_before_apply(
        self,
        *,
        finding_id: str,
        finding: dict[str, Any],
        pattern_id: str,
        diff_unified: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Run an optional composition-root verification hook before Tier-1 apply.

        The callback is intentionally plain-data only so this package stays
        independent from Brain. Callback failures are fail-open: AutoFix keeps its
        existing behavior unless the callback returns an explicit block verdict.
        """
        if self._verify_before_apply is None:
            return None
        try:
            verdict = self._verify_before_apply(
                {
                    "finding_id": finding_id,
                    "finding": finding,
                    "pattern_id": pattern_id,
                    "diff_unified": diff_unified,
                    "metadata": dict(metadata),
                    "run_id": self.run_id,
                    "project_id": self.project_id,
                }
            )
        except Exception as exc:
            logger.info(
                "AutoFix verify-before-apply failed open for finding_id=%s: %s",
                finding_id,
                type(exc).__name__,
            )
            return None
        if not isinstance(verdict, dict):
            return None
        status = str(verdict.get("verdict") or verdict.get("decision") or verdict.get("status") or "").strip().lower()
        if status not in {"block", "blocked", "deny", "denied"}:
            return None
        return verdict

    def _auto_apply_tier1_if_allowed(
        self,
        finding_id: str,
        finding: dict[str, Any],
        pattern_id: str,
        tier: Tier,
        patch_result: PatchResult,
        confidence: float,
        validation: ValidationResults,
        strategy: str,
        source_file: Path,
        base_result: AutoFixResult | None = None,
        exploit_ctx: Any | None = None,
        source_ctx: Any | None = None,
    ) -> AutoFixResult:
        v2 = self._v2_from_base(base_result)
        metadata = {
            "file_path": source_file.as_posix(),
            **patch_result.metadata,
            **(base_result.metadata if base_result else {}),
        }
        tr = () if base_result is None else base_result.tier_reason
        if tier != Tier.TIER_1:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=tier,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy=strategy,
                metadata=metadata,
                tier_reason=tr,
                **v2,
            )
        if self.allowed_auto_fix_patterns is not None and pattern_id.lower() not in self.allowed_auto_fix_patterns:
            logger.warning("Auto-apply skipped for disallowed pattern: %s", pattern_id)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_apply_skipped_pattern_scope",
                metadata={**metadata, "apply_error": "pattern_not_in_allowed_scope"},
                tier_reason=(*tr, "apply_skipped_pattern_scope"),
                **v2,
            )
        if not validation.passed:
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_apply_guard_failed",
                metadata={**metadata, "apply_error": "validation_not_fully_passing"},
                tier_reason=(*tr, "apply_guard_validation_not_passing"),
                **v2,
            )
        if self._count_changed_lines(patch_result.diff) > max_tier1_changed_lines():
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_apply_guard_failed",
                metadata={**metadata, "apply_error": "diff_too_large"},
                tier_reason=(*tr, "apply_guard_diff_too_large"),
                **v2,
            )
        if self._modified_files_in_diff(patch_result.diff) > max_tier1_files():
            # Multi-file patches that exceed the Tier-1 file limit are downgraded
            # to Tier-2, NOT Tier-3.  They still have valid patches; a human review
            # is appropriate, not advisory-only.
            from project_analysis.Auto.policy.defaults import max_tier2_files

            if self._modified_files_in_diff(patch_result.diff) > max_tier2_files():
                return self._downgrade_with_reason(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation=validation,
                    strategy="tier1_apply_guard_failed",
                    metadata={**metadata, "apply_error": "too_many_files_tier3"},
                    tier_reason=(*tr, "apply_guard_too_many_files_tier3"),
                    **v2,
                )
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_apply_guard_failed",
                metadata={**metadata, "apply_error": "multiple_files_modified_tier2"},
                tier_reason=(*tr, "apply_guard_multiple_files_tier2"),
                **v2,
            )
        verify_block = self._blocked_by_verify_before_apply(
            finding_id=finding_id,
            finding=finding,
            pattern_id=pattern_id,
            diff_unified=patch_result.diff,
            metadata=metadata,
        )
        if verify_block is not None:
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_verify_blocked",
                metadata={
                    **metadata,
                    "apply_status": "verify_blocked",
                    "manual_approval_required": True,
                    "brain_verify": verify_block,
                },
                tier_reason=(*tr, "brain_verify_blocked"),
                **v2,
            )
        apply_path = self._resolve_apply_path(
            source_file,
            patch_result.original_code,
            source_ctx=source_ctx,
        )
        current_content = patch_result.original_code
        if current_content == patch_result.modified_code:
            logger.info("Skipping apply: fix already present for finding %s", finding_id)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_idempotent_skip",
                metadata={**metadata, "apply_status": "already_applied"},
                tier_reason=(*tr, "apply_idempotent_skip"),
                **v2,
            )
        if self.dry_run:
            logger.info("DRY_RUN enabled: simulating apply for finding %s", finding_id)
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_1,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier1_dry_run_simulated",
                metadata={**metadata, "dry_run": True, "apply_status": "simulated"},
                tier_reason=(*tr, "tier1_dry_run_simulated"),
                **v2,
            )
        repo_root = self._detect_repo_root(apply_path)
        if repo_root is not None:
            clean_state = GitManager(repo_root=repo_root).is_clean()
            if not clean_state.success:
                logger.warning("Auto-apply aborted; repo not clean for %s", apply_path)
                return self._downgrade_with_reason(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation=validation,
                    strategy="tier1_apply_skipped_repo_dirty",
                    metadata={**metadata, "apply_error": clean_state.error, "git_status": clean_state.output},
                    tier_reason=(*tr, "apply_skipped_repo_dirty"),
                    **v2,
                )

        repo_rel = self._repo_relative_path_for(source_file, source_ctx)
        apply_result = self._apply_patch_with_fallbacks(
            apply_path,
            patch_result,
            repo_rel,
            source_file=source_file,
            source_ctx=source_ctx,
        )
        if not apply_result.success:
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=validation,
                strategy="tier1_apply_failed",
                metadata={**metadata, "apply_error": apply_result.error, **apply_result.metadata},
                tier_reason=(*tr, "apply_patch_failed"),
                **v2,
            )

        language = self._language_from_path(apply_path)
        post_ib = "pass"
        if base_result is not None and base_result.fix_intent:
            post_ib = str(base_result.fix_intent.get("intent_bounds") or "pass")
        syntax_ok, _ = run_strict_validation(
            language=language,
            original_code=apply_result.original_content,
            modified_code=apply_result.modified_content,
            diff=patch_result.diff,
            finding=finding,
            exploit_context=exploit_ctx,
            intent_bounds=post_ib,
        )
        if syntax_ok.syntax != "pass" or syntax_ok.static != "pass":
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=syntax_ok,
                strategy="tier1_post_apply_validation_failed",
                metadata={**metadata, "apply_error": "post_apply_validation_failed"},
                tier_reason=(*tr, "post_apply_validation_failed"),
                **v2,
            )

        git_meta = self._commit_and_open_pr_if_enabled(
            finding_id=finding_id,
            finding=finding,
            file_path=apply_path,
            validation=syntax_ok,
            confidence=confidence,
            modified_content=apply_result.modified_content,
            repo_relative_path=repo_rel,
            diff=patch_result.diff,
        )
        apply_status = str(git_meta.get("apply_status", ""))
        if apply_status in {"applied_git_failed", "applied_committed_pr_failed"}:
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=syntax_ok,
                strategy="tier1_apply_git_or_pr_failed",
                metadata={**metadata, **git_meta},
                tier_reason=(*tr, "apply_git_or_pr_failed"),
                **v2,
            )
        if apply_status == "already_exists_mismatch":
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=syntax_ok,
                strategy="tier1_existing_pr_mismatch",
                metadata={
                    **metadata,
                    **git_meta,
                    "manual_approval_required": True,
                    "tier_reason_detail": "existing_pr_mismatch_manual_review",
                },
                tier_reason=(*tr, "existing_pr_mismatch_manual_review"),
                **v2,
            )
        if apply_status == "already_exists_reusable" or (
            apply_status == "already_exists" and git_meta.get("can_auto_merge_existing")
        ):
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            git_meta = self._finalize_reused_tier1_pr(
                git_meta,
                finding_id=finding_id,
                patch_result=patch_result,
                validation=syntax_ok,
            )
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_1,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=syntax_ok,
                strategy="tier1_existing_pr_reused",
                metadata={
                    **metadata,
                    **git_meta,
                    "tier_reason_detail": "existing_pr_reused_for_tier1",
                },
                tier_reason=(*tr, "existing_pr_reused_for_tier1"),
                **v2,
            )
        if apply_status == "already_exists":
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=syntax_ok,
                strategy="tier1_idempotent_skip",
                metadata={**metadata, **git_meta, "manual_approval_required": True},
                tier_reason=(*tr, "apply_branch_already_exists"),
                **v2,
            )
        if apply_status not in {"applied_committed_pr_opened", "api_applied_pr_opened"}:
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return self._downgrade_with_reason(
                finding_id=finding_id,
                pattern_id=pattern_id,
                patch=patch_result.diff,
                confidence=confidence,
                validation=syntax_ok,
                strategy="tier1_apply_pr_required",
                metadata={**metadata, **git_meta, "apply_error": "tier1_requires_open_pr"},
                tier_reason=(*tr, "apply_pr_required_not_opened"),
                **v2,
            )
        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_1,
            patch=patch_result.diff,
            confidence=confidence,
            validation_results=syntax_ok,
            strategy="tier1_applied",
            metadata={**metadata, **git_meta},
            tier_reason=tr,
            **v2,
        )

    def _auto_open_tier2_pr(
        self,
        finding_id: str,
        finding: dict[str, Any],
        pattern_id: str,
        patch_result: Any,
        confidence: float,
        validation: Any,
        source_file: Path,
        base_result: Any | None = None,
        exploit_ctx: Any | None = None,
        source_ctx: Any | None = None,
        *,
        tier1_skip_reason: str = "Patch requires human review before merging.",
        simulation_result_summary: str = "Not available.",
    ) -> AutoFixResult:
        """Unconditionally open a Tier-2 PR for every valid Tier-2 patch.

        Approval controls merge, not PR creation.  A valid Tier-2 patch is
        one where the patch exists and basic syntax/static checks pass.
        This PR is never auto-merged.
        """
        v2 = self._v2_from_base(base_result)
        metadata: dict[str, Any] = {
            "file_path": source_file.as_posix(),
            **patch_result.metadata,
            **(base_result.metadata if base_result else {}),
        }
        tr = () if base_result is None else base_result.tier_reason

        # Skip in dry-run mode.
        if self.dry_run:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_auto_pr_dry_run",
                metadata={
                    **metadata,
                    "dry_run": True,
                    "apply_status": "tier2_pr_simulated",
                    "manual_approval_required": True,
                    "approval_status": "pending",
                },
                tier_reason=(*tr, "tier2_auto_pr_dry_run"),
                **v2,
            )

        # Skip if no GitHub client.
        if self._github_client is None:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_auto_pr_skipped_no_github",
                metadata={
                    **metadata,
                    "manual_approval_required": True,
                    "approval_status": "pending",
                    "apply_error": "no_github_client",
                },
                tier_reason=(*tr, "tier2_auto_pr_skipped_no_github"),
                **v2,
            )

        # Basic safety check: must have compilable patch.
        if not patch_result.success or not patch_result.diff.strip():
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_auto_pr_skipped_no_patch",
                metadata={
                    **metadata,
                    "manual_approval_required": True,
                    "approval_status": "pending",
                    "apply_error": "no_valid_patch",
                },
                tier_reason=(*tr, "tier2_auto_pr_skipped_no_patch"),
                **v2,
            )

        apply_path = self._resolve_apply_path(
            source_file,
            patch_result.original_code,
            source_ctx=source_ctx,
        )
        repo_root = self._detect_repo_root(apply_path)
        branch_name = f"autofix/tier2/{self.run_id}/{finding_id}" if self.run_id else f"autofix/tier2/{finding_id}"
        creator = PRCreator(repo_root=repo_root or apply_path.parent, github_client=self._github_client)

        # Idempotency: reuse existing PR if branch already exists.
        existing_pr = creator.get_existing_pr_url(branch_name)
        if existing_pr:
            logger.info("Tier-2 PR already exists for finding %s: %s", finding_id, existing_pr)
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_auto_pr_already_exists",
                metadata={
                    **metadata,
                    "pr_url": existing_pr,
                    "apply_status": "tier2_pr_exists",
                    "manual_approval_required": True,
                    "approval_status": "pending",
                },
                tier_reason=(*tr, "tier2_auto_pr_exists"),
                **v2,
            )

        # Commit and push to the tier2 branch if repo is accessible.
        if repo_root is not None:
            git = GitManager(repo_root=repo_root)
            clean = git.is_clean()
            if not clean.success:
                logger.warning("Tier-2 PR skipped — repo dirty for finding %s", finding_id)
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_auto_pr_skipped_repo_dirty",
                    metadata={
                        **metadata,
                        "manual_approval_required": True,
                        "approval_status": "pending",
                        "apply_error": clean.error,
                    },
                    tier_reason=(*tr, "tier2_auto_pr_repo_dirty"),
                    **v2,
                )

            import hashlib

            repo_rel = self._repo_relative_path_for(source_file, source_ctx)
            original_sha = hashlib.sha256(patch_result.original_code.encode("utf-8")).hexdigest()
            apply_result = apply_patch(
                apply_path,
                patch_result.diff,
                expected_original_sha256=original_sha,
                file_content=patch_result.original_code,
                repo_relative_path=repo_rel,
            )
            if not apply_result.success:
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_auto_pr_apply_failed",
                    metadata={
                        **metadata,
                        "manual_approval_required": True,
                        "approval_status": "pending",
                        "apply_error": apply_result.error,
                    },
                    tier_reason=(*tr, "tier2_auto_pr_apply_failed"),
                    **v2,
                )

            branch_ok = git.create_branch(branch_name)
            stage_ok = git.stage_changes(apply_path) if branch_ok.success else branch_ok
            commit_msg = f"fix(security)[tier2-review]: {str(finding.get('title', 'autofix')).strip()}"
            commit_ok = git.commit(commit_msg) if stage_ok.success else stage_ok
            push_ok = git.push(branch_name) if commit_ok.success else commit_ok
            if not push_ok.success:
                self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_auto_pr_git_failed",
                    metadata={
                        **metadata,
                        "manual_approval_required": True,
                        "approval_status": "pending",
                        "apply_error": push_ok.error,
                    },
                    tier_reason=(*tr, "tier2_auto_pr_git_failed"),
                    **v2,
                )
            # Rollback local file after push — the PR is the canonical state.
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)

        elif self._github_client is not None:
            repo_rel = self._repo_relative_path_for(source_file, source_ctx) or apply_path.name
            import hashlib

            original_sha = hashlib.sha256(patch_result.original_code.encode("utf-8")).hexdigest()
            apply_result = apply_patch(
                apply_path,
                patch_result.diff,
                expected_original_sha256=original_sha,
                file_content=patch_result.original_code,
                write_to_disk=False,
                repo_relative_path=repo_rel,
            )
            if not apply_result.success:
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_auto_pr_apply_failed",
                    metadata={
                        **metadata,
                        "manual_approval_required": True,
                        "approval_status": "pending",
                        "apply_error": apply_result.error,
                        **apply_result.metadata,
                    },
                    tier_reason=(*tr, "tier2_auto_pr_apply_failed"),
                    **v2,
                )

            from project_analysis.Auto.applier.github_api_applier import GitHubAPIApplier

            applier = GitHubAPIApplier(github_client=self._github_client)
            commit_msg = f"fix(security)[tier2-review]: {str(finding.get('title', 'autofix')).strip()}"
            commit_meta = applier.commit_file_to_branch(
                branch_name=branch_name,
                repo_relative_path=repo_rel,
                file_content=apply_result.modified_content,
                message=commit_msg,
            )
            if commit_meta.get("apply_status") != "api_committed":
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_auto_pr_git_failed",
                    metadata={
                        **metadata,
                        "manual_approval_required": True,
                        "approval_status": "pending",
                        "apply_error": commit_meta.get("reason", "api_commit_failed"),
                    },
                    tier_reason=(*tr, "tier2_auto_pr_api_commit_failed"),
                    **v2,
                )

        pr_result = creator.create_tier2_pr(
            branch_name=branch_name,
            finding_title=str(finding.get("title", "Security fix")),
            finding_description=str(finding.get("threat_description", "")),
            fix_explanation=str(finding.get("fix", "")),
            validation_results={
                "syntax": validation.syntax,
                "static": validation.static,
                "semantic": validation.semantic,
                "safe": validation.safe,
            },
            confidence=confidence,
            affected_file=source_file.as_posix(),
            tier1_skip_reason=tier1_skip_reason,
            simulation_result=simulation_result_summary,
        )

        if not pr_result.success:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_auto_pr_create_failed",
                metadata={
                    **metadata,
                    "manual_approval_required": True,
                    "approval_status": "pending",
                    "apply_error": pr_result.error,
                },
                tier_reason=(*tr, "tier2_auto_pr_create_failed"),
                **v2,
            )

        logger.info("Tier-2 PR opened for finding %s: %s", finding_id, pr_result.url)
        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_2,
            patch=patch_result.diff,
            confidence=confidence,
            validation_results=validation,
            strategy="tier2_auto_pr_opened",
            metadata={
                **metadata,
                "pr_url": pr_result.url,
                "pr_number": pr_result.pr_number,
                "branch": branch_name,
                "apply_status": "tier2_pr_opened",
                "manual_approval_required": True,
                "approval_status": "pending",
                "approval_action": "review_and_merge_pr",
                "tier_reason_detail": "safe_patch_requires_manual_review",
                "approval_hint": (f"Review PR {pr_result.url} and merge manually to apply this Tier-2 fix."),
            },
            tier_reason=(*tr, "tier2_auto_pr_opened"),
            **v2,
        )

    def _auto_apply_tier2_if_approved(
        self,
        finding_id: str,
        finding: dict[str, Any],
        pattern_id: str,
        patch_result: PatchResult,
        confidence: float,
        validation: ValidationResults,
        source_file: Path,
        base_result: AutoFixResult,
        exploit_ctx: Any | None,
        source_ctx: Any | None = None,
    ) -> AutoFixResult:
        """
        Apply a Tier 2 patch only after explicit human approval.
        This keeps tier classification as TIER_2 while allowing one-go apply + PR.
        """
        v2 = self._v2_from_base(base_result)
        metadata = {
            "file_path": source_file.as_posix(),
            **patch_result.metadata,
            **(base_result.metadata if base_result else {}),
        }
        tr = () if base_result is None else base_result.tier_reason
        if self.allowed_auto_fix_patterns is not None and pattern_id.lower() not in self.allowed_auto_fix_patterns:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_apply_guard_failed",
                metadata={**metadata, "apply_error": "pattern_not_in_allowed_scope"},
                tier_reason=(*tr, "tier2_apply_guard_pattern_scope"),
                **v2,
            )
        if validation.syntax != "pass" or validation.static != "pass" or not validation.safe:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_apply_guard_failed",
                metadata={**metadata, "apply_error": "tier2_patch_not_safe_or_not_compilable"},
                tier_reason=(*tr, "tier2_apply_guard_validation"),
                **v2,
            )
        if (
            self._count_changed_lines(patch_result.diff) > max_tier1_changed_lines()
            or self._modified_files_in_diff(patch_result.diff) > max_tier1_files()
        ):
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_apply_guard_failed",
                metadata={**metadata, "apply_error": "tier2_diff_guard_failed"},
                tier_reason=(*tr, "tier2_apply_guard_diff"),
                **v2,
            )
        apply_path = self._resolve_apply_path(
            source_file,
            patch_result.original_code,
            source_ctx=source_ctx,
        )
        if patch_result.original_code == patch_result.modified_code:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_idempotent_skip",
                metadata={**metadata, "apply_status": "already_applied"},
                tier_reason=(*tr, "tier2_apply_idempotent_skip"),
                **v2,
            )
        if self.dry_run:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_dry_run_simulated",
                metadata={**metadata, "dry_run": True, "apply_status": "simulated"},
                tier_reason=(*tr, "tier2_apply_dry_run"),
                **v2,
            )

        repo_root = self._detect_repo_root(apply_path)
        if repo_root is not None:
            clean_state = GitManager(repo_root=repo_root).is_clean()
            if not clean_state.success:
                return AutoFixResult(
                    finding_id=finding_id,
                    pattern_id=pattern_id,
                    tier=Tier.TIER_2,
                    patch=patch_result.diff,
                    confidence=confidence,
                    validation_results=validation,
                    strategy="tier2_approved_apply_skipped_repo_dirty",
                    metadata={**metadata, "apply_error": clean_state.error, "git_status": clean_state.output},
                    tier_reason=(*tr, "tier2_apply_repo_dirty"),
                    **v2,
                )

        repo_rel = self._repo_relative_path_for(source_file, source_ctx)
        original_sha = hashlib.sha256(patch_result.original_code.encode("utf-8")).hexdigest()
        apply_result = apply_patch(
            apply_path,
            patch_result.diff,
            expected_original_sha256=original_sha,
            file_content=patch_result.original_code,
            repo_relative_path=repo_rel,
        )
        if not apply_result.success:
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=validation,
                strategy="tier2_approved_apply_failed",
                metadata={**metadata, "apply_error": apply_result.error, **apply_result.metadata},
                tier_reason=(*tr, "tier2_apply_patch_failed"),
                **v2,
            )

        language = self._language_from_path(apply_path)
        post_ib = "pass"
        if base_result is not None and base_result.fix_intent:
            post_ib = str(base_result.fix_intent.get("intent_bounds") or "pass")
        syntax_ok, _ = run_strict_validation(
            language=language,
            original_code=apply_result.original_content,
            modified_code=apply_result.modified_content,
            diff=patch_result.diff,
            finding=finding,
            exploit_context=exploit_ctx,
            intent_bounds=post_ib,
        )
        if syntax_ok.syntax != "pass" or syntax_ok.static != "pass":
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=syntax_ok,
                strategy="tier2_approved_post_apply_validation_failed",
                metadata={**metadata, "apply_error": "post_apply_validation_failed"},
                tier_reason=(*tr, "tier2_post_apply_validation_failed"),
                **v2,
            )

        git_meta = self._commit_and_open_pr_if_enabled(
            finding_id=finding_id,
            finding=finding,
            file_path=apply_path,
            validation=syntax_ok,
            confidence=confidence,
            modified_content=apply_result.modified_content,
            repo_relative_path=repo_rel,
        )
        apply_status = str(git_meta.get("apply_status", ""))
        if apply_status not in {"applied_committed_pr_opened", "api_applied_pr_opened"}:
            self._rollback_file(source_file=apply_path, original_content=apply_result.original_content)
            return AutoFixResult(
                finding_id=finding_id,
                pattern_id=pattern_id,
                tier=Tier.TIER_2,
                patch=patch_result.diff,
                confidence=confidence,
                validation_results=syntax_ok,
                strategy="tier2_approved_apply_pr_failed",
                metadata={**metadata, **git_meta, "apply_error": "tier2_requires_open_pr"},
                tier_reason=(*tr, "tier2_apply_pr_not_opened"),
                **v2,
            )
        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_2,
            patch=patch_result.diff,
            confidence=confidence,
            validation_results=syntax_ok,
            strategy="tier2_approved_applied",
            metadata={**metadata, **git_meta, "manual_approval_required": False, "approval_status": "applied"},
            tier_reason=(*tr, "tier2_manual_approval_applied"),
            **v2,
        )

    def _enrich_llm_patch_metadata(
        self,
        *,
        result_meta: dict[str, Any],
        tier: Tier,
        patch_result: Any,
        finding: dict[str, Any],
        validation: ValidationResults,
        v2_meta: dict[str, Any],
    ) -> dict[str, Any]:
        """Run the LLMPatchTierClassifier to enrich LLM patch metadata.

        Adds: ``simulation_summary``, ``validation_summary``,
        ``downgrade_reasons``, ``auto_merge_allowed``, ``requires_human_review``,
        ``advisory_only``.  Never raises.
        """
        try:
            from project_analysis.Auto.llm.tiering import classify_llm_patch

            sim_result = v2_meta.get("pre_tier_simulation")
            decision = classify_llm_patch(
                patch={
                    "diff": patch_result.diff,
                    "changed_lines": result_meta.get("changed_lines", 0),
                    "files_touched": result_meta.get("files_touched", []),
                    "confidence": result_meta.get("ai_confidence", 0.0),
                },
                finding=finding,
                validation_result=validation,
                simulation_result=sim_result,
                patch_source=str(result_meta.get("patch_source", "llm")),
            )
            return {
                **result_meta,
                "simulation_summary": decision.simulation_summary,
                "validation_summary": decision.validation_summary,
                "downgrade_reasons": decision.downgrade_reasons,
                "auto_merge_allowed": decision.auto_merge_allowed,
                "requires_human_review": decision.requires_human_review,
                "advisory_only": decision.advisory_only,
                "tier_reason_classifier": decision.reason,
            }
        except Exception as exc:
            logger.warning("_enrich_llm_patch_metadata raised: %s", exc)
            # Safe fallback — add conservative metadata
            return {
                **result_meta,
                "simulation_summary": {},
                "validation_summary": {},
                "downgrade_reasons": [f"metadata_enrichment_error: {type(exc).__name__}"],
                "auto_merge_allowed": tier == Tier.TIER_1,
                "requires_human_review": tier != Tier.TIER_1,
                "advisory_only": tier == Tier.TIER_3,
            }

    def _run_pre_tier_llm_simulation(
        self,
        *,
        patch_result: Any,
        finding: dict[str, Any],
        source_file: Path,
        language: str,
        validate_fn: Any | None = None,
    ) -> Any | None:
        """Run in-memory simulation BEFORE tier assignment for LLM patches.

        This allows the policy evaluator to receive ``simulation_passed`` as
        part of the ``FixCandidateSummary``, enabling LLM patches to reach
        Tier-1 when all gates pass.

        Returns a ``PatchSimulationResult`` or None when simulation is not
        applicable / not required.  Never raises.
        """
        try:
            from project_analysis.Auto.llm.simulation import simulate_patch
            from project_analysis.Auto.policy.defaults import require_simulation_for_llm

            if not require_simulation_for_llm():
                return None

            # Only simulate LLM-generated patches.
            generated_by = str(patch_result.metadata.get("generated_by", ""))
            if generated_by != "llm":
                return None

            if not patch_result.success or not patch_result.diff.strip():
                return None

            repo_root = self._detect_repo_root(source_file)
            return simulate_patch(
                original_code=patch_result.original_code,
                modified_code=patch_result.modified_code,
                diff=patch_result.diff,
                source_file=source_file,
                language=language,
                patch_source=str(patch_result.metadata.get("patch_source", "llm")),
                finding=finding,
                repo_root=repo_root,
                validate_fn=validate_fn,
            )
        except Exception as exc:
            logger.warning("_run_pre_tier_llm_simulation raised: %s", exc)
            return None

    def _evaluate_llm_post_apply_simulation(
        self,
        *,
        # New high-level signature (used internally by the engine):
        original_code: str = "",
        modified_code: str = "",
        diff: str = "",
        source_file: Path | None = None,
        patch_source: str = "deterministic",
        language: str = "unknown",
        metadata: dict[str, Any] | None = None,
        strategy: str = "",
        # Legacy keyword arg (backward compat with existing tests):
        repo_root: Path | None = None,
    ) -> Any:
        """Run post-apply simulation for LLM-assisted patches.

        Two call modes
        --------------
        New structured mode (used by engine internally):
            Accepts ``original_code``, ``modified_code``, ``diff``,
            ``source_file``, ``patch_source``, ``language``.
            Returns a structured ``SimulationResult``.

        Legacy mode (backward-compatible with existing tests):
            Called with ``repo_root=..., metadata=..., strategy=...``
            (without ``original_code``/``diff``).
            Returns ``(ok: bool, meta: dict)``.

        Never raises.
        """
        from project_analysis.Auto.post_apply_simulation import (
            command_argv,
            evaluate_patch_simulation,
            gate_enabled,
            patch_involved_llm,
            run_simulation,
        )

        from project_analysis.Auto.policy.contracts import SimulationResult

        # Detect legacy call mode: caller passes repo_root without original_code/diff.
        _is_legacy = repo_root is not None and not original_code and not diff

        if _is_legacy:
            _meta = metadata or {}
            _strategy = strategy or ""
            if not gate_enabled():
                return True, {"simulation_ok": True, "simulation_status": "gate_disabled"}
            if not patch_involved_llm(_meta, _strategy):
                return True, {"simulation_ok": True, "simulation_status": "not_llm_patch"}
            argv = command_argv()
            if argv is None:
                return False, {
                    "simulation_ok": False,
                    "simulation_status": "missing_command",
                    "simulation_exit_code": None,
                }
            result = run_simulation(repo_root, argv, 600)
            ok = bool(result.get("simulation_ok"))
            return ok, result

        # New structured path.
        try:
            _repo_root = repo_root or (self._detect_repo_root(source_file) if source_file else None)
            sim = evaluate_patch_simulation(
                original_code=original_code,
                modified_code=modified_code,
                diff=diff,
                source_file=source_file,
                patch_source=patch_source,
                language=language,
                repo_root=_repo_root,
                metadata=metadata or {},
                strategy=strategy,
            )
            logger.info(
                "Simulation for %s: passed=%s checks=%s failed=%s",
                source_file.name if source_file else "unknown",
                sim.simulation_passed,
                list(sim.checks_run),
                list(sim.failed_checks),
            )
            return sim
        except Exception as exc:
            logger.warning("Simulation evaluation raised: %s", exc)
            return SimulationResult.not_run()

    def _compute_auto_merge_eligibility(
        self,
        *,
        tier: Any,
        validation: ValidationResults,
        patch_source: str,
        simulation_result: Any | None,
        diff: str,
        ci_status: str | None = None,
    ) -> tuple[bool, list[str]]:
        """Compute auto-merge eligibility from deterministic gates only.

        The LLM never contributes to this decision.  Returns (eligible, blockers).
        Tier 2 is structurally ineligible — this is enforced here and again at
        the call site.

        ``ci_status`` may be "pass", "fail", "pending", or None (unknown/not run).
        When CI is required for auto-merge and status is not "pass", auto-merge is
        blocked. When ``ci_status=None`` (status not available), auto-merge is
        blocked by default (fail-closed).
        """
        from project_analysis.Auto.models import Tier
        from project_analysis.Auto.policy.defaults import require_ci_for_automerge
        from project_analysis.Auto.policy.reasons import (
            SIMULATION_FAILED,
            SIMULATION_NOT_AVAILABLE,
            TIER2_NEVER_AUTO_MERGE,
        )

        blockers: list[str] = []

        # Fail-closed: unknown or None tier blocks auto-merge.
        if tier is None:
            blockers.append("unknown_tier_fail_closed")
            return False, blockers

        # Tier 2 can never auto-merge (structural, not config-based).
        if tier == Tier.TIER_2:
            blockers.append(TIER2_NEVER_AUTO_MERGE)
            return False, blockers

        # Tier 3 has no patch.
        if tier == Tier.TIER_3:
            blockers.append("tier3_no_patch")
            return False, blockers

        # Validation must fully pass.
        if not validation.passed:
            blockers.append("validation_not_fully_passed")

        # Diff must be bounded (policy-driven via AUTOFIX_MAX_TIER1_CHANGED_LINES).
        if self._count_changed_lines(diff) > max_tier1_changed_lines():
            blockers.append("diff_too_large_for_auto_merge")

        if self._modified_files_in_diff(diff) > max_tier1_files():
            blockers.append("too_many_files_for_auto_merge")

        # For LLM-sourced patches, simulation must have passed.
        is_llm_source = patch_source in ("bounded_llm", "hybrid_llm", "llm")
        if is_llm_source:
            if simulation_result is None:
                blockers.append(SIMULATION_NOT_AVAILABLE)
            elif not getattr(simulation_result, "simulation_passed", False):
                blockers.append(SIMULATION_FAILED)

        # CI status gate: when required, CI must be "pass".
        if require_ci_for_automerge():
            if ci_status is None:
                blockers.append("ci_status_unknown_fail_closed")
            elif ci_status == "fail":
                blockers.append("ci_status_fail")
            elif ci_status == "pending":
                blockers.append("ci_status_pending")
            # ci_status == "pass" → gate passes, no blocker added.

        # Engine config gates.
        if not self._auto_merge:
            blockers.append("auto_merge_disabled")

        # Also check the AUTOFIX_AUTO_MERGE env-var gate.
        from project_analysis.Auto.policy.defaults import auto_merge_enabled

        if not auto_merge_enabled():
            blockers.append("auto_merge_env_disabled")

        if self._github_client is None:
            blockers.append("no_github_client")

        eligible = len(blockers) == 0
        return eligible, blockers

    def _commit_and_open_pr_if_enabled(
        self,
        finding_id: str,
        finding: dict[str, Any],
        file_path: Path,
        validation: ValidationResults,
        confidence: float,
        modified_content: str | None = None,
        repo_relative_path: str | None = None,
        diff: str = "",
    ) -> dict[str, Any]:
        repo_root = self._detect_repo_root(file_path)
        if repo_root is None:
            # No-clone path: try GitHub API applier if client is available.
            return self._commit_via_github_api(
                finding_id=finding_id,
                finding=finding,
                file_path=file_path,
                validation=validation,
                confidence=confidence,
                modified_content=modified_content,
                repo_relative_path=repo_relative_path,
                diff=diff,
            )

        # Acquire per-repo lock to serialise branch/commit/PR per repo.
        _repo_key = str(repo_root)
        _apply_lock = self._get_repo_apply_lock(_repo_key)
        with _apply_lock:
            return self._commit_and_open_pr_locked(
                finding_id=finding_id,
                finding=finding,
                file_path=file_path,
                validation=validation,
                confidence=confidence,
                repo_root=repo_root,
                diff=diff,
            )

    def _finalize_reused_tier1_pr(
        self,
        git_meta: dict[str, Any],
        *,
        finding_id: str,
        patch_result: PatchResult,
        validation: ValidationResults | None = None,
    ) -> dict[str, Any]:
        """Attempt CI check and auto-merge on a verified existing Tier-1 PR."""
        out = dict(git_meta)
        out.setdefault("can_auto_merge_existing", True)
        pr_number = out.get("pr_number")
        if self._github_client is not None and pr_number:
            _ci_status = "unknown"
            try:
                _ci_status = self._github_client.get_pr_ci_status(int(pr_number)) or "unknown"
            except Exception:
                pass
            out["ci_status"] = _ci_status
            patch_source = str((patch_result.metadata or {}).get("patch_source", "unknown"))
            eligible, blockers = self._compute_auto_merge_eligibility(
                tier=Tier.TIER_1,
                validation=validation or ValidationResults(syntax="pass", static="pass", semantic="pass", safe="pass"),
                patch_source=patch_source,
                simulation_result=None,
                diff=patch_result.diff,
                ci_status=_ci_status if _ci_status != "unknown" else None,
            )
            if eligible and self._auto_merge:
                merge_meta = self._attempt_auto_merge(int(pr_number), finding_id=finding_id)
                out.update(merge_meta)
                if merge_meta.get("merged"):
                    out["final_tier"] = "TIER_1"
                    out["autofix_rollback"] = _build_tier1_rollback_metadata(
                        finding_id=finding_id,
                        pr_number=int(pr_number),
                        pr_url=str(out.get("pr_url") or ""),
                        base_branch=self._github_client.base_branch if self._github_client else "",
                        head_branch=str(out.get("branch") or ""),
                        merge_commit_sha=str(merge_meta.get("merge_sha") or ""),
                        head_commit_sha_before_merge=str(out.get("head_sha") or ""),
                    )
                else:
                    out["final_tier"] = "TIER_1_PENDING_CI"
            elif _ci_status in ("pending", "unknown"):
                out["final_tier"] = "TIER_1_PENDING_CI"
                try:
                    from tasks.autofix_tasks import check_pending_ci_and_merge

                    _org_id = getattr(self, "_org_id", None) or 0
                    _project_id = getattr(self, "_project_id", None) or 0
                    check_pending_ci_and_merge.apply_async(
                        kwargs={
                            "run_id": str(self.run_id or ""),
                            "project_id": int(_project_id),
                            "org_id": int(_org_id),
                            "finding_id": finding_id,
                            "pr_number": int(pr_number),
                            "patch_hash": out.get("patch_hash") or "",
                        },
                    )
                except Exception as exc:
                    logger.debug("check_pending_ci_and_merge dispatch failed: %s", exc)
            else:
                out["final_tier"] = "TIER_1_PENDING_CI"
                out["auto_merge_blockers"] = blockers
        return out

    def _commit_and_open_pr_locked(
        self,
        finding_id: str,
        finding: dict[str, Any],
        file_path: Path,
        validation: ValidationResults,
        confidence: float,
        repo_root: Path,
        diff: str = "",
    ) -> dict[str, Any]:
        """Inner body of _commit_and_open_pr_if_enabled, called under per-repo lock."""
        from project_analysis.Auto.apply_idempotency import resolve_git_tier1_apply_target
        from project_analysis.Auto.branch_naming import build_tier1_branch_name, compute_patch_hash

        git = GitManager(repo_root=repo_root)
        branch_name = build_tier1_branch_name(
            run_id=str(self.run_id) if self.run_id else None,
            finding_id=finding_id,
            diff=diff,
        )
        creator = PRCreator(repo_root=repo_root, github_client=self._github_client)

        resolution = resolve_git_tier1_apply_target(
            creator,
            run_id=str(self.run_id) if self.run_id else None,
            finding_id=finding_id,
            diff=diff,
            github_client=self._github_client,
        )
        apply_status = str(resolution.get("apply_status") or "")
        if apply_status == "already_exists_reusable":
            resolution.setdefault("patch_hash", compute_patch_hash(diff))
            return resolution
        if apply_status == "already_exists_mismatch":
            branch_name = str(resolution.get("recommended_branch") or branch_name)
        elif apply_status == "fresh_apply":
            branch_name = str(resolution.get("branch") or branch_name)

        branch_result = git.create_branch(branch_name)
        if not branch_result.success:
            return {"apply_status": "applied_git_failed", "git_error": branch_result.error}
        stage_result = git.stage_changes(file_path)
        if not stage_result.success:
            return {"apply_status": "applied_git_failed", "git_error": stage_result.error}
        commit_message = f"fix(security): {str(finding.get('title', 'autofix')).strip()}"
        commit_result = git.commit(commit_message)
        if not commit_result.success:
            return {"apply_status": "applied_git_failed", "git_error": commit_result.error}
        push_result = git.push(branch_name)
        if not push_result.success:
            return {"apply_status": "applied_git_failed", "git_error": push_result.error}

        if self._budget_manager is not None:
            bd = self._budget_manager.check_pr_budget_sync()
            if not bd.allowed:
                return {
                    "apply_status": "applied_committed_pr_skipped_budget",
                    "branch": branch_name,
                    "budget_decision": bd.to_dict(),
                }

        pr_result = creator.create_pr(
            branch_name=branch_name,
            finding_title=str(finding.get("title", "Security fix")),
            finding_description=str(finding.get("threat_description", "")),
            fix_explanation=str(finding.get("fix", "")),
            validation_results={
                "syntax": validation.syntax,
                "static": validation.static,
                "semantic": validation.semantic,
                "safe": validation.safe,
            },
            confidence=confidence,
            autofix_job_id=str(self.run_id or ""),
            autofix_finding_id=finding_id,
            autofix_patch_hash=compute_patch_hash(diff),
        )
        if not pr_result.success:
            return {"apply_status": "applied_committed_pr_failed", "branch": branch_name, "pr_error": pr_result.error}
        if self._budget_manager is not None:
            self._budget_manager.record_pr_created_sync()
        git_meta: dict[str, Any] = {
            "apply_status": "applied_committed_pr_opened",
            "branch": branch_name,
            "pr_url": pr_result.url,
            "pr_number": pr_result.pr_number,
            "head_sha": pr_result.head_sha,
            "patch_hash": compute_patch_hash(diff),
        }
        # Resolve patch_source label for metrics — best-effort from git meta.
        _patch_source_label = str(git_meta.get("patch_source", "unknown"))

        if self._auto_merge and self._github_client is not None and pr_result.pr_number:
            # Always check CI status first — never auto-merge without it passing.
            _ci_status_auto = "unknown"
            try:
                _ci_status_auto = self._github_client.get_pr_ci_status(pr_result.pr_number) or "unknown"
            except Exception:
                pass

            if _ci_status_auto == "pass":
                merge_meta = self._attempt_auto_merge(pr_result.pr_number, finding_id=finding_id)
                git_meta.update(merge_meta)
                git_meta["final_tier"] = "TIER_1" if merge_meta.get("merged") else "TIER_1_PENDING_CI"
                git_meta["ci_status"] = _ci_status_auto
            elif _ci_status_auto in ("pending", "unknown"):
                # CI not yet complete — queue the watcher and set provisional tier.
                git_meta["final_tier"] = "TIER_1_PENDING_CI"
                git_meta["ci_status"] = _ci_status_auto
                try:
                    from tasks.autofix_tasks import check_pending_ci_and_merge

                    _org_id = getattr(self, "_org_id", None) or 0
                    _project_id = getattr(self, "_project_id", None) or 0
                    check_pending_ci_and_merge.apply_async(
                        kwargs={
                            "run_id": str(self.run_id or ""),
                            "project_id": int(_project_id),
                            "org_id": int(_org_id),
                            "finding_id": str(finding_id),
                            "pr_number": pr_result.pr_number,
                            "pr_url": str(pr_result.url or ""),
                            "branch": str(pr_result.head_sha or ""),
                        },
                        countdown=120,
                    )
                    logger.info(
                        "CI %s for PR #%s — dispatched check_pending_ci_and_merge watcher",
                        _ci_status_auto,
                        pr_result.pr_number,
                    )
                except Exception as _watcher_exc:
                    logger.warning("Failed to dispatch CI watcher: %s", _watcher_exc)
            else:
                # CI failed — downgrade to Tier 2, keep PR open.
                git_meta["final_tier"] = "TIER_2"
                git_meta["ci_status"] = _ci_status_auto
                git_meta["downgrade_reason"] = "ci_failed"
                self._add_ci_failure_comment(
                    pr_number=pr_result.pr_number,
                    finding_id=finding_id,
                    ci_detail="",
                    auto_merge_blockers=["ci_failed"],
                )
                logger.warning(
                    "CI failed for PR #%s finding %s — downgrading to Tier-2",
                    pr_result.pr_number,
                    finding_id,
                )

            if git_meta.get("merged"):
                git_meta["autofix_rollback"] = _build_tier1_rollback_metadata(
                    finding_id=finding_id,
                    pr_number=pr_result.pr_number,
                    pr_url=pr_result.url,
                    base_branch=self._github_client.base_branch if self._github_client else "",
                    head_branch=git_meta.get("branch", ""),
                    merge_commit_sha=git_meta.get("merge_sha", ""),
                    head_commit_sha_before_merge=pr_result.head_sha,
                )
            try:
                from project_analysis.Auto.ops.metrics import increment_counter

                if git_meta.get("merged"):
                    increment_counter("autofix.auto_merge.succeeded", labels={"patch_source": _patch_source_label})
                    increment_counter("autofix.tier1.ci_passed", labels={"patch_source": _patch_source_label})
                else:
                    increment_counter("autofix.auto_merge.blocked", labels={"patch_source": _patch_source_label})
            except Exception:
                pass
        elif pr_result.pr_number:
            # Auto-merge disabled or no GitHub client — PR is open for review.
            # Fetch current CI status from GitHub if a client is available.
            _ci_status = "unknown"
            _auto_merge_blockers: list[str] = []
            if self._github_client is not None and pr_result.pr_number:
                try:
                    _ci_status = self._github_client.get_pr_ci_status(pr_result.pr_number) or "unknown"
                except Exception:
                    _ci_status = "unknown"
            if not self._auto_merge:
                _auto_merge_blockers.append("auto_merge_disabled")
            if self._github_client is None:
                _auto_merge_blockers.append("no_github_client")

            from project_analysis.Auto.policy.defaults import downgrade_failed_ci_to_tier2

            if _ci_status == "fail" and downgrade_failed_ci_to_tier2():
                git_meta["final_tier"] = "TIER_2"
                git_meta["downgrade_reason"] = "ci_failed"
                git_meta["ci_status"] = _ci_status
                git_meta["auto_merge_blockers"] = _auto_merge_blockers
                logger.warning(
                    "CI failed for PR #%s finding %s — downgrading to Tier-2 (review-required)",
                    pr_result.pr_number,
                    finding_id,
                )
                self._add_ci_failure_comment(
                    pr_number=pr_result.pr_number,
                    finding_id=finding_id,
                    ci_detail=git_meta.get("ci_detail", ""),
                    auto_merge_blockers=_auto_merge_blockers,
                )
                try:
                    from project_analysis.Auto.ops.metrics import increment_counter

                    increment_counter(
                        "autofix.tier1.ci_failed_downgraded",
                        labels={"patch_source": _patch_source_label},
                    )
                except Exception:
                    pass
            else:
                # CI pending/unknown/unavailable or auto-merge simply disabled —
                # leave PR open, record status.
                git_meta["final_tier"] = "TIER_1_PENDING_CI"
                git_meta["ci_status"] = _ci_status
                git_meta["auto_merge_blockers"] = _auto_merge_blockers
                logger.info(
                    "Auto-merge deferred for PR #%s finding %s: ci_status=%s blockers=%s",
                    pr_result.pr_number,
                    finding_id,
                    _ci_status,
                    _auto_merge_blockers,
                )
                # Dispatch CI watcher task when CI is pending (not just disabled).
                if "auto_merge_disabled" not in _auto_merge_blockers and _ci_status in (
                    "pending",
                    "unknown",
                ):
                    try:
                        from tasks.autofix_tasks import check_pending_ci_and_merge

                        _org_id = getattr(self, "_org_id", None) or 0
                        _project_id = getattr(self, "_project_id", None) or 0
                        check_pending_ci_and_merge.apply_async(
                            kwargs={
                                "run_id": str(self.run_id or ""),
                                "project_id": int(_project_id),
                                "org_id": int(_org_id),
                                "finding_id": str(finding_id),
                                "pr_number": pr_result.pr_number,
                                "pr_url": str(pr_result.url or ""),
                                "branch": str(pr_result.head_sha or ""),
                                "patch_source": _patch_source_label,
                            },
                            countdown=60,
                        )
                        logger.info(
                            "Dispatched check_pending_ci task for PR #%s finding=%s",
                            pr_result.pr_number,
                            finding_id,
                        )
                    except Exception as exc:
                        logger.debug("check_pending_ci_and_merge dispatch failed: %s", exc)
                try:
                    from project_analysis.Auto.ops.metrics import increment_counter

                    increment_counter("autofix.auto_merge.blocked", labels={"patch_source": _patch_source_label})
                except Exception:
                    pass

        return git_meta

    def _commit_via_github_api(
        self,
        *,
        finding_id: str,
        finding: dict[str, Any],
        file_path: Path,
        validation: ValidationResults,
        confidence: float,
        modified_content: str | None = None,
        repo_relative_path: str | None = None,
        diff: str = "",
    ) -> dict[str, Any]:
        """Apply patch and open PR via GitHub Contents API (no local .git required).

        Delegates to GitHubAPIApplier when a GitHub client is available.
        Falls back to applied_no_repo when no client is configured.
        """
        if self._github_client is None:
            return {"apply_status": "applied_no_repo", "reason": "no_github_client_for_api_apply"}

        try:
            from project_analysis.Auto.applier.github_api_applier import GitHubAPIApplier
            from project_analysis.Auto.branch_naming import build_tier1_branch_name

            repo_key = getattr(self._github_client, "repo_full_name", "") or ""
            _apply_lock = self._get_repo_apply_lock(repo_key or finding_id)
            branch_name = build_tier1_branch_name(
                run_id=str(self.run_id) if self.run_id else None,
                finding_id=finding_id,
                diff=diff,
            )
            with _apply_lock:
                applier = GitHubAPIApplier(github_client=self._github_client)
                git_meta = applier.apply_and_open_pr(
                    branch_name=branch_name,
                    file_path=file_path,
                    finding=finding,
                    validation=validation,
                    confidence=confidence,
                    finding_id=finding_id,
                    auto_merge=False,
                    file_content=modified_content,
                    repo_relative_path=repo_relative_path,
                    run_id=str(self.run_id) if self.run_id else None,
                    diff=diff,
                )
                apply_status = str(git_meta.get("apply_status") or "")
                if apply_status == "already_exists_reusable":
                    return self._finalize_reused_tier1_pr(
                        git_meta,
                        finding_id=finding_id,
                        patch_result=PatchResult(
                            original_code="",
                            modified_code=modified_content or "",
                            diff=diff,
                            success=True,
                        ),
                        validation=validation,
                    )
                if (
                    git_meta.get("apply_status") == "api_applied_pr_opened"
                    and self._auto_merge
                    and git_meta.get("pr_number")
                ):
                    merge_meta = self._attempt_auto_merge(
                        int(git_meta["pr_number"]),
                        finding_id=finding_id,
                    )
                    git_meta.update(merge_meta)
                    if merge_meta.get("merged"):
                        git_meta["final_tier"] = "TIER_1"
                        git_meta["autofix_rollback"] = _build_tier1_rollback_metadata(
                            finding_id=finding_id,
                            pr_number=int(git_meta["pr_number"]),
                            pr_url=str(git_meta.get("pr_url") or ""),
                            base_branch=self._github_client.base_branch if self._github_client else "",
                            head_branch=str(git_meta.get("branch") or ""),
                            merge_commit_sha=str(merge_meta.get("merge_sha") or ""),
                            head_commit_sha_before_merge=str(git_meta.get("head_sha") or ""),
                        )
                return git_meta
        except ImportError:
            logger.debug("GitHubAPIApplier not available — returning applied_no_repo")
            return {"apply_status": "applied_no_repo", "reason": "github_api_applier_unavailable"}
        except Exception as exc:
            logger.warning("_commit_via_github_api failed finding_id=%s: %s", finding_id, exc)
            return {"apply_status": "applied_no_repo", "reason": f"github_api_apply_error:{type(exc).__name__}"}

    def _add_ci_failure_comment(
        self,
        *,
        pr_number: int,
        finding_id: str,
        ci_detail: str,
        auto_merge_blockers: list[str],
    ) -> None:
        """Post a review comment on a PR when CI fails, preventing auto-merge.

        Safe: never raises — failure is logged and swallowed so the PR path
        continues even when the comment cannot be posted.
        """
        if self._github_client is None:
            return
        try:
            body_lines = [
                "## AutoFix: Auto-merge blocked (CI failure)",
                "",
                f"**Finding ID:** `{finding_id}`",
                "",
                "AutoFix opened this PR but could not auto-merge because CI checks failed.",
                "Please review the patch, fix any CI failures, and merge manually when ready.",
            ]
            if ci_detail:
                body_lines += ["", f"**CI detail:** {ci_detail}"]
            if auto_merge_blockers:
                body_lines += ["", "**Blockers:** " + ", ".join(auto_merge_blockers)]
            body_lines += [
                "",
                "To revert after manual merge, use the AutoFix revert API or the Slack Revert button.",
            ]
            self._github_client.create_pr_comment(pr_number, body="\n".join(body_lines))
        except Exception as exc:
            logger.warning("_add_ci_failure_comment failed for PR #%s: %s", pr_number, exc)

    def _attempt_auto_merge(self, pr_number: int, *, finding_id: str) -> dict[str, Any]:
        """Squash-merge an open PR when ``auto_merge`` is enabled.

        If merge is blocked by branch protection (HTTP 405/409), the PR is
        enqueued in the deferred merge queue for later retry when the blocking
        conditions are resolved (CI passes, reviews approved, etc.).
        """
        client = self._github_client
        if client is None:
            return {"merge_status": "skipped", "merge_error": "no_github_client"}

        commit_title = f"fix(security): autofix {finding_id}"
        try:
            merge_result = client.merge_pr(
                pr_number,
                merge_method="squash",
                commit_title=commit_title,
            )
            if merge_result.get("merged"):
                logger.info(
                    "Auto-merged PR #%s for finding %s (sha=%s)",
                    pr_number,
                    finding_id,
                    merge_result.get("merge_sha", "")[:7],
                )
                return merge_result

            http_status = merge_result.get("http_status", 0)
            blocked_by_protection = http_status in (405, 409, 422)
            if blocked_by_protection:
                self._enqueue_for_deferred_merge(
                    pr_number=pr_number,
                    finding_id=finding_id,
                    commit_title=commit_title,
                    last_error=merge_result.get("merge_error", ""),
                )
                merge_result["merge_status"] = "queued"
                logger.info(
                    "PR #%s enqueued for deferred merge (finding %s, http=%s)",
                    pr_number,
                    finding_id,
                    http_status,
                )
            else:
                logger.warning(
                    "Auto-merge failed for PR #%s finding %s: %s",
                    pr_number,
                    finding_id,
                    merge_result.get("merge_error"),
                )
            return merge_result
        except Exception as exc:
            logger.warning("Auto-merge exception for PR #%s: %s", pr_number, exc)
            return {"merge_status": "failed", "merge_error": str(exc), "merged": False}

    def _enqueue_for_deferred_merge(
        self,
        *,
        pr_number: int,
        finding_id: str,
        commit_title: str,
        last_error: str,
    ) -> None:
        client = self._github_client
        if client is None:
            return
        repo_full = f"{client.owner}/{client.repo}"
        try:
            from services.autofix_merge_queue_service import enqueue

            enqueue(
                project_id=self.project_id,
                run_id=self.run_id or "unknown",
                repo_full_name=repo_full,
                pr_number=pr_number,
                finding_id=finding_id,
                merge_method="squash",
                commit_title=commit_title,
                last_error=last_error,
            )
        except Exception as exc:
            logger.warning("Failed to enqueue PR #%s for deferred merge: %s", pr_number, exc)

    def _detect_repo_root(self, file_path: Path) -> Path | None:
        current = file_path.resolve().parent
        while True:
            if (current / ".git").exists():
                return current
            if current == current.parent:
                break
            current = current.parent
        return None

    @staticmethod
    def _count_changed_lines(diff: str) -> int:
        count = 0
        for line in diff.splitlines():
            if line.startswith(("---", "+++", "@@")):
                continue
            if line.startswith("+") or line.startswith("-"):
                count += 1
        return count

    @staticmethod
    def _modified_files_in_diff(diff: str) -> int:
        return sum(1 for line in diff.splitlines() if line.startswith("+++ "))

    @staticmethod
    def _downgrade_with_reason(
        finding_id: str,
        pattern_id: str,
        patch: str,
        confidence: float,
        validation: ValidationResults,
        strategy: str,
        metadata: dict[str, Any],
        exploit_context: dict[str, Any] | None = None,
        fix_intent: dict[str, Any] | None = None,
        exploit_validation: dict[str, Any] | None = None,
        tier_reason: tuple[str, ...] = ("downgraded_to_tier2",),
    ) -> AutoFixResult:
        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_2,
            patch=patch,
            confidence=min(confidence, 0.8),
            validation_results=validation,
            strategy=strategy,
            metadata=metadata,
            exploit_context=exploit_context,
            fix_intent=fix_intent,
            exploit_validation=exploit_validation,
            tier_reason=tier_reason,
        )

    @staticmethod
    def _rollback_file(source_file: Path, original_content: str) -> None:
        try:
            source_file.parent.mkdir(parents=True, exist_ok=True)
            source_file.write_text(original_content, encoding="utf-8")
        except OSError:
            logger.debug("AutoFix rollback skipped for %s", source_file)

    @staticmethod
    def _pattern_supports_language(pattern: FixPattern, language: str) -> bool:
        if pattern.language == "unknown":
            return True
        return pattern.language == language

    @staticmethod
    def _attach_tier2_approval_metadata(
        tier: Tier,
        metadata: dict[str, Any],
        finding_id: str,
        has_patch: bool,
        source_file: Path,
    ) -> dict[str, Any]:
        if tier != Tier.TIER_2 or not has_patch:
            return metadata
        return {
            **metadata,
            "manual_approval_required": True,
            "approval_status": "pending",
            "approval_action": "approve_and_apply_tier2",
            "approval_hint": (
                "Run AutoFix with --approve-tier2 "
                f"{finding_id} to apply this patch and open a PR for {source_file.as_posix()}."
            ),
        }

    @staticmethod
    def _unknown_pattern() -> FixPattern:
        return FixPattern(
            id="unknown_pattern",
            match_conditions=MatchConditions(title_keywords=(), archetypes=(), categories=()),
            fix_type=FixType.AI_ONLY,
            language="unknown",
            codemod_function=None,
            validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
            confidence_base=0.5,
            fixability=PatternFixability(
                deterministic_possible=False,
                safe_auto_apply=False,
                requires_ai_refinement=True,
            ),
        )

    @staticmethod
    def _no_fix_result(
        finding_id: str,
        strategy: str,
        pattern_id: str = "",
        exploit_context: dict[str, Any] | None = None,
        fix_intent: dict[str, Any] | None = None,
        finding: dict[str, Any] | None = None,
        source_file: Path | None = None,
        original_code: str | None = None,
        source_ctx: Any | None = None,
    ) -> AutoFixResult:
        metadata: dict[str, Any] = {}
        if finding is not None:
            metadata["finding_title"] = str(finding.get("title") or "")[:220]
            metadata["developer_prompt"] = build_developer_prompt(
                finding,
                source_file,
                original_code,
                exploit_context,
                fix_intent,
                reason=strategy,
            )
        # Enrich with VFS source provenance when available
        if source_ctx is not None:
            metadata["source_origin"] = source_ctx.source_origin
            metadata["source_debug"] = source_ctx.debug_metadata
        else:
            metadata["source_origin"] = "unknown"
        return AutoFixResult(
            finding_id=finding_id,
            pattern_id=pattern_id,
            tier=Tier.TIER_3,
            patch="",
            confidence=0.0,
            validation_results=skipped_validation_results(),
            strategy=strategy,
            metadata=metadata,
            exploit_context=exploit_context,
            fix_intent=fix_intent,
            exploit_validation=None,
            tier_reason=("no_patch", f"strategy_{strategy}"),
        )
