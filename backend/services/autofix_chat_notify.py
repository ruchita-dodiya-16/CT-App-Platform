"""Notify chat integrations when AutoFix completes.

This module lives in the services layer because its responsibility is
*delivery* — routing a structured event through ChatIntegrationService —
not project analysis logic.  All project-analysis code (agents, engines,
workspaces) stays in ``project_analysis/``; this module is the bridge that
translates an AutoFix report into a provider-agnostic notification.

Callers pass the raw ``autofix_results`` report produced by
:class:`project_analysis.Auto.engine.AutoFixEngine`.  This module assembles
a structured, provider-agnostic summary and routes it through
:class:`services.chat_integration_service.ChatIntegrationService` — the same
façade used by PR Analysis notifications.  No Slack-specific imports belong
here; all rendering decisions live inside the plugin layer.

Entry points
------------
``notify_autofix_completed(project_id, autofix_report, autofix_summary)``
    Async; called from :class:`project_analysis.meta_orchestrator_agent.MetaOrchestratorAgent`.

``notify_autofix_completed_sync(project_id, report)``
    Sync wrapper for the standalone ``run_autofix.py`` CLI.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_MAX_CHANGE_ITEMS = 18
_TITLE_MAX = 100
_MAX_TIER_ITEMS = 50  # hard cap per tier for notification payload

_CODEBASE_MARKER = "/codebase/"


# ── Helpers ───────────────────────────────────────────────────────────────────


def strip_workspace_prefix(raw_path: str) -> str:
    """Convert an internal workspace path to a user-facing repo-relative path.

    Internal paths look like:
        /organization_workspace/1/project_workspace/6/repos/Org_Repo/codebase/src/app.py
    or threat-model locations:
        Org/repo/codebase/repo_name/src/app.py

    Returns the portion after the ``/codebase/`` marker so the user sees
    ``src/app.py`` instead of the full internal volume path.
    """
    if not raw_path:
        return ""
    normalised = raw_path.replace("\\", "/")
    idx = normalised.find(_CODEBASE_MARKER)
    if idx != -1:
        return normalised[idx + len(_CODEBASE_MARKER) :]
    if "/repos/" in normalised:
        parts = normalised.split("/repos/", 1)[1]
        slash = parts.find("/")
        return parts[slash + 1 :] if slash != -1 else parts
    return normalised


def _patch_diff_line_counts(patch: str) -> tuple[int, int]:
    """Count added / removed lines in a unified diff (excludes diff headers)."""
    adds = dels = 0
    for line in patch.splitlines():
        if line.startswith(("+++", "---", "\\")):
            continue
        if line.startswith("+"):
            adds += 1
        elif line.startswith("-"):
            dels += 1
    return adds, dels


def _count_tier2_pending_human_approval(autofix_results: Dict[str, Any]) -> int:
    """Return the number of Tier 2 findings awaiting human approval.

    Checks the optional top-level ``tier2_pending_human_approval`` list first
    (populated by :func:`project_analysis.Auto.run_autofix.main`), then falls
    back to inspecting ``metadata.manual_approval_required`` on each result.
    """
    top = autofix_results.get("tier2_pending_human_approval")
    if isinstance(top, list) and top:
        return len(top)
    items = autofix_results.get("autofix_results") or []
    return sum(
        1
        for item in items
        if str(item.get("tier") or "").upper() == "TIER_2"
        and (item.get("metadata") or {}).get("manual_approval_required")
    )


# ── Public builders ───────────────────────────────────────────────────────────


def build_autofix_summary_from_report(autofix_results: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate tier counts and PR URLs from a raw AutoFix report.

    Returns the same shape used by
    :meth:`project_analysis.meta_orchestrator_agent._build_autofix_summary_from_report`
    so callers can share one summary dict across persistence and notification.
    """
    items = autofix_results.get("autofix_results") or []
    tier_distribution: Dict[str, int] = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
    applied_fixes = 0
    pr_urls: List[str] = []
    for item in items:
        tier = str(item.get("tier") or "").upper()
        if tier in tier_distribution:
            tier_distribution[tier] += 1
        if str(item.get("patch") or "").strip():
            applied_fixes += 1
        url = (item.get("metadata") or {}).get("pr_url")
        if isinstance(url, str) and url.strip():
            pr_urls.append(url.strip())
    return {
        "total_findings": int(autofix_results.get("total_findings") or len(items)),
        "tier_distribution": tier_distribution,
        "applied_fixes": applied_fixes,
        "pull_requests_opened": len(pr_urls),
        "pull_request_urls": pr_urls,
    }


