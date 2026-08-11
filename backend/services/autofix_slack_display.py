"""Display helpers for AutoFix Slack Block Kit views.

Backward-compatible enrichment and normalization — does not change engine
result JSON contracts.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_SEVERITY_FALLBACK = "not specified in source finding"
_IMPACT_FALLBACK = "not specified in source finding"

_INTERNAL_NO_PATCH_LABELS = {
    "repair_loop_tier3_escalation": "Fix requires manual developer review.",
    "no_deterministic_fix": "Fix requires manual developer review.",
    "no_pattern_match": "Fix requires manual developer review.",
    "ai_assisted_unknown": "Fix requires manual developer review.",
}

_PR_URL_KEYS = (
    "pr_url",
    "pull_request_url",
    "review_pr_url",
    "github_pr_url",
)


def clamp_page(page: int, total: int, page_size: int) -> int:
    """Clamp page index to valid range [0, total_pages - 1]."""
    if total <= 0:
        return 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    return max(0, min(int(page or 0), total_pages - 1))


def extract_pr_url(*sources: Any) -> str:
    """Return the first non-empty PR URL from dicts or nested metadata."""
    for src in sources:
        if not isinstance(src, dict):
            continue
        for key in _PR_URL_KEYS:
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        pr_obj = src.get("pr")
        if isinstance(pr_obj, dict):
            url = pr_obj.get("html_url") or pr_obj.get("url")
            if isinstance(url, str) and url.strip():
                return url.strip()
        nested = src.get("metadata")
        if isinstance(nested, dict):
            url = extract_pr_url(nested)
            if url:
                return url
    return ""


def _norm_path(path: str) -> str:
    return (path or "").replace("\\", "/").strip().lower()


def _finding_file_path(uf: Dict[str, Any]) -> str:
    fp = _norm_path(str(uf.get("file_path") or ""))
    if fp:
        return fp
    locs = uf.get("locations") or []
    if locs and isinstance(locs[0], dict):
        return _norm_path(str(locs[0].get("file") or ""))
    return ""


def _severity_rank(severity: str) -> int:
    return {"critical": 4, "high": 3, "medium": 2, "low": 1}.get(str(severity or "").lower(), 0)


def _pick_best_finding(findings: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not findings:
        return None
    if len(findings) == 1:
        return findings[0]
    return max(findings, key=lambda f: _severity_rank(str(f.get("severity") or "")))


def _findings_for_file_path(fp: str, unified_findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    norm = _norm_path(fp)
    if not norm:
        return []
    return [uf for uf in unified_findings if _finding_file_path(uf) == norm]


def build_finding_indexes(
    unified_findings: Optional[List[Dict[str, Any]]],
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Build lookup indexes: by_id, by_title, by_title+file."""
    by_id: Dict[str, Dict[str, Any]] = {}
    by_title: Dict[str, Dict[str, Any]] = {}
    by_title_file: Dict[str, Dict[str, Any]] = {}
    if not unified_findings:
        return by_id, by_title, by_title_file

    for uf in unified_findings:
        fid = str(uf.get("finding_id") or uf.get("id") or "").strip()
        title_key = str(uf.get("title") or "").strip().lower()[:120]
        fp = _norm_path(str(uf.get("file_path") or ""))
        if not fp:
            locs = uf.get("locations") or []
            if locs and isinstance(locs[0], dict):
                fp = _norm_path(str(locs[0].get("file") or ""))

        if fid and fid not in by_id:
            by_id[fid] = uf
        if title_key and title_key not in by_title:
            by_title[title_key] = uf
        if title_key and fp:
            tf_key = f"{title_key}|{fp}"
            if tf_key not in by_title_file:
                by_title_file[tf_key] = uf
    return by_id, by_title, by_title_file


