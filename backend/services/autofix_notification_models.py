"""Provider-agnostic notification payload models for AutoFix.

These models are the clean, structured data contract between the AutoFix
engine (project_analysis layer) and chat plugins (Slack, Teams, etc.).

They replace / augment the ad-hoc dict shapes that were previously built in
``autofix_chat_notify.py`` with typed, validated, forward-compatible
dataclasses that carry all the information needed for rich interactive
notifications (tier-grouped dropdowns, per-finding action buttons, revert
links, etc.).

No Slack-specific imports here.  The Slack plugin reads these models and
renders them into Block Kit structures.

Builder functions
-----------------
``build_notification_payload(autofix_report) -> AutoFixNotificationPayload``
    Assembles a fully typed payload from a raw AutoFix engine report dict.

``build_notification_item(result_dict) -> AutoFixNotificationItem``
    Assembles a single per-finding item from a raw AutoFixResult.to_dict()
    output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Per-finding item
# ---------------------------------------------------------------------------


@dataclass
class AutoFixNotificationItem:
    """Rich per-finding data row for interactive Slack notifications.

    All fields have safe defaults so callers that do not have all information
    can still construct a valid item.
    """

    finding_id: str
    title: str
    cwe: str = ""
    severity: str = ""
    file_path: str = ""
    tier: str = ""  # "TIER_1" | "TIER_2" | "TIER_3"
    tier_reason: str = ""
    patch_source: str = ""  # "deterministic" | "bounded_llm" | "hybrid_llm" | "advisory"
    patch_method: str = ""  # "ast" | "ast_plus_regex" | "regex_fallback" | "bounded_llm" | …
    patch_summary: str = ""  # Short human-readable description of the change
    changed_lines: int = 0
    validation_summary: str = ""  # "passed" | "failed" | "partial"
    simulation_summary: str = ""  # "passed" | "failed" | "not_run"
    pr_url: str = ""
    pr_number: int | None = None
    merge_status: str = ""  # "auto_merged" | "pending_review" | "open" | ""
    merge_commit_sha: str = ""
    branch: str = ""
    # Action eligibility flags (set by the notification builder)
    can_revert: bool = False
    can_review: bool = False
    can_merge_after_review: bool = False
    # Tier-3: developer prompt (must include "use MCP" per spec)
    developer_prompt: str = ""
    # Raw metadata pass-through for plugin-specific rendering
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "title": self.title,
            "cwe": self.cwe,
            "severity": self.severity,
            "file_path": self.file_path,
            "tier": self.tier,
            "tier_reason": self.tier_reason,
            "patch_source": self.patch_source,
            "patch_method": self.patch_method,
            "patch_summary": self.patch_summary,
            "changed_lines": self.changed_lines,
            "validation_summary": self.validation_summary,
            "simulation_summary": self.simulation_summary,
            "pr_url": self.pr_url,
            "pr_number": self.pr_number,
            "merge_status": self.merge_status,
            "merge_commit_sha": self.merge_commit_sha,
            "branch": self.branch,
            "can_revert": self.can_revert,
            "can_review": self.can_review,
            "can_merge_after_review": self.can_merge_after_review,
            "developer_prompt": self.developer_prompt,
        }


# ---------------------------------------------------------------------------
# Tier groups
# ---------------------------------------------------------------------------


@dataclass
class TierGroup:
    """A group of items at the same tier level."""

    tier: str  # "TIER_1" | "TIER_2" | "TIER_3"
    count: int = 0
    items: list[AutoFixNotificationItem] = field(default_factory=list)
    label: str = ""  # Human-readable label for dropdown

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "count": self.count,
            "label": self.label,
            "items": [i.to_dict() for i in self.items],
        }


@dataclass
class TierGroups:
    tier1: TierGroup = field(default_factory=lambda: TierGroup("TIER_1", label="Tier 1 — Auto-merged"))
    tier2: TierGroup = field(default_factory=lambda: TierGroup("TIER_2", label="Tier 2 — Review needed"))
    tier3: TierGroup = field(default_factory=lambda: TierGroup("TIER_3", label="Tier 3 — Advisory"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier1": self.tier1.to_dict(),
            "tier2": self.tier2.to_dict(),
            "tier3": self.tier3.to_dict(),
        }


# ---------------------------------------------------------------------------
# Top-level payload
# ---------------------------------------------------------------------------


@dataclass
class AutoFixSummary:
    total_findings: int = 0
    tier1_count: int = 0
    tier2_count: int = 0
    tier3_count: int = 0
    applied_fixes: int = 0
    pull_requests_opened: int = 0
    pull_requests_merged: int = 0
    pull_request_urls: list[str] = field(default_factory=list)
    risk_level: str = ""  # "low" | "medium" | "high" | "critical"

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_findings": self.total_findings,
            "tier1_count": self.tier1_count,
            "tier2_count": self.tier2_count,
            "tier3_count": self.tier3_count,
            "applied_fixes": self.applied_fixes,
            "pull_requests_opened": self.pull_requests_opened,
            "pull_requests_merged": self.pull_requests_merged,
            "pull_request_urls": self.pull_request_urls,
            "risk_level": self.risk_level,
        }


@dataclass
class AutoFixNotificationPayload:
    """Complete, provider-agnostic payload for an AutoFix completion notification.

    Passed to ``ChatPlugin.send_autofix_notification()`` which renders it
    into provider-specific blocks (Slack Block Kit, Teams Adaptive Cards, etc.).
    """

    run_id: str
    project_id: int
    repo_name: str
    base_branch: str
    status: str  # "completed" | "failed" | "partial"
    summary: AutoFixSummary
    tier_groups: TierGroups
    # Supported action types available in this run (plugin uses to build buttons)
    supported_actions: list[str] = field(default_factory=list)
    audit_context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "project_id": self.project_id,
            "repo_name": self.repo_name,
            "base_branch": self.base_branch,
            "status": self.status,
            "summary": self.summary.to_dict(),
            "tier_groups": self.tier_groups.to_dict(),
            "supported_actions": self.supported_actions,
            "audit_context": self.audit_context,
        }


# ---------------------------------------------------------------------------
# Builder helpers
# ---------------------------------------------------------------------------

_TITLE_MAX = 100
_TIER3_DEV_PROMPT_TEMPLATE = (
    "Manual remediation required. Use MCP to inspect the codebase, "
    "apply the recommended fix, run existing tests, and open a PR. "
    "Suggested fix: {patch_summary}"
)


def build_notification_item(result_dict: dict[str, Any]) -> AutoFixNotificationItem:
    """Build an AutoFixNotificationItem from a raw AutoFixResult.to_dict() output."""
    meta = result_dict.get("metadata") or {}
    tier = str(result_dict.get("tier") or "").upper()
    finding_id = str(result_dict.get("finding_id") or "")
    pattern_id = str(result_dict.get("pattern_id") or "")

    # Title: from metadata.title, finding title, or pattern_id
    title = str(
        meta.get("title")
        or meta.get("finding_title")
        or result_dict.get("title")
        or pattern_id
        or finding_id
        or "Unknown finding"
    )[:_TITLE_MAX]

    # Patch details
    diff_stats = str(meta.get("diff_stats") or "")
    changed_lines = int(meta.get("changed_lines") or _count_diff_lines(str(result_dict.get("patch") or "")))

    # Validation and simulation summaries
    vr = result_dict.get("validation_results") or {}
    val_summary = "passed" if vr.get("syntax") == "pass" and vr.get("static") == "pass" else "failed"
    sim_meta = meta.get("simulation_result") or {}
    sim_summary = "not_run"
    if sim_meta:
        sim_summary = "passed" if sim_meta.get("simulation_passed") else "failed"

    # PR info
    pr_url = str(meta.get("pr_url") or "")
    pr_number = meta.get("pr_number")
    if pr_number is not None:
        try:
            pr_number = int(pr_number)
        except (TypeError, ValueError):
            pr_number = None

    merge_status = str(meta.get("apply_status") or meta.get("merge_status") or "")
    # can_revert is true only for Tier-1 findings that were actually auto-merged
    # and have a stored merge commit SHA — never for Tier-2/3.
    rollback = meta.get("autofix_rollback") or {}
    _tier1_merged = (
        tier == "TIER_1"
        and merge_status in ("merged", "auto_merged", "applied_merged")
        and bool(meta.get("merge_sha") or rollback.get("merge_commit_sha") or meta.get("merged"))
    )
    _revert_not_done = str(rollback.get("revert_status") or "available") not in ("reverted",)
    can_revert = _tier1_merged and _revert_not_done
    can_review = bool(pr_url and tier == "TIER_2")
    can_merge_after_review = bool(can_review and meta.get("simulation_passed") is not False)

    # Tier-3 developer prompt
    dev_prompt = ""
    if tier == "TIER_3":
        dev_prompt_raw = str(meta.get("developer_prompt") or meta.get("tier3_developer_prompt") or "")
        if dev_prompt_raw:
            dev_prompt = dev_prompt_raw
        else:
            patch_summary = str(
                meta.get("autofix_suggestion")
                or meta.get("fix_summary")
                or "Review the finding and apply a targeted fix."
            )
            dev_prompt = _TIER3_DEV_PROMPT_TEMPLATE.format(patch_summary=patch_summary[:200])

    # Determine tier reason from tier_reason list or metadata
    tier_reason_list = result_dict.get("tier_reason") or []
    tier_reason = ", ".join(str(r) for r in tier_reason_list[:3]) if tier_reason_list else ""

    return AutoFixNotificationItem(
        finding_id=finding_id,
        title=title,
        cwe=str(meta.get("cwe") or result_dict.get("cwe") or ""),
        severity=str(meta.get("severity") or result_dict.get("severity") or ""),
        file_path=str(meta.get("file_path") or ""),
        tier=tier,
        tier_reason=tier_reason,
        patch_source=str(meta.get("patch_source") or ""),
        patch_method=str(meta.get("patch_method") or ""),
        patch_summary=str(meta.get("ai_explanation") or meta.get("change_summary") or diff_stats or ""),
        changed_lines=changed_lines,
        validation_summary=val_summary,
        simulation_summary=sim_summary,
        pr_url=pr_url,
        pr_number=pr_number,
        merge_status=merge_status,
        merge_commit_sha=str(
            meta.get("merge_sha") or meta.get("merge_commit_sha") or rollback.get("merge_commit_sha") or ""
        ),
        branch=str(meta.get("branch") or rollback.get("head_branch") or ""),
        can_revert=can_revert,
        can_review=can_review,
        can_merge_after_review=can_merge_after_review,
        developer_prompt=dev_prompt,
        raw_metadata=dict(meta),
    )


def build_notification_payload(
    autofix_report: dict[str, Any],
    *,
    run_id: str = "",
    repo_name: str = "",
    base_branch: str = "",
) -> AutoFixNotificationPayload:
    """Assemble an AutoFixNotificationPayload from a raw engine report dict."""
    project_id = int(autofix_report.get("project_id") or 0)
    all_results: list[dict[str, Any]] = list(autofix_report.get("autofix_results") or [])

    # Build per-finding items
    items = [build_notification_item(r) for r in all_results]

    # Tier groups
    tier_groups = TierGroups()
    pr_urls: list[str] = []
    merged_count = 0

    for item in items:
        if item.tier == "TIER_1":
            tier_groups.tier1.items.append(item)
            tier_groups.tier1.count += 1
        elif item.tier == "TIER_2":
            tier_groups.tier2.items.append(item)
            tier_groups.tier2.count += 1
        else:
            tier_groups.tier3.items.append(item)
            tier_groups.tier3.count += 1
        if item.pr_url:
            pr_urls.append(item.pr_url)
        if item.merge_status in ("auto_merged", "applied_merged"):
            merged_count += 1

    # Summary
    applied = sum(1 for i in items if str(i.merge_status) in ("auto_merged", "applied_merged", "open"))
    summary = AutoFixSummary(
        total_findings=int(autofix_report.get("total_findings") or len(items)),
        tier1_count=tier_groups.tier1.count,
        tier2_count=tier_groups.tier2.count,
        tier3_count=tier_groups.tier3.count,
        applied_fixes=applied,
        pull_requests_opened=len(set(pr_urls)),
        pull_requests_merged=merged_count,
        pull_request_urls=list(dict.fromkeys(pr_urls)),  # deduplicated, order-preserved
        risk_level=_compute_risk_level(items),
    )

    # Supported actions
    actions: list[str] = []
    if any(i.can_revert for i in items):
        actions.append("revert_finding")
        actions.append("revert_all")
    if any(i.can_review for i in items):
        actions.append("review_finding")
        actions.append("approve_merge_finding")
        actions.append("apply_all_tier2")
    if any(i.tier == "TIER_3" for i in items):
        actions.append("view_recommendation")

    return AutoFixNotificationPayload(
        run_id=run_id or str(autofix_report.get("run_id") or ""),
        project_id=project_id,
        repo_name=repo_name or str(autofix_report.get("repo_name") or ""),
        base_branch=base_branch or str(autofix_report.get("base_branch") or ""),
        status=str(autofix_report.get("status") or "completed"),
        summary=summary,
        tier_groups=tier_groups,
        supported_actions=actions,
        audit_context={
            "total_findings": summary.total_findings,
            "tier_distribution": {
                "TIER_1": summary.tier1_count,
                "TIER_2": summary.tier2_count,
                "TIER_3": summary.tier3_count,
            },
        },
    )


def _count_diff_lines(patch: str) -> int:
    if not patch:
        return 0
    count = 0
    for ln in patch.splitlines():
        if ln.startswith(("---", "+++", "@@", "\\")):
            continue
        if ln.startswith(("+", "-")):
            count += 1
    return count


def _compute_risk_level(items: list[AutoFixNotificationItem]) -> str:
    severities = {i.severity.upper() for i in items}
    if "CRITICAL" in severities:
        return "critical"
    if "HIGH" in severities:
        return "high"
    if "MEDIUM" in severities:
        return "medium"
    return "low"
