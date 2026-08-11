"""
CognitivTrust Demo Data Seeder — main entrypoint.

Usage:
    python -m demo_seed.seed_demo --org-id 1
    python -m demo_seed.seed_demo --org-id 1 --days 14
    python -m demo_seed.seed_demo --org-id 1 --reset
    python -m demo_seed.seed_demo --org-id 1 --dry-run

Run from the backend/ directory:
    cd backend && python -m demo_seed.seed_demo --org-id 1
"""

from __future__ import annotations

import argparse

# ── Ensure backend/ is on sys.path when run as __main__ ─────────────────────
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

_here = os.path.dirname(os.path.abspath(__file__))
_backend = os.path.dirname(_here)
if _backend not in sys.path:
    sys.path.insert(0, _backend)

from demo_seed.lib import builders, loaders
from demo_seed.lib import snapshots as snap_module
from demo_seed.lib.dashboard_layouts import reset_dashboard_layouts, seed_dashboard_layouts
from demo_seed.lib.db import get_session, ping
from demo_seed.lib.supplementary import (
    reset_supplementary,
    seed_code_attributions,
    seed_org_groups,
    seed_pr_analysis_runs,
)
from demo_seed.lib.volume_generator import DEVELOPER_PROFILES, generate_volume_sessions

DEMO_TAG_FIELD = "demo_seed"

# ── Demo user definitions (stable across runs) ───────────────────────────────

_DEMO_USERS = [
    {"id_key": "sarah_chen", "email": "sarah.chen@closingdesk.io", "name": "Sarah Chen"},
    {"id_key": "marcus_johnson", "email": "marcus.johnson@closingdesk.io", "name": "Marcus Johnson"},
    {"id_key": "priya_patel", "email": "priya.patel@closingdesk.io", "name": "Priya Patel"},
    {"id_key": "alex_nguyen", "email": "alex.nguyen@closingdesk.io", "name": "Alex Nguyen"},
    {"id_key": "derek_walsh", "email": "derek.walsh@closingdesk.io", "name": "Derek Walsh"},
    {"id_key": "tom_brennan", "email": "tom.brennan@closingdesk.io", "name": "Tom Brennan"},
]


# ── CLI ──────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Seed demo data for CognitivTrust Engineering Metrics and Governance UI.",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    p.add_argument(
        "--org-id",
        type=int,
        required=True,
        help="Organization ID to seed data into.",
    )
    p.add_argument(
        "--pack",
        default=loaders.DEFAULT_PACK,
        help="Industry content pack to seed (default: fintech).",
    )
    p.add_argument(
        "--days",
        type=int,
        default=90,
        help="Spread session timestamps over the last N days (default 90).",
    )
    p.add_argument(
        "--reset",
        action="store_true",
        help="Delete all rows previously seeded for this org before re-seeding.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be inserted without writing to the database.",
    )
    return p.parse_args()


# ── Demo user management ─────────────────────────────────────────────────────


