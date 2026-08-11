"""
Safe agent execution layer — strict isolation boundary.

All agent invocations from the backend MUST go through this module.
Every public function:
  1. Wraps agent calls in try/except (catches ALL exceptions)
  2. Enforces a timeout
  3. Validates output shape
  4. Returns a safe default on any failure

The backend never breaks regardless of agent state.

Architecture::

    Backend (governance routes / Celery tasks)
        ↓
    agent_runner (THIS MODULE) — isolation boundary
        ↓
    ai_engine (phase2 / phase3 / policy_intelligence)
"""

from __future__ import annotations

import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_AI_ENGINE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "ai_engine",
)
if _AI_ENGINE_DIR not in sys.path:
    sys.path.insert(0, _AI_ENGINE_DIR)

AGENT_TIMEOUT_SECONDS = int(os.getenv("AGENT_TIMEOUT_SECONDS", "30"))
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="agent-runner")


@dataclass
class AgentResult:
    """Normalised result returned by every safe runner."""

    success: bool
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    degraded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "data": self.data,
            "errors": self.errors,
            "elapsed_ms": self.elapsed_ms,
            "degraded": self.degraded,
        }


def _safe_pre_generation(
    prompt: str,
    org_id: str,
    project_id: str,
    *,
    file_paths: list[str] | None = None,
    cwd: str | None = None,
    model: str | None = None,
    use_llm_guidance: bool = True,
) -> dict[str, Any]:
    """Inner function — runs INSIDE the timeout wrapper."""
    from policy_intelligence.guidance_service import build_guidance_payload_from_prompt

    response = build_guidance_payload_from_prompt(
        user_prompt=prompt,
        org_id=str(org_id),
        project_id=str(project_id),
        cwd=cwd,
        model=model,
        use_llm_guidance=use_llm_guidance,
    )
    return {
        "intent": response.intent,
        "relevant_rules": response.relevant_rules,
        "guidance": response.guidance,
        "rule_count": len(response.relevant_rules),
        "errors": [],
        "has_guidance": bool(response.guidance),
    }