def match_source_finding(
    *,
    finding_id: str,
    title: str,
    file_path: str,
    meta: Dict[str, Any],
    by_id: Dict[str, Dict[str, Any]],
    by_title: Dict[str, Dict[str, Any]],
    by_title_file: Dict[str, Dict[str, Any]],
    unified_findings: Optional[List[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """Match autofix result to source threat/finding (id first, then title+path)."""
    if not unified_findings:
        return None

    fid = str(finding_id or meta.get("finding_id") or "").strip()
    if fid and fid in by_id:
        return by_id[fid]

    title_key = str(title or "").strip().lower()[:120]
    fp = _norm_path(file_path or str(meta.get("file_path") or ""))
    if title_key and fp:
        hit = by_title_file.get(f"{title_key}|{fp}")
        if hit:
            return hit

    if title_key and title_key in by_title:
        return by_title[title_key]

    prompt = str(meta.get("developer_prompt") or "")
    for uf in unified_findings:
        uf_title = str(uf.get("title") or "").strip()
        if uf_title and title and uf_title.lower().startswith(title.lower()[:40]):
            return uf
        if uf_title and title.lower()[:30] in uf_title.lower():
            return uf
    if "**Title:**" in prompt:
        for uf in unified_findings:
            uf_title = str(uf.get("title") or "").strip()
            if uf_title and uf_title[:40].lower() in prompt.lower():
                return uf

    # Fallback: match by normalized file path (handles pattern_id titles + synthetic finding_ids)
    file_hits = _findings_for_file_path(fp, unified_findings)
    if file_hits:
        best = _pick_best_finding(file_hits)
        if best:
            logger.debug(
                "AutoFix Slack display: matched finding by file_path=%s -> title=%r severity=%s",
                fp,
                (best.get("title") or "")[:80],
                best.get("severity"),
            )
            return best
    return None


def resolve_severity(
    *,
    item: Optional[Dict[str, Any]] = None,
    meta: Optional[Dict[str, Any]] = None,
    source: Optional[Dict[str, Any]] = None,
) -> str:
    """Resolve severity with preference order from task spec."""
    item = item or {}
    meta = meta or {}
    source = source or {}
    finding = item.get("finding") if isinstance(item.get("finding"), dict) else {}

    candidates = [
        item.get("severity"),
        finding.get("severity"),
        meta.get("severity"),
        source.get("severity"),
        source.get("risk_level"),
        source.get("priority"),
        source.get("normalized_severity"),
    ]
    for val in candidates:
        text = str(val or "").strip()
        if text and text.lower() not in ("unknown", "n/a", "none"):
            return text
    return ""


def resolve_impact(
    *,
    item: Optional[Dict[str, Any]] = None,
    meta: Optional[Dict[str, Any]] = None,
    source: Optional[Dict[str, Any]] = None,
) -> str:
    """Resolve impact/description with preference order from task spec."""
    item = item or {}
    meta = meta or {}
    source = source or {}
    finding = item.get("finding") if isinstance(item.get("finding"), dict) else {}

    candidates = [
        item.get("impact"),
        finding.get("impact"),
        meta.get("impact"),
        source.get("impact"),
        source.get("description"),
        source.get("threat_description"),
        source.get("reasoning_summary"),
    ]
    for val in candidates:
        text = str(val or "").strip()
        if text and text.lower() not in ("impact not provided", "n/a", "none"):
            return text
    return ""


def format_severity_display(severity: str) -> str:
    return severity.strip() if severity.strip() else _SEVERITY_FALLBACK


def format_impact_display(impact: str) -> str:
    return impact.strip() if impact.strip() else _IMPACT_FALLBACK


def is_tier1_merged_from_result(
    result: Dict[str, Any],
    meta: Dict[str, Any],
    rollback: Dict[str, Any],
) -> bool:
    """True when a Tier-1 autofix result was merged / auto-merged."""
    merge_status = str(
        meta.get("merge_status") or rollback.get("auto_merge_status") or ""
    ).lower()
    status = str(meta.get("status") or "").lower()
    strategy = str(result.get("strategy") or "").lower()
    final_tier = str(meta.get("final_tier") or "").upper()

    if meta.get("merged") is True or meta.get("auto_merged") is True:
        return True
    if rollback.get("merged") is True:
        return True
    if merge_status in ("merged", "auto_merged", "squash_merged"):
        return True
    if "merged" in status or "auto-merged" in status.replace("_", "-"):
        return True
    if merge_status == "applied" and final_tier == "TIER_1":
        return True
    if strategy in ("tier1_applied", "tier1_merged", "auto_merged") and final_tier == "TIER_1":
        return True
    if final_tier == "TIER_1" and str(result.get("tier") or "").upper() == "TIER_1":
        ci_status = str(meta.get("ci_status") or "").lower()
        if ci_status not in ("pending", "unknown", "") and merge_status not in ("failed", "skipped"):
            if merge_status or meta.get("pr_number") or rollback.get("pr_number"):
                return True
    return False


def _tier1_has_merged_signals(item: Dict[str, Any]) -> bool:
    """Return True when item carries explicit merged/auto-merged signals."""
    if item.get("merged") is True or item.get("auto_merged") is True:
        return True
    merge_status = str(item.get("merge_status") or "").lower()
    status = str(item.get("status") or "").lower()
    if merge_status in ("merged", "auto_merged", "squash_merged"):
        return True
    if merge_status == "applied" and str(item.get("final_tier") or "").upper() == "TIER_1":
        return True
    if "merged" in status or "auto-merged" in status.replace("_", "-"):
        return True
    if status in ("applied", "auto-merged", "auto_merged"):
        return str(item.get("final_tier") or "").upper() != "TIER_1_PENDING_CI"
    return False


def is_tier1_merged_item(item: Dict[str, Any]) -> bool:
    """True when a collected Tier-1 Slack item represents a merged fix."""
    return _tier1_has_merged_signals(item)


def is_tier1_pending_ci_item(item: Dict[str, Any]) -> bool:
    """True when item is genuinely waiting on CI (not already merged)."""
    if _tier1_has_merged_signals(item):
        return False
    final_tier = str(item.get("final_tier") or "").upper()
    status = str(item.get("status") or "").lower()
    ci_status = str(item.get("ci_status") or "").lower()
    return (
        final_tier == "TIER_1_PENDING_CI"
        or status == "ci pending"
        or (ci_status in ("pending", "unknown") and final_tier != "TIER_1")
    )


def tier1_status_display(item: Dict[str, Any]) -> Tuple[str, str]:
    """Return (icon, status_text) for a Tier-1 detail card."""
    if is_tier1_merged_item(item):
        if item.get("auto_merged") or str(item.get("status") or "").lower() in (
            "auto-merged",
            "auto_merged",
            "applied",
        ):
            return ":white_check_mark:", "auto-merged"
        return ":white_check_mark:", "merged"
    if is_tier1_pending_ci_item(item):
        return ":hourglass_flowing_sand:", "CI pending — awaiting checks"

    status = str(item.get("status") or "")
    ci_status = str(item.get("ci_status") or "")
    if status == "CI failed" or ci_status == "fail":
        return ":x:", "CI failed — downgraded to Tier-2"
    if status:
        return ":hourglass:", status
    return ":hourglass:", "in progress"


def count_tier1_merged(items: List[Dict[str, Any]], *, tier1_count: int = 0) -> int:
    """Count merged Tier-1 items for the summary PRs Merged metric."""
    merged = sum(1 for item in items if is_tier1_merged_item(item))
    if merged:
        return merged
    non_pending = sum(1 for item in items if not is_tier1_pending_ci_item(item))
    if non_pending:
        return non_pending
    if tier1_count and items:
        return min(tier1_count, len(items))
    return 0


def friendly_no_patch_reason(raw: str) -> str:
    """Map internal escalation codes to user-facing text."""
    text = str(raw or "").strip()
    if not text:
        return "Fix requires manual developer review."
    for code, label in _INTERNAL_NO_PATCH_LABELS.items():
        if code in text:
            return label
    if text.startswith("repair_loop_") or "patch_agent_exception" in text:
        return "Fix requires manual developer review."
    return text


def extract_technical_note(raw_prompt: str, raw_reason: str) -> str:
    """Pull internal exception text out of prompts for optional technical note."""
    notes: list[str] = []
    if "patch_agent_exception" in raw_reason or "RuntimeError" in raw_reason:
        notes.append(raw_reason.strip())
    if "Reason:" in raw_prompt and "patch_agent_exception" in raw_prompt:
        part = raw_prompt.split("Reason:", 1)[-1].strip()
        if part:
            notes.append(part[:300])
    return notes[0] if notes else ""


def build_display_developer_prompt(
    *,
    title: str,
    file_path: str,
    severity: str,
    impact: str,
) -> str:
    """Multi-line developer prompt for Slack display and copy."""
    sev = format_severity_display(severity) if severity else _SEVERITY_FALLBACK
    imp = format_impact_display(impact) if impact else _IMPACT_FALLBACK
    return (
        "Use MCP to inspect the repository context.\n"
        f"Fix the security finding: {title}\n"
        f"File: {file_path}\n"
        f"Severity: {sev}\n"
        f"Impact: {imp}\n"
        "\n"
        "Requirements:\n"
        "- Make the smallest safe code change.\n"
        "- Preserve existing behavior.\n"
        "- Add or update tests if needed.\n"
        "- Do not remove auth/security checks."
    )


def format_pr_link(pr_url: str, pr_number: Any) -> Optional[str]:
    """Slack mrkdwn PR link, or None when no URL (never 'No PR link')."""
    if pr_url and pr_number:
        return f"<{pr_url}|PR #{pr_number}>"
    if pr_url:
        return f"<{pr_url}|View PR>"
    if pr_number:
        return f"PR #{pr_number}"
    return None


def log_unresolved_finding_fields(
    *,
    finding_id: str,
    title: str,
    tier: str,
    missing: List[str],
) -> None:
    if missing:
        logger.debug(
            "AutoFix Slack display: unresolved %s for finding_id=%s title=%r tier=%s",
            ",".join(missing),
            finding_id,
            title[:80],
            tier,
        )


def copy_prompt_button_value(prompt: str, finding_id: str = "") -> str:
    """Serialize copy-button payload (Slack value max ~2000 chars)."""
    payload = {"prompt": (prompt or "")[:1900], "finding_id": finding_id}
    return json.dumps(payload, separators=(",", ":"))
