"""Executive intelligence layer for governance dashboards.

This module is the source of truth for the new ``/v1/metrics/governance/*``
endpoints (AI Trust Score, agent rollback rate, risk heatmap, policy
violation trend, deployment outcomes, per-change verification). It pulls
from three input streams:

* **Postgres** — :class:`PRAnalysisRun`, :class:`AgentTrace`,
  :class:`VerificationAdvisory` (this repository's own bookkeeping).
* **Brain bridge helpers** — ``compliance_coverage``,
  ``fetch_agent_actions``, ``fetch_change_timeline``.
* **Per-org GovernanceConfig** — verifier blocking flag + threshold,
  used to interpret advisory rows.

Every public function returns plain dicts so the route layer can wrap
them in the existing ``{enabled, awaiting_data}`` envelope without any
extra translation.

The math is documented inline next to each compute function so an auditor
can follow exactly how a number reached the dashboard. Numerical formulas
are deterministic — there is no ML inference here.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database.models.governance_models import (
    AgentTrace,
    HookVerdict,
    VerificationAdvisory,
    VerificationAdvisoryVerdict,
)
from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# Helpers shared across compute functions
# ──────────────────────────────────────────────────────────────────────


def _period_window(period_days: int) -> tuple[datetime, datetime]:
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=max(1, period_days))
    return start, end


def _coverage_pct(coverage_payload: Optional[dict[str, Any]]) -> float:
    if not coverage_payload:
        return 0.0
    pct = coverage_payload.get("overall_coverage_pct")
    try:
        return float(pct) if pct is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _gap_density(coverage_payload: Optional[dict[str, Any]]) -> float:
    """Open-gap rate (0..1). 1 = every control has a gap; 0 = none."""
    if not coverage_payload:
        return 0.0
    gaps = int(coverage_payload.get("gap_count") or 0)
    total = int(coverage_payload.get("total_controls") or 0)
    if total <= 0:
        return 0.0
    return min(1.0, gaps / float(total))


# ──────────────────────────────────────────────────────────────────────
# 1. AI Trust Score
# ──────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TrustScoreInputs:
    coverage_pct: float
    oversight_rate: float  # 0..1
    verify_pass_rate: float  # 0..1
    rollback_rate: float  # 0..1
    total_ai_prs: int = 0


def compute_ai_trust_score(
    *,
    db: Session,
    org_id: int,
    period_days: int = 30,
    coverage_payload: Optional[dict[str, Any]] = None,
    agent_actions_payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """AI Trust Score — composite of compliance coverage, human oversight,
    advisory pass rate, and inverse rollback rate.

    Formula::

        score = round(
            0.30 * coverage_pct
          + 0.30 * oversight_rate * 100
          + 0.25 * verify_pass_rate * 100
          + 0.15 * (100 - rollback_rate * 100)
        )

    Each input is computed independently below so the response can show
    the drivers, not just the number.
    """
    start, end = _period_window(period_days)

    coverage_pct = _coverage_pct(coverage_payload)
    oversight_rate = _oversight_rate_from_brain(agent_actions_payload)
    verify_pass_rate, total_advisories = _verify_pass_rate(
        db, org_id, start, end
    )
    rollback_rate, total_ai_prs = _rollback_rate(db, org_id, start, end)

    components = TrustScoreInputs(
        coverage_pct=coverage_pct,
        oversight_rate=oversight_rate,
        verify_pass_rate=verify_pass_rate,
        rollback_rate=rollback_rate,
        total_ai_prs=total_ai_prs,
    )
    score = round(
        0.30 * components.coverage_pct
        + 0.30 * components.oversight_rate * 100.0
        + 0.25 * components.verify_pass_rate * 100.0
        + 0.15 * (100.0 - components.rollback_rate * 100.0)
    )
    score = max(0, min(100, int(score)))

    has_inputs = (
        bool(coverage_payload)
        or bool(agent_actions_payload)
        or total_advisories > 0
        or total_ai_prs > 0
    )
    return {
        "score": score,
        "grade": _grade(score),
        "period_days": period_days,
        "components": {
            "coverage_pct": round(components.coverage_pct, 2),
            "oversight_rate": round(components.oversight_rate, 4),
            "verify_pass_rate": round(components.verify_pass_rate, 4),
            "rollback_rate": round(components.rollback_rate, 4),
        },
        "weights": {
            "coverage_pct": 0.30,
            "oversight_rate": 0.30,
            "verify_pass_rate": 0.25,
            "rollback_rate": 0.15,
        },
        "totals": {
            "advisories": total_advisories,
            "ai_authored_prs": total_ai_prs,
        },
        "awaiting_data": not has_inputs,
    }


def _grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _oversight_rate_from_brain(payload: Optional[dict[str, Any]]) -> float:
    """Fraction (0..1) of recent AI-authored changes that had a human review."""
    if not payload:
        return 0.0
    items: Iterable[dict[str, Any]] = payload.get("items") or []
    total = 0
    reviewed = 0
    for item in items:
        total += 1
        if not isinstance(item, dict):
            continue
        if int(item.get("human_review_count") or 0) > 0:
            reviewed += 1
        elif (item.get("provenance") or {}).get("human_verdict"):
            reviewed += 1
    if total == 0:
        return 0.0
    return reviewed / float(total)


def _verify_pass_rate(
    db: Session,
    org_id: int,
    start: datetime,
    end: datetime,
) -> tuple[float, int]:
    """Fraction (0..1) of advisory rows that came back PASS in the period."""
    rows = (
        db.query(VerificationAdvisory.verdict, func.count(VerificationAdvisory.id))
        .filter(
            VerificationAdvisory.org_id == org_id,
            VerificationAdvisory.created_at >= start,
            VerificationAdvisory.created_at <= end,
        )
        .group_by(VerificationAdvisory.verdict)
        .all()
    )
    total = 0
    passed = 0
    for verdict, count in rows:
        total += int(count or 0)
        if verdict == VerificationAdvisoryVerdict.PASS.value:
            passed += int(count or 0)
    if total == 0:
        return 0.0, 0
    return passed / float(total), total


def _rollback_rate(
    db: Session,
    org_id: int,
    start: datetime,
    end: datetime,
) -> tuple[float, int]:
    """rollback_rate = (reverted_or_closed_without_merge) / total_ai_prs."""
    runs = (
        db.query(PRAnalysisRun)
        .join(
            __pr_org_join(),
            __pr_org_join().c.id == PRAnalysisRun.project_id,
        )
        .filter(
            __pr_org_join().c.org_id == org_id,
            PRAnalysisRun.created_at >= start,
            PRAnalysisRun.created_at <= end,
        )
        .all()
    )
    total = len(runs)
    if total == 0:
        return 0.0, 0
    bad_outcomes = 0
    for run in runs:
        if run.was_reverted:
            bad_outcomes += 1
            continue
        if run.status == PRAnalysisRunStatus.DISCARDED.value:
            bad_outcomes += 1
    return bad_outcomes / float(total), total


def __pr_org_join():  # pragma: no cover - tiny utility
    """Local lazy import of Project so the metrics module imports cheaply."""
    from database.models.project_models import Project

    return Project.__table__


# ──────────────────────────────────────────────────────────────────────
# 2. Agent rollback rate (per agent breakdown)
# ──────────────────────────────────────────────────────────────────────


def compute_agent_rollback_rate(
    *,
    db: Session,
    org_id: int,
    period_days: int = 30,
    agent_actions_payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Per-agent revert / closed-without-merge rate over the period.

    rollback_rate(agent) = revert_count(agent) / authored_count(agent)
    """
    start, end = _period_window(period_days)

    # 1) Tally PR runs per agent via AgentTrace authored_by attribution.
    authored = defaultdict(int)
    for trace in (
        db.query(AgentTrace.agent_name, func.count(AgentTrace.id))
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at >= start,
            AgentTrace.created_at <= end,
            AgentTrace.agent_name.isnot(None),
        )
        .group_by(AgentTrace.agent_name)
        .all()
    ):
        authored[trace[0]] = int(trace[1] or 0)

    # 2) Tally rollbacks per PR run (PRAnalysisRun.was_reverted) and project to
    #    the agent that had the most traces on the source_branch.
    reverts_per_agent: defaultdict[str, int] = defaultdict(int)
    runs = (
        db.query(PRAnalysisRun)
        .join(__pr_org_join(), __pr_org_join().c.id == PRAnalysisRun.project_id)
        .filter(
            __pr_org_join().c.org_id == org_id,
            PRAnalysisRun.created_at >= start,
            PRAnalysisRun.created_at <= end,
            or_(
                PRAnalysisRun.was_reverted.is_(True),
                PRAnalysisRun.status == PRAnalysisRunStatus.DISCARDED.value,
            ),
        )
        .all()
    )
    for run in runs:
        if not run.source_branch:
            continue
        # The agent that touched that source_branch the most "owns" the rollback.
        owner = (
            db.query(AgentTrace.agent_name, func.count(AgentTrace.id))
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.branch_name == run.source_branch,
                AgentTrace.agent_name.isnot(None),
            )
            .group_by(AgentTrace.agent_name)
            .order_by(func.count(AgentTrace.id).desc())
            .first()
        )
        if owner and owner[0]:
            reverts_per_agent[owner[0]] += 1

    # 3) Build per-agent rows; use Brain's agent_actions list as the canonical
    #    set of agents so the UI can show agents that were active even if no
    #    trace rows tagged them by name.
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, authored_count in authored.items():
        revert_count = reverts_per_agent.get(name, 0)
        items.append(
            {
                "agent_id": name,
                "authored_count": authored_count,
                "revert_count": revert_count,
                "rollback_rate": (
                    revert_count / float(authored_count)
                    if authored_count
                    else 0.0
                ),
            }
        )
        seen.add(name)

    # Backfill agents that appear in Brain's report but not in agent_traces.
    if agent_actions_payload:
        for raw in agent_actions_payload.get("items") or []:
            for agent in (raw.get("agents") or []):
                aid = agent.get("agent_id") or agent.get("kind")
                if aid and aid not in seen:
                    items.append(
                        {
                            "agent_id": aid,
                            "authored_count": 0,
                            "revert_count": 0,
                            "rollback_rate": 0.0,
                        }
                    )
                    seen.add(aid)

    items.sort(key=lambda i: (-i["rollback_rate"], -i["authored_count"]))
    awaiting = not items
    return {
        "period_days": period_days,
        "items": items,
        "awaiting_data": awaiting,
    }


