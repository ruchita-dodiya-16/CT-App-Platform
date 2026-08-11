"""
Run AutoFix against a threat-model JSON (findings list).

  # Default run: Tier 1 auto-apply + auto-PR (if guards pass)
  python -m project_analysis.Auto.run_autofix

  # Dry-run / plan-only mode (no actual file changes)
  python -m project_analysis.Auto.run_autofix --no-apply

  # After project analysis (clone lives under project_workspace/<id>/repos/...)
  python -m project_analysis.Auto.run_autofix --workspace-project-id 5 \\
    --threat-model project_workspace/5/analysis/validated_deduplicated_threat_model.json \\
    --approve-tier2 all

Test fixture repo (multi-language threats): https://github.com/jash-CT/auto — point findings
at paths under cloned .../repos/jash_CT_auto/codebase/ (see intentional_threats.json there).

Env:
  PROJECT_ANALYSIS_PROJECT_ROOT — root containing repos/ (platform repo or project_workspace/<id>)
  AUTOFIX_DRY_RUN — set to 1 for plan-only / simulation mode
  THREAT_MODEL_JSON — optional default path to validated JSON
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parent.parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))


def _default_platform_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent.parent


def _cli_revert_run(run_id: str, project_id: int) -> None:
    """CLI entrypoint to revert merges from a previous standalone run."""
    from project_analysis.workspace import get_project_org_id
    from services.autofix_run_service import collect_merge_shas_from_report, load_run_result
    from tasks.autofix_tasks import revert_expires_at

    report = load_run_result(run_id)
    if not report:
        print(f"ERROR: run {run_id} not found", file=sys.stderr)
        raise SystemExit(2)
    merge_shas = collect_merge_shas_from_report(report)
    if not merge_shas:
        print("No merged commits to revert.", file=sys.stderr)
        raise SystemExit(0)
    org_id = get_project_org_id(project_id)
    if org_id is None:
        print("ERROR: could not resolve org_id for project", file=sys.stderr)
        raise SystemExit(2)

    from tasks.autofix_tasks import revert_autofix_merges

    result = revert_autofix_merges(
        org_id,
        project_id,
        run_id,
        merge_shas,
        "main",
        revert_expires_at(),
        actor="cli",
    )
    print(json.dumps(result, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AutoFix engine on threat-model findings")
    parser.add_argument(
        "--threat-model",
        type=Path,
        default=None,
        help="JSON with top-level 'findings' (default: THREAT_MODEL_JSON or analysis/validated_deduplicated_threat_model.json)",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="Repository root for resolving finding locations (default: PROJECT_ANALYSIS_PROJECT_ROOT or platform root)",
    )
    parser.add_argument(
        "--project-id",
        type=int,
        default=1,
        help="Project id passed to AutoFixEngine (path resolution uses --project-root / workspace env)",
    )
    parser.add_argument(
        "--workspace-project-id",
        type=int,
        default=None,
        metavar="ID",
        help="Use project_workspace/<ID> from cwd as PROJECT_ANALYSIS_PROJECT_ROOT (same layout as meta orchestrator)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Deprecated no-op (Tier 1 auto-apply is always ON).",
    )
    parser.add_argument(
        "--no-apply",
        action="store_true",
        help="Dry-run / plan-only mode (sets AUTOFIX_DRY_RUN=1; no actual file changes or PRs).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write autofix_results.json here (default: <project-root>/analysis/autofix_results.json)",
    )
    parser.add_argument(
        "--ai",
        action="store_true",
        help="Enable AI reasoner for unmatched patterns (needs API configuration)",
    )
    parser.add_argument(
        "--approve-tier2",
        type=str,
        default="",
        help="Apply approved Tier 2 patches and open PRs. Comma list of finding IDs, or 'all'.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        action="append",
        default=[],
        dest="extra_inputs",
        help="Additional scanner output file (SARIF / OSV JSON). May be repeated.",
    )
    parser.add_argument(
        "--input-format",
        type=str,
        default="",
        choices=["", "sarif", "osv", "threat_model"],
        help="Explicit format hint for --input files (auto-detected if omitted).",
    )
    parser.add_argument(
        "--auto-merge",
        action="store_true",
        help="Squash-merge PRs after creation (same path as UI Apply AutoFix).",
    )
    parser.add_argument(
        "--notify-slack",
        action="store_true",
        help="Send interactive Slack messages (Revert All + Tier 2 approval buttons).",
    )
    parser.add_argument(
        "--revert-run",
        type=str,
        default="",
        metavar="RUN_ID",
        help="Revert all merged commits from a previous standalone AutoFix run.",
    )
    args = parser.parse_args()

    if (args.revert_run or "").strip():
        _cli_revert_run(args.revert_run.strip(), args.project_id)
        return

    try:
        from dotenv import load_dotenv

        _env_path = Path(__file__).resolve().parents[3] / ".env"
        if _env_path.is_file():
            load_dotenv(_env_path)
    except ImportError:
        pass

    if args.workspace_project_id is not None:
        from project_analysis.workspace import project_root as ws_project_root

        root = ws_project_root(args.workspace_project_id)
    elif args.project_root is not None:
        root = args.project_root
    elif os.environ.get("PROJECT_ANALYSIS_PROJECT_ROOT", "").strip():
        root = Path(os.environ["PROJECT_ANALYSIS_PROJECT_ROOT"].strip())
    else:
        root = _default_platform_root()
    os.environ["PROJECT_ANALYSIS_PROJECT_ROOT"] = str(root.resolve())

    tm = args.threat_model
    if tm is None:
        env_tm = os.environ.get("THREAT_MODEL_JSON", "").strip()
        tm = Path(env_tm) if env_tm else root / "analysis" / "validated_deduplicated_threat_model.json"
    if not tm.is_file():
        print(f"ERROR: Threat model not found: {tm}", file=sys.stderr)
        raise SystemExit(2)

    out = args.output or (root / "analysis" / "autofix_results.json")

    if args.no_apply:
        os.environ["AUTOFIX_DRY_RUN"] = "1"

    approve_tier2_raw = (args.approve_tier2 or "").strip()
    approve_tier2_all = approve_tier2_raw.lower() == "all"
    approve_tier2_ids: set[str] = set()
    if approve_tier2_raw and not approve_tier2_all:
        approve_tier2_ids = {item.strip() for item in approve_tier2_raw.split(",") if item.strip()}

    payload = json.loads(tm.read_text(encoding="utf-8"))
    findings = payload.get("findings") or []
    if not findings:
        inner = payload.get("validated_deduplicated_threat_model")
        if isinstance(inner, dict):
            findings = inner.get("findings") or []

    # Ingest additional scanner outputs (SARIF / OSV) if provided via --input
    if args.extra_inputs:
        from project_analysis.Auto.ingest import parse_findings, to_engine_finding

        for inp in args.extra_inputs:
            try:
                unified = parse_findings(
                    inp,
                    source_hint=args.input_format or "",
                    repo="",
                    commit_sha="",
                )
                findings.extend(to_engine_finding(uf) for uf in unified)
                print(f"  Ingested {len(unified)} findings from {inp}", file=sys.stderr)
            except Exception as exc:
                print(f"WARN: Failed to ingest {inp}: {exc}", file=sys.stderr)

    from project_analysis.Auto.engine import AutoFixEngine

    findings_for_engine = list(findings)
    if approve_tier2_all:
        approve_tier2_ids = {
            str(item.get("id") or f"finding_{idx + 1}")
            for idx, item in enumerate(findings_for_engine)
            if isinstance(item, dict)
        }
    engine = AutoFixEngine(
        project_id=args.project_id,
        enable_ai_reasoner=args.ai,
        approved_tier2_finding_ids=approve_tier2_ids,
        auto_merge=args.auto_merge,
    )
    report = engine.run_and_save({"findings": findings_for_engine}, output_path=out)
    report["run_id"] = report.get("run_id") or "cli"

    try:
        if args.notify_slack:
            from services.autofix_chat_notify import notify_autofix_interactive_sync
            from services.autofix_run_service import collect_merge_shas_from_report, collect_tier2_pending_ids

            notify_autofix_interactive_sync(
                args.project_id,
                report,
                run_id=str(report.get("run_id") or "cli"),
                merge_shas=collect_merge_shas_from_report(report),
                tier2_finding_ids=collect_tier2_pending_ids(report),
            )
        else:
            from services.autofix_chat_notify import notify_autofix_completed_sync

            notify_autofix_completed_sync(args.project_id, report)
    except Exception as exc:
        print(f"WARN: AutoFix chat notification failed: {exc}", file=sys.stderr)

    tiers: dict[str, int] = {}
    pr_urls: list[str] = []
    tier2_pending_approval: list[str] = []
    for item in report.get("autofix_results") or []:
        t = str(item.get("tier") or "")
        tiers[t] = tiers.get(t, 0) + 1
        meta = item.get("metadata") or {}
        if item.get("tier") == "TIER_2" and meta.get("manual_approval_required"):
            tier2_pending_approval.append(str(item.get("finding_id") or ""))
        u = meta.get("pr_url")
        if isinstance(u, str) and u.strip():
            pr_urls.append(u.strip())

    print(
        json.dumps(
            {
                "written": str(out),
                "project_analysis_root": str(root),
                "total_findings": report.get("total_findings"),
                "tier_distribution": tiers,
                "tier2_pending_human_approval": [x for x in tier2_pending_approval if x],
                "pull_request_urls": pr_urls,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