def _safe_post_generation(
    diff_or_code: str,
    org_id: str,
    project_id: str,
    *,
    intent_hint: str = "",
    file_paths: list[str] | None = None,
    cwd: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Inner function — runs INSIDE the timeout wrapper."""
    from policy_intelligence.rule_validation_service import validate_code_against_rules

    response = validate_code_against_rules(
        code_or_diff=diff_or_code,
        org_id=str(org_id),
        project_id=str(project_id),
        intent_hint=intent_hint,
        cwd=cwd,
        model=model,
    )
    return {
        "follows_rules": response.follows_rules,
        "violations": [v.__dict__ for v in response.violations],
        "suggestions": [s.__dict__ for s in response.suggestions],
        "files_analyzed": list(file_paths or []),
        "rule_count": len(response.violations) + len(response.suggestions),
        "violation_count": len(response.violations),
        "errors": [],
    }


def _safe_phase3(
    project_id: int | str,
    *,
    repo_name: str = "",
    pr_number: int = 0,
    pr_url: str = "",
    base_branch: str = "main",
) -> dict[str, Any]:
    """Inner function — runs INSIDE the timeout wrapper."""
    from phase3.orchestrators.phase3_orchestrator import run_phase3_pipeline

    result = run_phase3_pipeline(
        project_id=int(project_id),
        repo_name=repo_name,
        pr_number=pr_number,  # passed through so Phase 3 reads the PR-specific artifact
        pr_url=pr_url,
        base_branch=base_branch,
    )
    return result.to_dict()


def _safe_policy_distillation(org_id: str) -> dict[str, Any]:
    """Inner function — runs INSIDE the timeout wrapper.

    Scans all files under ``<workspace>/<org_id>/uploaded_docs/``, builds
    document payloads, and runs the policy distillation engine.
    """
    from policy_intelligence.policy_distillation_service import (
        distill_org_rules_to_workspace,
    )
    from policy_intelligence.workspace_manager import ensure_org_workspace

    org_dir = ensure_org_workspace(org_id)
    docs_dir = org_dir / "uploaded_docs"

    documents: list[dict[str, Any]] = []
    if docs_dir.is_dir():
        for fp in sorted(docs_dir.iterdir()):
            if fp.is_file():
                try:
                    text = fp.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    text = f"[binary file: {fp.name}]"
                documents.append({"name": fp.name, "content": text})

    if not documents:
        logger.info("No documents found for org %s — skipping distillation", org_id)
        return {
            "rules_path": str(org_dir / "rules" / "org_rules.yaml"),
            "rule_count": 0,
            "skipped": True,
        }

    rules_path = distill_org_rules_to_workspace(org_id, documents)

    from policy_intelligence.yaml_store import load_rules

    rule_count = 0
    try:
        rule_count = len(load_rules(rules_path))
    except Exception:
        pass

    return {
        "rules_path": str(rules_path),
        "rule_count": rule_count,
        "document_count": len(documents),
    }


def _safe_policy_distillation_documents(
    org_id: str,
    source_documents: list[dict[str, str]],
) -> dict[str, Any]:
    """Run policy distillation for an explicit document set."""
    from policy_intelligence.policy_distillation_service import (
        distill_org_rules_to_workspace,
    )
    from policy_intelligence.workspace_manager import ensure_org_workspace
    from policy_intelligence.yaml_store import load_rules

    ensure_org_workspace(org_id)

    documents: list[dict[str, Any]] = []
    for doc in source_documents:
        path = doc.get("path") or ""
        name = doc.get("name") or os.path.basename(path) or "document"
        if not path:
            continue

        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except Exception:
            text = f"[binary file: {name}]"

        documents.append({"name": name, "content": text})

    if not documents:
        return {
            "rules_path": "",
            "rule_count": 0,
            "document_count": 0,
            "skipped": True,
        }

    rules_path = distill_org_rules_to_workspace(org_id, documents)

    rule_count = 0
    try:
        rule_count = len(load_rules(rules_path))
    except Exception:
        pass

    return {
        "rules_path": str(rules_path),
        "rule_count": rule_count,
        "document_count": len(documents),
    }


def _run_with_timeout(fn, timeout: int | None = None) -> AgentResult:
    """Execute *fn* in a thread pool with a hard timeout.

    Returns an ``AgentResult`` — never raises.
    """
    effective_timeout = timeout or AGENT_TIMEOUT_SECONDS
    start = time.monotonic()
    try:
        future = _executor.submit(fn)
        data = future.result(timeout=effective_timeout)

        if not isinstance(data, dict):
            return AgentResult(
                success=False,
                errors=["Agent returned non-dict output"],
                elapsed_ms=int((time.monotonic() - start) * 1000),
            )

        errors = data.get("errors", [])
        if not isinstance(errors, list):
            errors = []

        # Phase 3 may still build a conservative PR comment when the artifact is missing,
        # but the pipeline must not treat that as a successful analysis run.
        recommendation = data.get("recommendation", {})
        pr_analysis_missing = any(
            "PR analysis artifact not found" in str(e) or "PR analysis data unavailable" in str(e) for e in errors
        )
        if pr_analysis_missing:
            if isinstance(recommendation, dict) and recommendation.get("confidence", 1.0) == 0.0:
                errors = [
                    *errors,
                    "Automated PR analysis unavailable — conservative manual review recommendation applied",
                ]
            return AgentResult(
                success=False,
                degraded=True,
                data=data,
                errors=errors,
                elapsed_ms=int((time.monotonic() - start) * 1000),
            )

        return AgentResult(
            success=True,
            data=data,
            errors=errors,
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )

    except FuturesTimeout:
        logger.warning("Agent execution timed out after %ss", effective_timeout)
        return AgentResult(
            success=False,
            errors=[f"Agent timed out after {effective_timeout}s"],
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )
    except Exception as exc:
        logger.exception(
            "Agent execution failed: %s",
            exc,
        )
        return AgentResult(
            success=False,
            errors=["Agent execution failed — see backend logs"],
            elapsed_ms=int((time.monotonic() - start) * 1000),
        )


# ═══════════════════════════════════════════════════
# PUBLIC API — the ONLY functions backend code calls
# ═══════════════════════════════════════════════════


def run_pre_generation_safe(
    prompt: str,
    org_id: int | str,
    project_id: int | str,
    *,
    file_paths: list[str] | None = None,
    cwd: str | None = None,
    model: str | None = None,
    use_llm_guidance: bool = True,
    timeout: int | None = None,
) -> AgentResult:
    """Run Phase 2 pre-generation guidance — fully isolated.

    Safe to call from governance routes.  On ANY failure returns
    ``AgentResult(success=False)`` and the backend continues normally.
    """
    return _run_with_timeout(
        lambda: _safe_pre_generation(
            prompt,
            str(org_id),
            str(project_id),
            file_paths=file_paths,
            cwd=cwd,
            model=model,
            use_llm_guidance=use_llm_guidance,
        ),
        timeout=timeout,
    )


def run_post_generation_safe(
    diff_or_code: str,
    org_id: int | str,
    project_id: int | str,
    *,
    intent_hint: str = "",
    file_paths: list[str] | None = None,
    cwd: str | None = None,
    model: str | None = None,
    timeout: int | None = None,
) -> AgentResult:
    """Run Phase 2 post-generation validation — fully isolated.

    Safe to call from governance routes or Celery tasks.
    """
    return _run_with_timeout(
        lambda: _safe_post_generation(
            diff_or_code,
            str(org_id),
            str(project_id),
            intent_hint=intent_hint,
            file_paths=file_paths,
            cwd=cwd,
            model=model,
        ),
        timeout=timeout,
    )


def run_phase3_safe(
    project_id: int | str,
    *,
    repo_name: str = "",
    pr_number: int = 0,
    pr_url: str = "",
    base_branch: str = "main",
    timeout: int | None = None,
) -> AgentResult:
    """Run Phase 3 drift analysis pipeline — fully isolated."""
    return _run_with_timeout(
        lambda: _safe_phase3(
            project_id,
            repo_name=repo_name,
            pr_number=pr_number,
            pr_url=pr_url,
            base_branch=base_branch,
        ),
        timeout=timeout,
    )


def run_policy_distillation_safe(
    org_id: int | str,
    *,
    timeout: int | None = None,
) -> AgentResult:
    """Run policy distillation for an org workspace — fully isolated.

    Reads all documents from ``uploaded_docs/``, runs the distiller agent,
    and writes ``org_rules.yaml``.  Safe to call from Celery tasks.
    """
    return _run_with_timeout(
        lambda: _safe_policy_distillation(str(org_id)),
        timeout=timeout,
    )


def run_policy_distillation_documents_safe(
    org_id: int | str,
    source_documents: list[dict[str, str]],
    *,
    timeout: int | None = None,
) -> AgentResult:
    """Run policy distillation for an explicit set of documents."""
    return _run_with_timeout(
        lambda: _safe_policy_distillation_documents(
            str(org_id),
            source_documents,
        ),
        timeout=timeout,
    )