_MAX_TIER1_REVERT_ITEMS = 10


def collect_tier1_revert_items(
    autofix_results: Dict[str, Any],
    *,
    run_id: str = "",
    project_id: int = 0,
    max_items: int = _MAX_TIER1_REVERT_ITEMS,
) -> List[Dict[str, Any]]:
    """Return per-finding revert item dicts for Tier-1 auto-merged findings.

    Each entry carries the data needed to render a "Revert AutoFix" button
    without any provider-specific formatting.
    """
    items: List[Dict[str, Any]] = []
    for result in autofix_results.get("autofix_results") or []:
        if len(items) >= max_items:
            break
        tier = str(result.get("tier") or "").upper()
        if tier != "TIER_1":
            continue
        meta = result.get("metadata") or {}
        rollback = meta.get("autofix_rollback") or {}
        merge_status = str(meta.get("merge_status") or rollback.get("auto_merge_status") or "")
        if merge_status != "merged" and not meta.get("merged"):
            continue
        revert_status = str(rollback.get("revert_status") or "available")
        if revert_status == "reverted":
            continue
        finding_id = str(result.get("finding_id") or "")
        if not finding_id:
            continue
        title = str(meta.get("finding_title") or meta.get("title") or result.get("pattern_id") or finding_id)[
            :_TITLE_MAX
        ]
        items.append(
            {
                "finding_id": finding_id,
                "title": title,
                "merge_sha": str(meta.get("merge_sha") or rollback.get("merge_commit_sha") or ""),
                "pr_number": meta.get("pr_number") or rollback.get("pr_number"),
                "branch": str(meta.get("branch") or rollback.get("head_branch") or ""),
                "run_id": run_id or str(rollback.get("run_id") or ""),
                "project_id": project_id,
                "revert_status": revert_status,
            }
        )
    return items