# ──────────────────────────────────────────────────────────────────────
# 3. Risk heatmap
# ──────────────────────────────────────────────────────────────────────


def compute_risk_heatmap(
    *,
    db: Session,
    org_id: int,
    period_days: int = 30,
    coverage_payload: Optional[dict[str, Any]] = None,
    agent_actions_payload: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Repo × agent risk grid.

    cell_value = round(
        0.5 * gap_density
      + 0.3 * (1 - oversight_rate)
      + 0.2 * rollback_rate
    ) * 100

    The compliance coverage payload supplies ``gap_density`` per repo when
    Brain provides ``provenance_atoms.repo_id``; otherwise gaps are
    attributed to the synthetic ``"Other"`` repo.
    """
    start, end = _period_window(period_days)

    repo_gap_density = _project_gap_density_per_repo(coverage_payload)
    oversight_per_repo = _oversight_rate_per_repo(agent_actions_payload)
    rollback_per_repo = _rollback_rate_per_repo(db, org_id, start, end)
    agents_per_repo = _agents_per_repo(agent_actions_payload, db, org_id, start, end)

    repos = sorted(
        set(repo_gap_density.keys())
        | set(oversight_per_repo.keys())
        | set(rollback_per_repo.keys())
        | set(agents_per_repo.keys())
    )

    cells: list[dict[str, Any]] = []
    agent_set: set[str] = set()
    for repo in repos:
        gap = repo_gap_density.get(repo, 0.0)
        oversight = oversight_per_repo.get(repo, 0.0)
        rollback = rollback_per_repo.get(repo, 0.0)
        agents = agents_per_repo.get(repo, set())
        for agent in agents:
            agent_set.add(agent)
            cell_value = int(
                round((0.5 * gap + 0.3 * (1.0 - oversight) + 0.2 * rollback) * 100)
            )
            cells.append(
                {
                    "repo": repo,
                    "agent": agent,
                    "value": max(0, min(100, cell_value)),
                    "gap_density": round(gap, 4),
                    "oversight_rate": round(oversight, 4),
                    "rollback_rate": round(rollback, 4),
                }
            )

    awaiting = not cells
    return {
        "period_days": period_days,
        "repos": repos,
        "agents": sorted(agent_set),
        "cells": cells,
        "awaiting_data": awaiting,
    }


def _project_gap_density_per_repo(
    coverage_payload: Optional[dict[str, Any]],
) -> dict[str, float]:
    """Project Brain coverage gaps onto repos. Falls back to ``"Other"``."""
    if not coverage_payload:
        return {}
    controls = coverage_payload.get("controls") or []
    # Tally [gap_count_for_repo, control_count_seen] per repo.
    repo_stats: dict[str, list[int]] = {}
    for control in controls:
        gaps = control.get("gaps") or []
        if not gaps:
            repo_stats.setdefault("Other", [0, 0])[1] += 1
            continue
        attributed_repos: set[str] = set()
        for gap in gaps:
            if isinstance(gap, dict):
                repo = gap.get("repo_name") or gap.get("repo") or "Other"
            else:
                repo = "Other"
            repo_stats.setdefault(repo, [0, 0])[0] += 1
            attributed_repos.add(repo)
        for repo in attributed_repos:
            repo_stats[repo][1] += 1
    return {
        repo: (vals[0] / float(vals[1])) if vals[1] else 0.0
        for repo, vals in repo_stats.items()
    }


def _oversight_rate_per_repo(
    agent_actions_payload: Optional[dict[str, Any]],
) -> dict[str, float]:
    if not agent_actions_payload:
        return {}
    repo_counts: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    for raw in agent_actions_payload.get("items") or []:
        repo = raw.get("repo_name") or raw.get("repo") or "Other"
        repo_counts[repo][1] += 1
        if int(raw.get("human_review_count") or 0) > 0:
            repo_counts[repo][0] += 1
    return {
        repo: (vals[0] / float(vals[1])) if vals[1] else 0.0
        for repo, vals in repo_counts.items()
    }


def _rollback_rate_per_repo(
    db: Session, org_id: int, start: datetime, end: datetime
) -> dict[str, float]:
    rows = (
        db.query(PRAnalysisRun)
        .join(__pr_org_join(), __pr_org_join().c.id == PRAnalysisRun.project_id)
        .filter(
            __pr_org_join().c.org_id == org_id,
            PRAnalysisRun.created_at >= start,
            PRAnalysisRun.created_at <= end,
        )
        .all()
    )
    repo_counts: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    for run in rows:
        repo = run.repo_full_name or "Other"
        repo_counts[repo][1] += 1
        if run.was_reverted or run.status == PRAnalysisRunStatus.DISCARDED.value:
            repo_counts[repo][0] += 1
    return {
        repo: (vals[0] / float(vals[1])) if vals[1] else 0.0
        for repo, vals in repo_counts.items()
    }


def _agents_per_repo(
    agent_actions_payload: Optional[dict[str, Any]],
    db: Session,
    org_id: int,
    start: datetime,
    end: datetime,
) -> dict[str, set[str]]:
    out: defaultdict[str, set[str]] = defaultdict(set)
    if agent_actions_payload:
        for raw in agent_actions_payload.get("items") or []:
            repo = raw.get("repo_name") or raw.get("repo") or "Other"
            for agent in (raw.get("agents") or []):
                aid = agent.get("agent_id") or agent.get("kind")
                if aid:
                    out[repo].add(str(aid))
    # Fallback: agents from agent_traces that have a repo_name.
    rows = (
        db.query(AgentTrace.repo_name, AgentTrace.agent_name)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at >= start,
            AgentTrace.created_at <= end,
            AgentTrace.repo_name.isnot(None),
            AgentTrace.agent_name.isnot(None),
        )
        .all()
    )
    for repo_name, agent_name in rows:
        out[repo_name or "Other"].add(agent_name)
    return out


# ──────────────────────────────────────────────────────────────────────
# 4. Policy violations trend
# ──────────────────────────────────────────────────────────────────────


def compute_policy_violations_trend(
    *,
    db: Session,
    org_id: int,
    period_days: int = 30,
) -> dict[str, Any]:
    """Daily count of AgentTrace rows with verdict in {block, warn}."""
    start, end = _period_window(period_days)
    rows = (
        db.query(
            func.date_trunc("day", AgentTrace.created_at).label("day"),
            AgentTrace.verdict,
            func.count(AgentTrace.id),
        )
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at >= start,
            AgentTrace.created_at <= end,
            AgentTrace.verdict.in_(
                [HookVerdict.BLOCK.value, HookVerdict.WARN.value]
            ),
        )
        .group_by("day", AgentTrace.verdict)
        .order_by("day")
        .all()
    )
    by_day: defaultdict[str, dict[str, int]] = defaultdict(
        lambda: {"block": 0, "warn": 0}
    )
    for day, verdict, count in rows:
        if not day:
            continue
        key = day.date().isoformat()
        by_day[key][verdict] = int(count or 0)
    series = [
        {"day": day, "block": entry["block"], "warn": entry["warn"]}
        for day, entry in sorted(by_day.items())
    ]
    awaiting = not series
    return {
        "period_days": period_days,
        "series": series,
        "totals": {
            "block": sum(s["block"] for s in series),
            "warn": sum(s["warn"] for s in series),
        },
        "awaiting_data": awaiting,
    }


# ──────────────────────────────────────────────────────────────────────
# 5. Deployment outcomes
# ──────────────────────────────────────────────────────────────────────


def compute_deployment_outcomes(
    *,
    db: Session,
    org_id: int,
    period_days: int = 30,
    limit: int = 25,
    fetch_change_timeline=None,
    fetch_deploy_atoms=None,
) -> dict[str, Any]:
    """Recent deployments + outcomes for AI-authored changes.

    Phase 2D (plan §4.2 #4): when Brain has ingested ``DeployAtom`` /
    ``RollbackAtom`` rows the function returns those *first* (richer
    metadata: environment, version, rollback link, durable atom_id).
    Falls back to merged :class:`PRAnalysisRun` rows when Brain has no
    DeployAtoms yet so the dashboard can still surface "merged → live →
    no rollback" timelines without depending on Brain ingestion of CD
    events. Behind the existing ``governance intelligence`` flag (the
    caller checks ``_governance_intelligence_disabled()`` before
    invoking this function).
    """
    # 1) DeployAtom path — preferred when available.
    if fetch_deploy_atoms is None:
        try:
            from services.brain_bridge import fetch_deploy_atoms as _fda
            fetch_deploy_atoms = _fda
        except Exception:  # pragma: no cover - bridge optional
            fetch_deploy_atoms = None
    if fetch_deploy_atoms is not None:
        atoms = _safe_fetch_deploy_atoms(
            fetch_deploy_atoms=fetch_deploy_atoms,
            org_id=org_id,
            period_days=period_days,
            limit=limit,
        )
        if atoms:
            items = _project_deploy_atoms(atoms)
            return {
                "period_days": period_days,
                "items": items,
                "awaiting_data": not items,
                "source": "brain_deploy_atoms",
            }

    # 2) PRAnalysisRun fallback.
    start, end = _period_window(period_days)
    runs = (
        db.query(PRAnalysisRun)
        .join(__pr_org_join(), __pr_org_join().c.id == PRAnalysisRun.project_id)
        .filter(
            __pr_org_join().c.org_id == org_id,
            PRAnalysisRun.created_at >= start,
            PRAnalysisRun.created_at <= end,
            or_(
                PRAnalysisRun.deployed_at.isnot(None),
                PRAnalysisRun.status == PRAnalysisRunStatus.MERGED.value,
            ),
        )
        .order_by(PRAnalysisRun.created_at.desc())
        .limit(limit)
        .all()
    )

    items: list[dict[str, Any]] = []
    for run in runs:
        outcome = "merged"
        if run.was_reverted:
            outcome = "reverted"
        elif run.deployed_at:
            outcome = "deployed"
        items.append(
            {
                "pr_run_id": run.id,
                "pr_number": run.pr_number,
                "repo": run.repo_full_name,
                "outcome": outcome,
                "deployed_at": run.deployed_at.isoformat() if run.deployed_at else None,
                "deployment_environment": run.deployment_environment,
                "merged_at": run.completed_at.isoformat() if run.completed_at else None,
                "reverted": run.was_reverted,
            }
        )
    awaiting = not items
    return {
        "period_days": period_days,
        "items": items,
        "awaiting_data": awaiting,
        "source": "pr_analysis_run",
    }


def _safe_fetch_deploy_atoms(
    *,
    fetch_deploy_atoms,
    org_id: int,
    period_days: int,
    limit: int,
) -> list[dict[str, Any]]:
    """Run the async deploy-atom bridge from a sync caller without crashing."""
    import asyncio

    coro = fetch_deploy_atoms(
        org_id=org_id,
        period_days=period_days,
        limit=limit,
    )
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            # We're already inside an event loop (e.g. async route); run
            # the coro in a fresh loop on a worker thread to avoid the
            # "asyncio.run cannot be called from a running event loop"
            # error. The dashboard path is sync so this branch is rare.
            import threading

            box: dict[str, Any] = {}

            def _runner() -> None:
                box["result"] = asyncio.run(coro)

            t = threading.Thread(target=_runner, daemon=True)
            t.start()
            t.join(timeout=10.0)
            data = box.get("result")
        else:
            data = asyncio.run(coro)
    except Exception:
        return []
    if not data:
        return []
    items = data.get("items") if isinstance(data, dict) else data
    return items if isinstance(items, list) else []


def _project_deploy_atoms(atoms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn raw DeployAtom dicts into the dashboard's outcome shape."""
    out: list[dict[str, Any]] = []
    for atom in atoms:
        payload = atom.get("payload") if isinstance(atom.get("payload"), dict) else {}
        outcome = "deployed"
        if atom.get("rolled_back") or payload.get("rolled_back"):
            outcome = "reverted"
        elif payload.get("status") in {"merged", "pending"}:
            outcome = payload["status"]
        out.append({
            "atom_id": atom.get("atom_id") or atom.get("id"),
            "pr_number": payload.get("pr_number"),
            "repo": payload.get("repo") or payload.get("repo_full_name"),
            "outcome": outcome,
            "deployed_at": payload.get("deployed_at") or atom.get("event_time"),
            "deployment_environment": payload.get("environment"),
            "version": payload.get("version") or payload.get("release_tag"),
            "merged_at": payload.get("merged_at"),
            "reverted": bool(atom.get("rolled_back") or payload.get("rolled_back")),
            "rollback_atom_id": payload.get("rollback_atom_id"),
        })
    return out


# ──────────────────────────────────────────────────────────────────────
# 6. Per-change verification (used by pr_governance_score widget)
# ──────────────────────────────────────────────────────────────────────


def compute_verification_for_change(
    *,
    db: Session,
    org_id: int,
    change_id: str,
) -> dict[str, Any]:
    """Latest advisory for a change, with override + chain receipts."""
    advisory = (
        db.query(VerificationAdvisory)
        .filter(
            VerificationAdvisory.org_id == org_id,
            VerificationAdvisory.change_id == change_id,
        )
        .order_by(VerificationAdvisory.id.desc())
        .first()
    )
    if not advisory:
        return {
            "awaiting_data": True,
            "change_id": change_id,
            "score": None,
            "verdict": VerificationAdvisoryVerdict.UNKNOWN.value,
        }
    from database.models.governance_models import VerificationOverride

    override = (
        db.query(VerificationOverride)
        .filter(VerificationOverride.advisory_id == advisory.id)
        .order_by(VerificationOverride.id.desc())
        .first()
    )
    return {
        "awaiting_data": False,
        "change_id": change_id,
        "advisory_id": advisory.id,
        "score": advisory.score,
        "verdict": advisory.verdict,
        "reasons": advisory.reasons,
        "posted_status": advisory.posted_status,
        "chain_hash": advisory.chain_hash,
        "blocking_enabled_at_post": advisory.blocking_enabled_at_post,
        "block_threshold_at_post": advisory.block_threshold_at_post,
        "overridden": override is not None,
        "override": (
            {
                "id": override.id,
                "actor_user_id": override.actor_user_id,
                "reason": override.reason,
                "chain_hash": override.chain_hash,
                "created_at": override.created_at.isoformat()
                if override.created_at
                else None,
            }
            if override
            else None
        ),
    }