def _demo_users_from_developers(developers: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Normalize content-pack developers to the stable user shape used here."""
    if not developers:
        return _DEMO_USERS
    return [
        {
            "id_key": dev["id"],
            "email": dev["email"],
            "name": dev.get("name") or dev.get("email"),
        }
        for dev in developers
        if dev.get("id") and dev.get("email")
    ]


def _ensure_demo_users(db, org_id: int, developers: List[Dict[str, Any]] | None = None) -> Dict[str, int]:
    """
    Upsert 6 demo users into `users` and `org_members`.

    Returns {developer_id: user_id} map.
    """
    from sqlalchemy import text as _t

    user_id_map: Dict[str, int] = {}
    print("\n── Ensuring demo users ──")

    for dev in _demo_users_from_developers(developers or []):
        # Check if user already exists
        row = db.execute(
            _t("SELECT id FROM users WHERE email = :email LIMIT 1"),
            {"email": dev["email"]},
        ).fetchone()

        if row:
            uid = row[0]
            print(f"  [skip] User exists: {dev['email']} (id={uid})")
        else:
            db.execute(
                _t(
                    "INSERT INTO users (email, user_name, is_active, is_verified, created_at, updated_at) "
                    "VALUES (:email, :name, true, true, now(), now()) "
                    "RETURNING id"
                ),
                {"email": dev["email"], "name": dev["name"]},
            )
            db.flush()
            uid = db.execute(
                _t("SELECT id FROM users WHERE email = :email LIMIT 1"),
                {"email": dev["email"]},
            ).fetchone()[0]
            print(f"  [+] Created user: {dev['email']} (id={uid})")

        # Ensure org membership
        member_row = db.execute(
            _t("SELECT id FROM org_members WHERE organization_id = :org AND user_id = :uid LIMIT 1"),
            {"org": org_id, "uid": uid},
        ).fetchone()
        if not member_row:
            db.execute(
                _t(
                    "INSERT INTO org_members (organization_id, user_id, role, is_active, can_override_settings, joined_at, updated_at) "
                    "VALUES (:org, :uid, 'developer', true, false, now(), now())"
                ),
                {"org": org_id, "uid": uid},
            )
            print(f"  [+] Added org member: uid={uid} org={org_id}")

        user_id_map[dev["id_key"]] = uid

    db.commit()
    return user_id_map


def _get_demo_user_id_map(db, org_id: int, developers: List[Dict[str, Any]] | None = None) -> Dict[str, int]:
    """Resolve existing demo user IDs without creating them."""
    from sqlalchemy import text as _t

    user_id_map: Dict[str, int] = {}
    for dev in _demo_users_from_developers(developers or []):
        row = db.execute(
            _t("SELECT id FROM users WHERE email = :email LIMIT 1"),
            {"email": dev["email"]},
        ).fetchone()
        if row:
            user_id_map[dev["id_key"]] = row[0]
    return user_id_map


# ── Reset helpers ────────────────────────────────────────────────────────────


def _reset_demo_data(db, org_id: int, pack: str = loaders.DEFAULT_PACK) -> None:
    """Delete all rows tagged with demo_seed=True for this org."""
    from sqlalchemy import text

    print(f"  Deleting demo seed rows for org_id={org_id}...")

    # MetricsSnapshot rows for this org (all, since they are recomputed each run)
    r = db.execute(
        text("DELETE FROM metrics_snapshots WHERE org_id = :org_id"),
        {"org_id": org_id},
    )
    print(f"    metrics_snapshots: {r.rowcount} deleted")

    # TraceRelationships tagged with demo_seed
    r = db.execute(
        text("DELETE FROM trace_relationships WHERE org_id = :org_id AND metadata_json->>'demo_seed' = 'true'"),
        {"org_id": org_id},
    )
    print(f"    trace_relationships: {r.rowcount} deleted")

    # CodeAttributions linked to demo conversation_ids
    pack_data = loaders.load_all(pack=pack)
    demo_developers = pack_data.get("developers", [])
    demo_users = _demo_users_from_developers(demo_developers)
    demo_policy_names = [policy["name"] for policy in pack_data.get("policies", []) if policy.get("name")]
    demo_conv_ids = _get_demo_conversation_ids(db, org_id)
    if demo_conv_ids:
        r = db.execute(
            text("DELETE FROM code_attributions WHERE org_id = :org_id AND conversation_id = ANY(:cids)"),
            {"org_id": org_id, "cids": demo_conv_ids},
        )
        print(f"    code_attributions: {r.rowcount} deleted")

    # AgentTraces — delete by demo_seed tag OR demo user_id
    demo_emails_for_del = [d["email"] for d in demo_users]
    r = db.execute(
        text(
            "DELETE FROM agent_traces "
            "WHERE org_id = :org_id AND ("
            "  payload_summary->>'demo_seed' = 'true' "
            "  OR user_id IN (SELECT id FROM users WHERE email = ANY(:emails))"
            ")"
        ),
        {"org_id": org_id, "emails": demo_emails_for_del},
    )
    print(f"    agent_traces: {r.rowcount} deleted")

    # DevSessions — delete all sessions that belong to demo users OR match demo conversation_ids
    demo_emails = [d["email"] for d in demo_users]
    r = db.execute(
        text(
            "DELETE FROM dev_sessions "
            "WHERE org_id = :org_id AND ("
            "  user_id IN (SELECT id FROM users WHERE email = ANY(:emails))"
            "  OR conversation_id = ANY(:cids)"
            ")"
        ),
        {"org_id": org_id, "emails": demo_emails, "cids": demo_conv_ids or []},
    )
    print(f"    dev_sessions: {r.rowcount} deleted")

    # Governance policies seeded by this tool (by name, scoped to org)
    r = db.execute(
        text("DELETE FROM governance_policies WHERE org_id = :org_id AND name = ANY(:names)"),
        {"org_id": org_id, "names": demo_policy_names},
    )
    print(f"    governance_policies: {r.rowcount} deleted")

    # Remove demo users from org_members (not from users table — safer)
    demo_emails = [d["email"] for d in demo_users]
    r = db.execute(
        text(
            "DELETE FROM org_members WHERE organization_id = :org_id "
            "AND user_id IN (SELECT id FROM users WHERE email = ANY(:emails))"
        ),
        {"org_id": org_id, "emails": demo_emails},
    )
    print(f"    org_members (demo): {r.rowcount} deleted")

    reset_supplementary(db, org_id)
    reset_dashboard_layouts(db, org_id)

    db.commit()
    print("  Reset complete.")


def _get_demo_conversation_ids(db, org_id: int) -> List[str]:
    from sqlalchemy import text

    rows = db.execute(
        text(
            "SELECT DISTINCT conversation_id FROM agent_traces "
            "WHERE org_id = :org_id "
            "AND payload_summary->>'demo_seed' = 'true'"
        ),
        {"org_id": org_id},
    ).fetchall()
    return [r[0] for r in rows if r[0]]


# ── Idempotency guard ─────────────────────────────────────────────────────────


def _conversation_exists(db, org_id: int, conv_id: str) -> bool:
    from sqlalchemy import text

    row = db.execute(
        text("SELECT 1 FROM dev_sessions WHERE org_id = :org_id AND conversation_id = :conv_id LIMIT 1"),
        {"org_id": org_id, "conv_id": conv_id},
    ).fetchone()
    return row is not None


# ── Timestamp adjustment ──────────────────────────────────────────────────────


def _adjust_timestamps(session_raw: Dict[str, Any], days: int) -> Dict[str, Any]:
    """
    Re-anchor session timestamps relative to --days window.

    The YAML files have hardcoded started_at values from a reference period
    (~28 days ago to ~1 day ago for a 30-day window).  When --days differs,
    we scale proportionally so data still spans the full requested window.
    """
    # Reference window: 30 days.  Scale offset from reference end (today).
    raw_started = session_raw["started_at"]
    if isinstance(raw_started, str):
        started = datetime.fromisoformat(raw_started.replace("Z", "+00:00")).replace(tzinfo=None)
    else:
        started = raw_started.replace(tzinfo=None) if hasattr(raw_started, "tzinfo") else raw_started

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # How many days ago was this session in the reference 30-day window?
    ref_days_ago = (now - started).days
    if ref_days_ago < 0:
        ref_days_ago = 0

    # Scale to requested window
    if days != 30 and ref_days_ago > 0:
        scaled_ago = int(ref_days_ago * days / 30)
        new_started = now - timedelta(days=scaled_ago)
        session_raw = {**session_raw, "started_at": new_started.isoformat()}

    return session_raw


# ── Core seeding logic ────────────────────────────────────────────────────────


def seed(org_id: int, days: int = 30, dry_run: bool = False, pack: str = loaders.DEFAULT_PACK) -> Dict[str, Any]:
    """
    Load fixtures, build ORM objects, insert into DB.

    Returns summary dict for the CLI table.
    """
    data = loaders.load_all(pack=pack)
    dev_index = loaders.build_developer_index(data["developers"])
    repo_index = loaders.build_repo_index(data["repos"])

    sessions_raw = data["sessions"]
    policies_raw = data["policies"]

    stats: Dict[str, Dict] = {
        "healthy": {"sessions": 0, "traces": 0, "allow": 0, "warn": 0, "block": 0, "cost": 0.0},
        "attention": {"sessions": 0, "traces": 0, "allow": 0, "warn": 0, "block": 0, "cost": 0.0},
        "critical": {"sessions": 0, "traces": 0, "allow": 0, "warn": 0, "block": 0, "cost": 0.0},
    }

    if dry_run:
        print("\n[DRY RUN] No writes will be made.\n")
        _print_dry_run(sessions_raw, policies_raw, stats, org_id, days)
        return stats

    if not ping():
        print("ERROR: Cannot connect to database.", file=sys.stderr)
        sys.exit(1)

    db = get_session()
    try:
        from sqlalchemy import text as _text

        # ── 0. Ensure demo users exist with real user_ids ─────────────────────
        user_id_map = _ensure_demo_users(db, org_id, data["developers"])

        # ── 1. Seed governance policies ──────────────────────────────────────
        policy_id_map: Dict[str, int] = {}
        print("\n── Seeding governance policies ──")
        for pol_raw in policies_raw:
            existing = db.execute(
                _text("SELECT id FROM governance_policies WHERE org_id = :org AND name = :name LIMIT 1"),
                {"org": org_id, "name": pol_raw["name"]},
            ).fetchone()
            if existing:
                policy_id_map[pol_raw["name"]] = existing[0]
                print(f"  [skip] Policy already exists: {pol_raw['name']} (id={existing[0]})")
            else:
                pol = builders.build_policy(pol_raw, org_id)
                db.add(pol)
                db.flush()
                policy_id_map[pol_raw["name"]] = pol.id
                print(f"  [+] Policy: {pol_raw['name']} (id={pol.id})")

        # ── 2. Seed GovernanceConfig (if missing) ────────────────────────────
        cfg_exists = db.execute(
            _text("SELECT 1 FROM governance_configs WHERE org_id = :org LIMIT 1"),
            {"org": org_id},
        ).fetchone()
        if not cfg_exists:
            cfg = builders.build_governance_config(org_id)
            db.add(cfg)
            db.flush()
            print(f"  [+] GovernanceConfig for org {org_id}")
        else:
            print(f"  [skip] GovernanceConfig already exists for org {org_id}")

        # Commit policies independently so a session-loop error doesn't roll them back
        db.commit()
        print("  Policies committed.")

        # ── 3. Seed sessions + traces ────────────────────────────────────────
        print("\n── Seeding sessions and traces ──")
        all_sessions = []
        all_traces = []

        for s_raw in sessions_raw:
            s_raw = _adjust_timestamps(s_raw, days)

            conv_id = s_raw["conversation_id"]
            if _conversation_exists(db, org_id, conv_id):
                print(f"  [skip] Session already seeded: {s_raw['id']} ({conv_id[:8]}...)")
                continue

            dev = dev_index.get(s_raw["developer_id"])
            repo = repo_index.get(s_raw["repo_id"])
            if not dev or not repo:
                print(
                    f"  [WARN] Unknown developer_id or repo_id in session {s_raw['id']}",
                    file=sys.stderr,
                )
                continue

            user_id = user_id_map.get(s_raw["developer_id"]) or loaders.resolve_user_id(dev["email"], db, org_id)

            session_obj, trace_objs, rel_objs = builders.build_dev_session(
                s_raw, org_id, user_id, dev, repo, policy_id_map
            )

            attr_objs = builders.build_code_attributions(s_raw, session_obj, repo, org_id, user_id)

            db.add(session_obj)
            db.flush()  # get session.id

            for tr in trace_objs:
                db.add(tr)
            for rel in rel_objs:
                db.add(rel)
            for attr in attr_objs:
                db.add(attr)

            db.flush()

            tier = s_raw.get("tier", "healthy")
            t_stats = stats.setdefault(
                tier, {"sessions": 0, "traces": 0, "allow": 0, "warn": 0, "block": 0, "cost": 0.0}
            )
            t_stats["sessions"] += 1
            for tr in trace_objs:
                t_stats["traces"] += 1
                t_stats[tr.verdict] = t_stats.get(tr.verdict, 0) + 1
                t_stats["cost"] += float(tr.estimated_cost_usd or 0)

            all_sessions.append(session_obj)
            all_traces.extend(trace_objs)

            print(f"  [+] {tier.upper():9s} | {s_raw['id']:<30s} | {len(trace_objs):2d} traces | {dev['email']}")

        # ── 4. Generate volume sessions (bulk, cross-org coverage) ──────────
        print("\n── Generating volume sessions ──")
        vol_sessions, vol_traces = generate_volume_sessions(
            org_id=org_id,
            user_id_map=user_id_map,
            days=days,
            seed=org_id * 1000 + days,
        )

        # Fetch already-existing conversation_ids to skip on re-run
        existing_cids = {
            r[0]
            for r in db.execute(
                _text("SELECT conversation_id FROM dev_sessions WHERE org_id = :org"),
                {"org": org_id},
            )
        }
        new_cids: set = set()
        vol_added = 0
        for vsess in vol_sessions:
            if vsess.conversation_id not in existing_cids:
                db.add(vsess)
                new_cids.add(vsess.conversation_id)
                vol_added += 1

        vol_trace_added = 0
        for vt in vol_traces:
            if vt.conversation_id in new_cids:
                db.add(vt)
                vol_trace_added += 1

        db.commit()
        print(f"  [+] {vol_added} volume sessions, {vol_trace_added} volume traces")
        all_sessions.extend(vol_sessions)
        all_traces.extend(vol_traces)

        # Update stats with volume data
        uid_to_tier = {user_id_map[p["id"]]: p["tier"] for p in DEVELOPER_PROFILES if p["id"] in user_id_map}
        for vs in vol_sessions:
            tier_tag = uid_to_tier.get(vs.user_id, "healthy")
            if tier_tag in stats:
                stats[tier_tag]["sessions"] += 1
        for vt in vol_traces:
            tier_tag = uid_to_tier.get(vt.user_id, "healthy")
            if tier_tag in stats:
                stats[tier_tag]["traces"] += 1
                stats[tier_tag]["cost"] += float(vt.estimated_cost_usd or 0)
                verdict = getattr(vt, "verdict", "allow")
                stats[tier_tag][verdict] = stats[tier_tag].get(verdict, 0) + 1

        # ── 5. OrgGroups, PRAnalysisRuns, CodeAttributions ───────────────────
        seed_org_groups(db, org_id, user_id_map)
        seed_pr_analysis_runs(db, org_id, user_id_map, days=days, pack=pack)
        seed_code_attributions(db, org_id, user_id_map, days=days)

        # ── 6. Compute MetricsSnapshots ──────────────────────────────────────
        print("\n── Computing MetricsSnapshot rows ──")
        # Delete existing snapshots for this org to avoid duplicates
        db.execute(
            _text("DELETE FROM metrics_snapshots WHERE org_id = :org_id"),
            {"org_id": org_id},
        )

        snapshot_rows = snap_module.compute_snapshots(org_id, all_sessions, all_traces)
        for sn in snapshot_rows:
            db.add(sn)
        print(f"  [+] {len(snapshot_rows)} MetricsSnapshot rows")

        db.commit()
        print("\n  Database committed.")

        # ── 7. Apply demo dashboard layouts ──────────────────────────────────
        seed_dashboard_layouts(db, org_id)

    except Exception as exc:
        db.rollback()
        print(f"\nERROR during seeding: {exc}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        sys.exit(1)
    finally:
        db.close()

    return stats


# ── Output helpers ────────────────────────────────────────────────────────────

_COL = {
    "healthy": "\033[32m",  # green
    "attention": "\033[33m",  # yellow
    "critical": "\033[31m",  # red
    "reset": "\033[0m",
}


def _print_summary(stats: Dict[str, Dict], org_id: int) -> None:
    print("\n" + "═" * 78)
    print(f"  CognitivTrust Demo Seed — Summary  (org_id={org_id})")
    print("═" * 78)
    header = (
        f"  {'Tier':<12} | {'Sessions':>8} | {'Traces':>7} | "
        f"{'Allow':>6} | {'Warn':>5} | {'Block':>6} | {'Est. Cost':>10}"
    )
    print(header)
    print("  " + "-" * 74)
    for tier, s in stats.items():
        if s["sessions"] == 0 and s["traces"] == 0:
            continue
        color = _COL.get(tier, "")
        reset = _COL["reset"]
        row = (
            f"  {color}{tier.capitalize():<12}{reset} | "
            f"{s['sessions']:>8} | {s['traces']:>7} | "
            f"{s.get('allow', 0):>6} | {s.get('warn', 0):>5} | "
            f"{s.get('block', 0):>6} | "
            f"${s['cost']:>9.4f}"
        )
        print(row)
    print("═" * 78)

    total_warn = sum(s.get("warn", 0) for s in stats.values())
    total_block = sum(s.get("block", 0) for s in stats.values())

    print("\n  Next steps for demo presenter:")
    print("  ─────────────────────────────────────────────────────────────────")
    print("  Dashboard tabs are pre-configured with the 8-widget demo layout.")
    print("  Walkthrough order: Executive (30s) → Management (2m) → Engineering (2m) → Security + Governance (2m)")
    print()
    print("  1. Open Dashboard → Executive tab (period: 30d)")
    print("     ↳ Scorecard grade + AI Business Impact + Spend Trajectory + Waste")
    print("  2. Open Dashboard → Management tab")
    print("     ↳ Feature Velocity, Spend Trend (90d), Waste Report")
    print("  3. Open Dashboard → Engineering tab")
    print("     ↳ Workflow Funnel, Pre/Post-PR, Session Activity heatmap")
    print("  4. Open Dashboard → Security tab")
    print(f"     ↳ Defect Rate, Waste Detection, {total_warn} warn + {total_block} block verdicts")
    print("  5. Open Governance → Analytics → Violations by Developer")
    print("     ↳ tom.brennan@closingdesk.io tops the list (LOAN-1842)")
    print("  6. Filter by initiative LOAN-1842:")
    print("     ↳ Healthy sessions from Sarah + Marcus vs critical from Tom")
    print("  7. Open Governance → Decision Trail for tom.brennan")
    print("     ↳ Full story: prompt → block (curl|bash) → warn (API key) → block (rm -rf)")
    print("  8. Engineering → Cost tab: derek.walsh@closingdesk.io using claude-opus for trivial refactoring")
    print()


def _print_dry_run(
    sessions_raw: List[Dict],
    policies_raw: List[Dict],
    stats: Dict,
    org_id: int,
    days: int,
) -> None:
    print(f"  Would seed into org_id={org_id}, timestamp window: last {days} days\n")
    print(f"  Policies   : {len(policies_raw)}")
    print(f"  Sessions   : {len(sessions_raw)}")

    by_tier: Dict[str, int] = {}
    trace_count = 0
    for s in sessions_raw:
        t = s.get("tier", "healthy")
        by_tier[t] = by_tier.get(t, 0) + 1
        trace_count += len(s.get("traces", []))
        stats.setdefault(t, {"sessions": 0, "traces": 0, "allow": 0, "warn": 0, "block": 0, "cost": 0.0})
        stats[t]["sessions"] += 1
        for tr in s.get("traces", []):
            v = tr.get("verdict", "allow")
            stats[t]["traces"] += 1
            stats[t][v] = stats[t].get(v, 0) + 1

    print(f"  Total traces: {trace_count}")
    print()
    for tier, count in sorted(by_tier.items()):
        print(f"  {tier.upper():10s} sessions: {count}")
    print()
    _print_summary(stats, org_id)


# ── Main ──────────────────────────────────────────────────────────────────────


def main() -> None:
    args = parse_args()

    print("═" * 78)
    print("  CognitivTrust Demo Data Seeder")
    print(f"  org_id={args.org_id}  days={args.days}  reset={args.reset}  dry_run={args.dry_run}")
    print("═" * 78)

    if args.reset and not args.dry_run:
        if not ping():
            print("ERROR: Cannot connect to database.", file=sys.stderr)
            sys.exit(1)
        db = get_session()
        try:
            _reset_demo_data(db, args.org_id, pack=args.pack)
        finally:
            db.close()

    stats = seed(org_id=args.org_id, days=args.days, dry_run=args.dry_run, pack=args.pack)
    if not args.dry_run:
        _print_summary(stats, args.org_id)


if __name__ == "__main__":
    main()