def collect_autofix_change_items(
    autofix_results: Dict[str, Any],
    *,
    max_items: int = _MAX_CHANGE_ITEMS,
    unified_findings: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Build a list of per-finding summary rows for the chat plugin.

    Each row is a plain dict with string values understood by any plugin
    formatter (no Slack-specific content).  Keys:
    ``finding_id``, ``title``, ``tier``, ``file``, ``pattern_id``,
    ``diff_stats``, ``pr_url``, ``severity``, ``lines``.

    If *unified_findings* is provided, file paths and severity are enriched
    from the scanner data (which has the original workspace paths).  Paths
    are automatically stripped to repo-relative form.
    """
    uf_by_title: Dict[str, Dict[str, Any]] = {}
    if unified_findings:
        for uf in unified_findings:
            key = str(uf.get("title") or "").strip().lower()[:120]
            if key and key not in uf_by_title:
                uf_by_title[key] = uf

    rows: List[Dict[str, str]] = []
    all_items = autofix_results.get("autofix_results") or []
    for item in all_items[:max_items]:
        meta = item.get("metadata") or {}
        fid = str(item.get("finding_id") or "")
        title = str(meta.get("finding_title") or "").strip()
        if len(title) > _TITLE_MAX:
            title = title[: _TITLE_MAX - 1] + "\u2026"
        if not title:
            title = str(item.get("pattern_id") or item.get("strategy") or fid)[:_TITLE_MAX]
        tier = str(item.get("tier") or "")

        file_path = str(meta.get("file_path") or meta.get("source_file") or "").strip()
        severity = ""
        lines = ""

        uf_match = _match_unified_finding(title, meta, uf_by_title, unified_findings)
        if uf_match:
            if not file_path:
                file_path = str(uf_match.get("file_path") or "").strip()
            if not file_path:
                locs = uf_match.get("locations") or []
                if locs:
                    file_path = str(locs[0].get("file") or "").strip()
            severity = str(uf_match.get("severity") or uf_match.get("normalized_severity") or "").strip()
            sl = uf_match.get("start_line") or ""
            el = uf_match.get("end_line") or ""
            if not sl and not el:
                locs = uf_match.get("locations") or []
                if locs:
                    lines = str(locs[0].get("lines") or "").strip()
            else:
                lines = f"{sl}-{el}" if sl and el and sl != el else str(sl or el)

        file_path = strip_workspace_prefix(file_path)
        if len(file_path) > 80:
            file_path = "\u2026" + file_path[-79:]

        patch = str(item.get("patch") or "")
        if patch.strip():
            adds, dels = _patch_diff_line_counts(patch)
            diff_stats = f"+{adds} / -{dels} lines" if (adds or dels) else "patch present"
        else:
            diff_stats = "no patch"
        pr_url = str(meta.get("pr_url") or "").strip()
        rows.append(
            {
                "finding_id": fid,
                "title": title,
                "tier": tier,
                "file": file_path,
                "pattern_id": str(item.get("pattern_id") or ""),
                "diff_stats": diff_stats,
                "pr_url": pr_url,
                "severity": severity,
                "lines": lines,
            }
        )
    total = len(all_items)
    if total > max_items:
        rows.append(
            {
                "finding_id": "",
                "title": f"\u2026 and {total - max_items} more finding(s)",
                "tier": "",
                "file": "",
                "pattern_id": "",
                "diff_stats": "",
                "pr_url": "",
                "severity": "",
                "lines": "",
            }
        )
    return rows


def _load_unified_findings(project_id: int) -> Optional[List[Dict[str, Any]]]:
    """Load enrichment findings for the given project.

    Prefers ``threat_model.json`` findings (which share titles with autofix
    results and carry file/severity/line data).  Falls back to
    ``unified_findings.json`` (scanner output) if no threat model exists.
    """
    try:
        import json

        from project_analysis.workspace import analysis_root

        analysis_dir = analysis_root(project_id)

        tm_path = analysis_dir / "threat_model.json"
        try:
            with open(tm_path, encoding="utf-8") as f:
                tm = json.load(f)
            findings = tm.get("findings") or []
            if findings:
                enriched: list[dict] = []
                for f_item in findings:
                    locs = f_item.get("locations") or []
                    fp = locs[0].get("file", "") if locs else ""
                    lines = locs[0].get("lines", "") if locs else ""
                    enriched.append(
                        {
                            "finding_id": str(f_item.get("id") or ""),
                            "id": str(f_item.get("id") or ""),
                            "title": f_item.get("title", ""),
                            "file_path": fp,
                            "severity": f_item.get("severity", ""),
                            "impact": f_item.get("impact", ""),
                            "description": f_item.get("threat_description", ""),
                            "threat_description": f_item.get("threat_description", ""),
                            "risk_level": f_item.get("risk_level", ""),
                            "priority": f_item.get("priority", ""),
                            "start_line": "",
                            "end_line": "",
                            "locations": [{"file": fp, "lines": lines}] if fp else [],
                        }
                    )
                return enriched
        except FileNotFoundError:
            pass

        uf_path = analysis_dir / "unified_findings.json"
        with open(uf_path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _match_unified_finding(
    title: str,
    meta: Dict[str, Any],
    uf_by_title: Dict[str, Dict[str, Any]],
    unified_findings: Optional[List[Dict[str, Any]]],
    *,
    finding_id: str = "",
    file_path: str = "",
    by_id: Optional[Dict[str, Dict[str, Any]]] = None,
    by_title_file: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Best-effort match an autofix result to its unified finding entry."""
    from services.autofix_slack_display import build_finding_indexes, match_source_finding

    if not unified_findings:
        return None
    if by_id is None or by_title_file is None:
        by_id, by_title, by_title_file = build_finding_indexes(unified_findings)
    else:
        _, by_title, _ = build_finding_indexes(unified_findings)
    return match_source_finding(
        finding_id=finding_id,
        title=title,
        file_path=file_path,
        meta=meta,
        by_id=by_id,
        by_title=by_title,
        by_title_file=by_title_file,
        unified_findings=unified_findings,
    )


# ── v2 Per-tier item collectors ───────────────────────────────────────────────


def load_unified_findings(project_id: int) -> Optional[List[Dict[str, Any]]]:
    """Public alias for :func:`_load_unified_findings` used by Slack interactive handlers."""
    return _load_unified_findings(project_id)


def _get_project_name(project_id: int) -> str:
    """Fetch the project name from DB.  Returns ``'Project #<id>'`` on any failure."""
    try:
        from database.db import get_db_session
        from database.models.project_models import Project

        with get_db_session() as session:
            proj = session.query(Project).filter(Project.id == project_id).first()
            if proj and proj.name:
                return proj.name
    except Exception:
        pass
    return f"Project #{project_id}"


def collect_tier1_slack_items(
    autofix_results: Dict[str, Any],
    *,
    run_id: str = "",
    project_id: int = 0,
    unified_findings: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Return enriched Tier 1 items for interactive Slack Block Kit rendering.

    Includes all Tier 1 findings (merged, queued, failed) with merge metadata,
    diff stats, and revert eligibility info.
    """
    from services.autofix_slack_display import (
        build_finding_indexes,
        extract_pr_url,
        is_tier1_merged_from_result,
        log_unresolved_finding_fields,
        resolve_severity,
    )

    items: List[Dict[str, Any]] = []
    uf_by_title: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    by_title_file: Dict[str, Dict[str, Any]] = {}
    if unified_findings:
        by_id, uf_by_title, by_title_file = build_finding_indexes(unified_findings)

    for result in (autofix_results.get("autofix_results") or [])[:_MAX_TIER_ITEMS]:
        tier_value = str(result.get("tier") or "").upper()
        meta = result.get("metadata") or {}
        final_tier = str(meta.get("final_tier") or tier_value).upper()

        # Include both TIER_1 and TIER_1_PENDING_CI in the Tier-1 section
        if tier_value != "TIER_1" and final_tier not in ("TIER_1", "TIER_1_PENDING_CI"):
            continue

        rollback = meta.get("autofix_rollback") or {}
        finding_id = str(result.get("finding_id") or "")
        title = str(meta.get("finding_title") or result.get("pattern_id") or finding_id)[:_TITLE_MAX]
        file_path = strip_workspace_prefix(str(meta.get("file_path") or ""))

        pr_url = extract_pr_url(meta, rollback, result)
        pr_number = meta.get("pr_number") or rollback.get("pr_number")
        merge_sha = str(meta.get("merge_sha") or rollback.get("merge_commit_sha") or "")
        branch = str(meta.get("branch") or rollback.get("head_branch") or "")
        merge_status = str(meta.get("merge_status") or rollback.get("auto_merge_status") or "")
        revert_status = str(rollback.get("revert_status") or "available")
        ci_status = str(meta.get("ci_status") or "")
        merged = is_tier1_merged_from_result(result, meta, rollback)

        # Derive display status — merged takes precedence over stale CI-pending tier
        if merged:
            display_status = (
                "auto-merged"
                if meta.get("auto_merged") or merge_status in ("auto_merged", "applied")
                else "merged"
            )
        elif final_tier == "TIER_1_PENDING_CI":
            display_status = "CI pending"
        elif ci_status == "fail":
            display_status = "CI failed"
        else:
            display_status = merge_status or "applied"

        patch = str(result.get("patch") or "")
        diff_stats = ""
        if patch.strip():
            adds, dels = _patch_diff_line_counts(patch)
            diff_stats = f"+{adds} / -{dels} lines" if (adds or dels) else "patch present"

        uf_match = _match_unified_finding(
            title,
            meta,
            uf_by_title,
            unified_findings,
            finding_id=finding_id,
            file_path=file_path,
            by_id=by_id,
            by_title_file=by_title_file,
        )
        if uf_match and str(uf_match.get("title") or "").strip():
            title = str(uf_match.get("title") or title)[:_TITLE_MAX]
        severity = resolve_severity(meta=meta, source=uf_match or {})
        if not severity:
            log_unresolved_finding_fields(
                finding_id=finding_id,
                title=title,
                tier="TIER_1",
                missing=["severity"],
            )

        sim_verdict = str(meta.get("simulation_status") or meta.get("simulation_verdict") or "")

        items.append(
            {
                "finding_id": finding_id,
                "title": title,
                "file_path": file_path or "Unknown file",
                "diff_stats": diff_stats,
                "pr_number": pr_number,
                "pr_url": pr_url,
                "merge_sha": merge_sha,
                "branch": branch,
                "run_id": run_id or str(rollback.get("run_id") or ""),
                "project_id": project_id,
                "status": display_status,
                "merge_status": merge_status,
                "merged": merged,
                "auto_merged": bool(meta.get("auto_merged") or display_status == "auto-merged"),
                "revert_status": revert_status,
                "severity": severity,
                "final_tier": final_tier,
                "ci_status": ci_status,
                "simulation_verdict": sim_verdict,
            }
        )
    return items


def collect_tier2_slack_items(
    autofix_results: Dict[str, Any],
    *,
    run_id: str = "",
    project_id: int = 0,
    unified_findings: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Return Tier 2 items with PR metadata and review guidance for Slack rendering."""
    from services.autofix_slack_display import (
        build_finding_indexes,
        extract_pr_url,
        log_unresolved_finding_fields,
        resolve_impact,
        resolve_severity,
    )

    items: List[Dict[str, Any]] = []
    uf_by_title: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    by_title_file: Dict[str, Dict[str, Any]] = {}
    if unified_findings:
        by_id, uf_by_title, by_title_file = build_finding_indexes(unified_findings)

    for result in (autofix_results.get("autofix_results") or [])[:_MAX_TIER_ITEMS]:
        if str(result.get("tier") or "").upper() != "TIER_2":
            continue
        meta = result.get("metadata") or {}
        finding_id = str(result.get("finding_id") or "")
        title = str(meta.get("finding_title") or result.get("pattern_id") or finding_id)[:_TITLE_MAX]
        file_path = strip_workspace_prefix(str(meta.get("file_path") or ""))
        pr_url = extract_pr_url(meta, result)
        pr_number = meta.get("pr_number")
        ci_status = str(meta.get("ci_status") or "")

        status = "review required"
        if ci_status == "pending":
            status = "CI pending"
        elif ci_status in ("fail", "failed"):
            status = "CI failed"
        downgrade_reason = str(meta.get("downgrade_reason") or "")
        if downgrade_reason:
            status = f"CI failed — downgraded from Tier-1" if "ci_failed" in downgrade_reason else status

        uf_match = _match_unified_finding(
            title,
            meta,
            uf_by_title,
            unified_findings,
            finding_id=finding_id,
            file_path=file_path,
            by_id=by_id,
            by_title_file=by_title_file,
        )
        if uf_match and str(uf_match.get("title") or "").strip():
            title = str(uf_match.get("title") or title)[:_TITLE_MAX]
        severity = resolve_severity(meta=meta, source=uf_match or {})
        impact = resolve_impact(meta=meta, source=uf_match or {})
        missing: list[str] = []
        if not severity:
            missing.append("severity")
        if not impact:
            missing.append("impact")
        if missing:
            log_unresolved_finding_fields(
                finding_id=finding_id,
                title=title,
                tier="TIER_2",
                missing=missing,
            )

        review_guidance = str(meta.get("approval_hint") or "").strip()
        if not review_guidance:
            review_guidance = "Manual review and merge are required before this fix is applied."

        items.append(
            {
                "finding_id": finding_id,
                "title": title,
                "file_path": file_path or "Unknown file",
                "severity": severity,
                "impact": impact[:300],
                "pr_number": pr_number,
                "pr_url": pr_url,
                "status": status,
                "review_guidance": review_guidance[:500],
                "run_id": run_id,
                "project_id": project_id,
            }
        )
    return items


def collect_tier3_slack_items(
    autofix_results: Dict[str, Any],
    *,
    run_id: str = "",
    project_id: int = 0,
    unified_findings: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Return Tier 3 items with developer prompts and no-patch reasoning for Slack rendering."""
    from services.autofix_slack_display import (
        build_display_developer_prompt,
        build_finding_indexes,
        extract_technical_note,
        friendly_no_patch_reason,
        log_unresolved_finding_fields,
        resolve_impact,
        resolve_severity,
    )

    items: List[Dict[str, Any]] = []
    uf_by_title: Dict[str, Dict[str, Any]] = {}
    by_id: Dict[str, Dict[str, Any]] = {}
    by_title_file: Dict[str, Dict[str, Any]] = {}
    if unified_findings:
        by_id, uf_by_title, by_title_file = build_finding_indexes(unified_findings)

    for result in (autofix_results.get("autofix_results") or [])[:_MAX_TIER_ITEMS]:
        if str(result.get("tier") or "").upper() != "TIER_3":
            continue
        meta = result.get("metadata") or {}
        finding_id = str(result.get("finding_id") or "")
        title = str(meta.get("finding_title") or result.get("pattern_id") or finding_id)[:_TITLE_MAX]
        file_path = strip_workspace_prefix(str(meta.get("file_path") or ""))

        tier_reason = result.get("tier_reason") or []
        raw_no_patch_reason = ""
        if tier_reason:
            if isinstance(tier_reason, (list, tuple)):
                raw_no_patch_reason = "; ".join(str(r) for r in tier_reason[:3])
            else:
                raw_no_patch_reason = str(tier_reason)
        if not raw_no_patch_reason:
            td = meta.get("tier_decision") or {}
            reasons = td.get("reasons") if isinstance(td, dict) else []
            if isinstance(reasons, list) and reasons:
                raw_no_patch_reason = str(reasons[0])

        uf_match = _match_unified_finding(
            title,
            meta,
            uf_by_title,
            unified_findings,
            finding_id=finding_id,
            file_path=file_path,
            by_id=by_id,
            by_title_file=by_title_file,
        )
        if uf_match and str(uf_match.get("title") or "").strip():
            title = str(uf_match.get("title") or title)[:_TITLE_MAX]
        severity = resolve_severity(meta=meta, source=uf_match or {})
        impact = resolve_impact(meta=meta, source=uf_match or {})
        missing: list[str] = []
        if not severity:
            missing.append("severity")
        if not impact:
            missing.append("impact")
        if missing:
            log_unresolved_finding_fields(
                finding_id=finding_id,
                title=title,
                tier="TIER_3",
                missing=missing,
            )

        raw_prompt = str(meta.get("developer_prompt") or "").strip()
        technical_note = extract_technical_note(raw_prompt, raw_no_patch_reason)
        developer_prompt = build_display_developer_prompt(
            title=title,
            file_path=file_path or "Unknown file",
            severity=severity,
            impact=impact,
        )

        items.append(
            {
                "finding_id": finding_id,
                "title": title,
                "file_path": file_path or "Unknown file",
                "severity": severity,
                "impact": impact[:500],
                "no_patch_reason": friendly_no_patch_reason(raw_no_patch_reason),
                "no_patch_reason_raw": raw_no_patch_reason[:300],
                "developer_prompt": developer_prompt[:1800],
                "technical_note": technical_note[:300],
            }
        )
    return items


# ── Notification entry points ─────────────────────────────────────────────────


async def notify_autofix_completed(
    project_id: int,
    autofix_report: Dict[str, Any],
    autofix_summary: Dict[str, Any],
) -> None:
    """Send an AutoFix completion notification through the org's chat integration.

    Resolves the owning org via :func:`project_analysis.workspace.get_project_org_id`.
    When no org is found (project not in DB, or no chat plugin connected), the
    function logs a debug message and returns without raising.

    All provider-specific formatting is delegated to whichever chat plugin is
    connected for the org — this function only builds the provider-agnostic
    :class:`services.chat_integration_service.ChatIntegrationService` call.
    """
    from project_analysis.workspace import get_project_org_id
    from services.autofix_slack_display import count_tier1_merged
    from services.chat_integration_service import ChatIntegrationService

    org_id: Optional[int] = get_project_org_id(project_id)
    if org_id is None:
        logger.debug(
            "Skipping AutoFix chat notification: no org_id for project_id=%s "
            "(connect Slack via Settings UI or ensure the project is stored in DB)",
            project_id,
        )
        return

    td = autofix_summary.get("tier_distribution") or {}
    pending_n = _count_tier2_pending_human_approval(autofix_report)
    pr_urls = list(autofix_summary.get("pull_request_urls") or [])
    uf = _load_unified_findings(project_id)
    change_items = collect_autofix_change_items(autofix_report, unified_findings=uf)

    project_name = _get_project_name(project_id)
    title = f"AutoFix complete \u2014 {project_name}"
    total = int(autofix_summary.get("total_findings") or 0)
    prs_opened = int(autofix_summary.get("pull_requests_opened") or 0)
    body = f"Processed {total} finding(s); {prs_opened} PR(s) opened."

    tier1_items = collect_tier1_slack_items(autofix_report, project_id=project_id, unified_findings=uf)
    tier2_items = collect_tier2_slack_items(autofix_report, project_id=project_id, unified_findings=uf)
    tier3_items = collect_tier3_slack_items(autofix_report, project_id=project_id, unified_findings=uf)
    prs_merged = count_tier1_merged(
        tier1_items,
        tier1_count=int(td.get("TIER_1") or 0),
    )

    try:
        result = await ChatIntegrationService.notify_autofix_run(
            org_id,
            title=title,
            project_id=project_id,
            total_findings=total,
            tier_1=int(td.get("TIER_1") or 0),
            tier_2=int(td.get("TIER_2") or 0),
            tier_3=int(td.get("TIER_3") or 0),
            pull_requests_opened=prs_opened,
            pull_request_urls=pr_urls,
            tier2_pending_count=pending_n,
            body=body,
            change_items=change_items,
            project_name=project_name,
            status="completed",
            tier1_items=tier1_items,
            tier2_items=tier2_items,
            tier3_items=tier3_items,
        )
        if result.get("ok"):
            logger.info(
                "AutoFix chat notification sent: org_id=%s project_id=%s",
                org_id,
                project_id,
            )
        else:
            logger.warning(
                "AutoFix chat notification not delivered: org_id=%s project_id=%s error=%s",
                org_id,
                project_id,
                result.get("error"),
            )
    except Exception:
        logger.exception(
            "AutoFix chat notification failed: project_id=%s org_id=%s",
            project_id,
            org_id,
        )


def notify_autofix_completed_sync(project_id: int, report: Dict[str, Any]) -> None:
    """Synchronous wrapper for the standalone ``run_autofix.py`` CLI.

    Derives the summary from *report* so callers only need to pass the raw
    engine report without pre-computing the summary themselves.
    """
    summary = build_autofix_summary_from_report(report)
    asyncio.run(notify_autofix_completed(project_id, report, summary))


async def notify_autofix_interactive(
    project_id: int,
    report: Dict[str, Any],
    *,
    run_id: str,
    merge_shas: List[str],
    tier2_finding_ids: List[str],
    base_branch: str = "main",
    tier2_applied: bool = False,
) -> None:
    """Send AutoFix summary with Revert All + optional Tier 2 approval buttons."""
    from project_analysis.workspace import get_project_org_id
    from services.chat_integration_service import ChatIntegrationService
    from tasks.autofix_tasks import revert_expires_at

    org_id: Optional[int] = get_project_org_id(project_id)
    if org_id is None:
        logger.debug("Skipping interactive AutoFix notify: no org_id for project_id=%s", project_id)
        return

    summary = build_autofix_summary_from_report(report)
    td = summary.get("tier_distribution") or {}
    pending_n = len(tier2_finding_ids) if tier2_finding_ids else _count_tier2_pending_human_approval(report)
    pr_urls = list(summary.get("pull_request_urls") or [])
    uf = _load_unified_findings(project_id)
    change_items = collect_autofix_change_items(report, unified_findings=uf)
    tier1_revert_items = collect_tier1_revert_items(report, run_id=run_id, project_id=project_id)

    # v2 interactive tier items
    tier1_items = collect_tier1_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
    tier2_items = collect_tier2_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
    tier3_items = collect_tier3_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)

    project_name = _get_project_name(project_id)

    merged_n = len(merge_shas)
    queued_n = int(report.get("queued_merge_count") or 0)
    body_parts = [f"Processed {summary.get('total_findings', 0)} finding(s)."]
    if merged_n:
        body_parts.append(f"{merged_n} PR(s) squash-merged.")
    if queued_n:
        body_parts.append(f"{queued_n} PR(s) queued — waiting on CI/review to pass.")
    if tier2_applied:
        body_parts.append("Tier 2 fixes applied and merged.")
    elif pending_n:
        body_parts.append(f"{pending_n} Tier 2 finding(s) awaiting approval.")

    revert_action: Dict[str, Any] = {}
    if merge_shas:
        revert_action = {
            "project_id": project_id,
            "run_id": run_id,
            "merge_shas": merge_shas,
            "branch": base_branch,
            "expires_at": revert_expires_at(),
        }

    tier2_approval_action: Dict[str, Any] = {}
    if tier2_finding_ids and not tier2_applied:
        tier2_approval_action = {
            "project_id": project_id,
            "run_id": run_id,
            "finding_ids": tier2_finding_ids,
        }

    from datetime import datetime, timezone

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    await ChatIntegrationService.notify_autofix_run(
        org_id,
        title=f"AutoFix complete \u2014 {project_name}",
        project_id=project_id,
        total_findings=int(summary.get("total_findings") or 0),
        tier_1=int(td.get("TIER_1") or 0),
        tier_2=int(td.get("TIER_2") or 0),
        tier_3=int(td.get("TIER_3") or 0),
        pull_requests_opened=int(summary.get("pull_requests_opened") or 0),
        pull_request_urls=pr_urls,
        tier2_pending_count=pending_n if not tier2_applied else 0,
        body=" ".join(body_parts),
        change_items=change_items,
        revert_action=revert_action,
        tier2_approval_action=tier2_approval_action,
        tier1_revert_items=tier1_revert_items,
        queued_merge_count=queued_n,
        project_name=project_name,
        run_id=run_id,
        generated_at=generated_at,
        status="completed",
        tier1_items=tier1_items,
        tier2_items=tier2_items,
        tier3_items=tier3_items,
    )


def notify_autofix_interactive_sync(
    project_id: int,
    report: Dict[str, Any],
    *,
    run_id: str,
    merge_shas: List[str],
    tier2_finding_ids: List[str],
    base_branch: str = "main",
    tier2_applied: bool = False,
) -> None:
    asyncio.run(
        notify_autofix_interactive(
            project_id,
            report,
            run_id=run_id,
            merge_shas=merge_shas,
            tier2_finding_ids=tier2_finding_ids,
            base_branch=base_branch,
            tier2_applied=tier2_applied,
        )
    )
