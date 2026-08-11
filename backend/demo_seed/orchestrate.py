"""End-to-end orchestration for multi-industry demo packs.

The orchestrator is deliberately dry-run friendly: ``--dry-run`` only loads
local YAML packs, resolves secrets metadata, and asks downstream seed/push
modules for their plans. It does not touch the DB, providers, Neo4j, or backend
APIs.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from demo_seed.brain_seed import seed_industry_brain
from demo_seed.realdata import (
    azure_push,
    confluence_push,
    github_push,
    ide_push,
    jira_push,
    linear_push,
    notion_push,
    slack_push,
)
from demo_seed.realdata.connect import connect_industry
from demo_seed.realdata.utils import (
    DEFAULT_EXAMPLE_SECRETS_PATH,
    DEFAULT_SECRETS_PATH,
    ActionResult,
    default_org_id,
    industry_secrets,
    list_industries,
    load_pack,
    load_secrets,
    mask_secrets,
    resolve_plugin_assignments,
    secrets_for_assignment,
    setup_logging,
)
from demo_seed import seed_demo, verify


ProviderPush = Callable[..., dict[str, Any]]

PROVIDER_PUSHERS: dict[str, ProviderPush] = {
    "github": github_push.push,
    "azure_devops": azure_push.push,
    "slack": slack_push.push,
    "linear": linear_push.push,
    "jira": jira_push.push,
    "confluence": confluence_push.push,
    "notion": notion_push.push,
    "cursor": ide_push.push,
    "claude_code": ide_push.push,
}


@dataclass
class StepReport:
    name: str
    status: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "details": self.details,
        }


@dataclass
class IndustryReport:
    industry: str
    org_id: int | None
    status: str = "passed"
    steps: list[StepReport] = field(default_factory=list)

    def add(self, name: str, status: str, message: str, **details: Any) -> None:
        self.steps.append(StepReport(name, status, message, details))
        if status == "failed":
            self.status = "failed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "industry": self.industry,
            "org_id": self.org_id,
            "status": self.status,
            "steps": [step.as_dict() for step in self.steps],
        }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run demo industry packs end-to-end.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--industry", help="Industry pack name, e.g. fintech")
    target.add_argument("--all", action="store_true", help="Run every industry pack with an org.yaml")
    parser.add_argument("--org-id", type=int, help="Override org id. Intended for single-industry runs.")
    parser.add_argument(
        "--secrets-file",
        type=Path,
        default=DEFAULT_SECRETS_PATH,
        help="Path to secrets.demo.yaml. Dry-run falls back to secrets.demo.example.yaml when omitted.",
    )
    parser.add_argument("--reset", action="store_true", help="Apply scoped reset behavior in seeders that support it.")
    parser.add_argument("--dry-run", action="store_true", help="Plan actions without touching DBs, providers, Neo4j, or APIs.")
    parser.add_argument("--skip-realdata", action="store_true", help="Skip plugin connection and provider push steps.")
    parser.add_argument("--skip-brain", action="store_true", help="Skip Brain graph seeding.")
    parser.add_argument("--skip-verify", action="store_true", help="Skip post-seed verification.")
    parser.add_argument("--fail-fast", action="store_true", help="Stop after the first failed step.")
    parser.add_argument("--base-url", default=verify.DEFAULT_BASE_URL, help="Platform API base URL for verification.")
    parser.add_argument("--brain-url", help="Brain/platform URL for verification readiness checks.")
    parser.add_argument("--token", help="Bearer token passthrough for verification.")
    parser.add_argument("--timeout", type=float, default=8.0, help="Verification HTTP timeout in seconds.")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="Report output format.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    setup_logging(args.verbose)
    started = time.time()

    try:
        secrets = _load_or_example_secrets(args.secrets_file, dry_run=args.dry_run)
        industries = list_industries() if args.all else [args.industry]
        reports = [_run_industry(industry, secrets, args) for industry in industries]
    except Exception as exc:
        payload = {
            "ok": False,
            "elapsed_seconds": round(time.time() - started, 2),
            "error": str(exc),
        }
        _print_payload(payload, args.format)
        return 2

    failed = [report for report in reports if report.status == "failed"]
    payload = {
        "ok": not failed,
        "dry_run": args.dry_run,
        "elapsed_seconds": round(time.time() - started, 2),
        "reports": [report.as_dict() for report in reports],
    }
    _print_payload(mask_secrets(payload), args.format)
    return 1 if failed else 0


def _load_or_example_secrets(path: Path, *, dry_run: bool) -> dict[str, Any]:
    if path.exists():
        return load_secrets(path)
    if dry_run and path == DEFAULT_SECRETS_PATH:
        return load_secrets(DEFAULT_EXAMPLE_SECRETS_PATH)
    raise FileNotFoundError(f"Secrets file not found: {path}")


def _run_industry(industry: str, secrets: Mapping[str, Any], args: argparse.Namespace) -> IndustryReport:
    pack = load_pack(industry)
    industry_secret = _safe_industry_secret(secrets, industry)
    org_id = _resolve_org_id(pack, industry_secret, args.org_id)
    report = IndustryReport(industry=industry, org_id=org_id)

    _report_pack(report, pack, org_id, args)
    if _should_stop(report, args):
        return report

    _run_foundation(report, industry, pack, org_id, args)
    if _should_stop(report, args):
        return report

    if args.skip_realdata:
        report.add("realdata", "skipped", "skipped by --skip-realdata")
    else:
        _run_connect(report, industry, secrets, args)
        if _should_stop(report, args):
            return report
        _run_provider_pushes(report, industry, pack, industry_secret, args)
    if _should_stop(report, args):
        return report

    if args.skip_brain:
        report.add("brain", "skipped", "skipped by --skip-brain")
    else:
        _run_brain(report, industry, org_id, args)
    if _should_stop(report, args):
        return report

    if args.skip_verify:
        report.add("verify", "skipped", "skipped by --skip-verify")
    else:
        _run_verify(report, industry, org_id, secrets, args)

    return report


def _safe_industry_secret(secrets: Mapping[str, Any], industry: str) -> dict[str, Any]:
    try:
        return industry_secrets(secrets, industry)
    except KeyError:
        return {}


def _resolve_org_id(pack: Mapping[str, Any], industry_secret: Mapping[str, Any], cli_org_id: int | None) -> int | None:
    if cli_org_id is not None:
        return cli_org_id
    try:
        return default_org_id(pack, industry_secret)
    except (TypeError, ValueError):
        return None


def _report_pack(report: IndustryReport, pack: Mapping[str, Any], org_id: int | None, args: argparse.Namespace) -> None:
    org = pack.get("org") or {}
    assignments = [assignment.as_dict() for assignment in resolve_plugin_assignments(pack)]
    counts = _pack_counts(pack)
    status = "planned" if args.dry_run else "passed"
    report.add(
        "load_pack",
        status,
        f"loaded {org.get('name') or report.industry}",
        org_id=org_id,
        org_slug=org.get("slug"),
        primary_pack=bool(org.get("primary_pack")),
        plugins=assignments,
        counts=counts,
    )
    if org_id is None:
        report.add(
            "resolve_org",
            "skipped" if args.dry_run else "failed",
            "no org id from CLI, secrets, or pack default",
        )
    else:
        report.add("resolve_org", status, f"resolved org_id={org_id}")


def _pack_counts(pack: Mapping[str, Any]) -> dict[str, int]:
    slack = pack.get("slack") or {}
    return {
        "developers": len((pack.get("developers") or {}).get("developers", [])),
        "repos": len((pack.get("repos") or {}).get("repos", [])),
        "sessions": len(pack.get("sessions") or []),
        "traces": sum(len(session.get("traces") or []) for session in pack.get("sessions") or []),
        "tickets": len((pack.get("tickets") or {}).get("tickets", [])),
        "docs": len((pack.get("docs") or {}).get("docs", [])),
        "slack_channels": len(slack.get("channels", [])),
        "slack_messages": len(slack.get("messages", [])),
    }


def _run_foundation(
    report: IndustryReport,
    industry: str,
    pack: Mapping[str, Any],
    org_id: int | None,
    args: argparse.Namespace,
) -> None:
    counts = _pack_counts(pack)
    has_foundation = bool(counts["developers"] or counts["repos"] or counts["sessions"])
    if not has_foundation:
        report.add("foundation_seed", "skipped", "no foundation developers/repos/sessions in pack")
        return
    if org_id is None:
        report.add("foundation_seed", "skipped" if args.dry_run else "failed", "org id required for foundation seed")
        return
    if args.dry_run:
        stats = seed_demo.seed(org_id=org_id, dry_run=True, pack=industry)
        report.add("foundation_seed", "planned", "planned DB foundation seed", stats=stats)
        return

    if args.reset:
        if not seed_demo.ping():
            report.add("foundation_seed", "failed", "database unavailable for scoped reset")
            return
        db = seed_demo.get_session()
        try:
            seed_demo._reset_demo_data(db, org_id, pack=industry)  # noqa: SLF001 - scoped reset is the public behavior in seed_demo.py.
        finally:
            db.close()
    stats = seed_demo.seed(org_id=org_id, dry_run=False, pack=industry)
    report.add("foundation_seed", "passed", "seeded DB foundation data", stats=stats)


def _run_connect(report: IndustryReport, industry: str, secrets: Mapping[str, Any], args: argparse.Namespace) -> None:
    try:
        result = connect_industry(industry, secrets, dry_run=args.dry_run)
    except Exception as exc:
        report.add("connect_plugins", "failed", str(exc))
        return
    status = _status_from_action(result, planned_status="planned" if args.dry_run else "passed")
    report.add(
        "connect_plugins",
        status,
        _action_message(result, "plugin connection"),
        result=result,
    )


def _run_provider_pushes(
    report: IndustryReport,
    industry: str,
    pack: Mapping[str, Any],
    industry_secret: Mapping[str, Any],
    args: argparse.Namespace,
) -> None:
    for assignment in resolve_plugin_assignments(pack):
        pusher = PROVIDER_PUSHERS.get(assignment.provider)
        if pusher is None:
            report.add(f"push:{assignment.provider}", "skipped", "no push module for provider")
            continue
        fixture_count = _fixture_count_for_assignment(pack, assignment.category)
        if fixture_count == 0:
            report.add(f"push:{assignment.provider}", "skipped", "no fixtures for assigned provider")
            continue
        secret = secrets_for_assignment(industry_secret, assignment)
        try:
            result = pusher(industry, pack=pack, secrets=secret, dry_run=args.dry_run)
        except Exception as exc:
            report.add(f"push:{assignment.provider}", "failed", str(exc))
            if _should_stop(report, args):
                return
            continue
        errors = result.get("errors") or []
        planned = result.get("planned") or []
        pushed = result.get("pushed") or []
        status = "failed" if errors else ("planned" if args.dry_run else "passed")
        message = f"planned={len(planned)} pushed={len(pushed)} errors={len(errors)}"
        report.add(f"push:{assignment.provider}", status, message, result=result)
        if _should_stop(report, args):
            return


def _fixture_count_for_assignment(pack: Mapping[str, Any], category: str) -> int:
    if category == "version_control":
        return len((pack.get("repos") or {}).get("repos", []))
    if category == "chat":
        slack = pack.get("slack") or {}
        return len(slack.get("channels", [])) + len(slack.get("messages", []))
    if category == "ticket_orchestration":
        return len((pack.get("tickets") or {}).get("tickets", []))
    if category == "knowledge_base":
        return len((pack.get("docs") or {}).get("docs", []))
    if category == "ide":
        return sum(len(session.get("traces") or []) for session in pack.get("sessions") or [])
    return 0


def _run_brain(report: IndustryReport, industry: str, org_id: int | None, args: argparse.Namespace) -> None:
    if org_id is None:
        report.add("brain", "skipped" if args.dry_run else "failed", "org id required for Brain seed")
        return
    try:
        plan = seed_industry_brain(industry, org_id, pack=industry, reset=args.reset, dry_run=args.dry_run)
    except Exception as exc:
        report.add("brain", "failed", str(exc))
        return
    status = "planned" if args.dry_run else "passed"
    report.add("brain", status, f"atoms={plan.summary['atom_count']} actions={plan.summary['action_count']}", summary=plan.summary)


def _run_verify(
    report: IndustryReport,
    industry: str,
    org_id: int | None,
    secrets: Mapping[str, Any],
    args: argparse.Namespace,
) -> None:
    try:
        pack = verify._load_pack(industry)  # noqa: SLF001 - verify.py exposes no public pack loader.
        token = None if args.dry_run else verify._token_for_pack(args.token, dict(secrets), pack)  # noqa: SLF001
        verification = verify.verify_pack(
            pack,
            org_id_override=org_id,
            base_url=args.base_url,
            brain_url=args.brain_url,
            token=token,
            timeout=args.timeout,
            fail_fast=args.fail_fast,
        )
    except Exception as exc:
        report.add("verify", "failed", str(exc))
        return
    summary = verification.summary
    failed = summary.get("required_failed", 0)
    status = "failed" if failed else ("planned" if args.dry_run else "passed")
    report.add(
        "verify",
        status,
        f"passed={summary.get('passed', 0)} skipped={summary.get('skipped', 0)} required_failed={failed}",
        report=verification.as_dict(),
    )


def _status_from_action(result: Mapping[str, Any], *, planned_status: str) -> str:
    if result.get("errors"):
        return "failed"
    if result.get("applied"):
        return "passed"
    if result.get("planned"):
        return planned_status
    if result.get("skipped"):
        return "skipped"
    return planned_status


def _action_message(result: Mapping[str, Any], label: str) -> str:
    return (
        f"{label}: planned={len(result.get('planned') or [])} "
        f"applied={len(result.get('applied') or [])} "
        f"skipped={len(result.get('skipped') or [])} "
        f"errors={len(result.get('errors') or [])}"
    )


def _should_stop(report: IndustryReport, args: argparse.Namespace) -> bool:
    return bool(args.fail_fast and report.status == "failed")


def _print_payload(payload: Mapping[str, Any], fmt: str) -> None:
    if fmt == "json":
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return
    if "reports" not in payload:
        print(f"orchestrate.py: {payload.get('error', 'unknown error')}", file=sys.stderr)
        return
    print(f"Demo orchestration dry_run={payload.get('dry_run')} ok={payload.get('ok')} elapsed={payload.get('elapsed_seconds')}s")
    for report in payload["reports"]:
        print(f"\n{report['industry']} (org_id={report.get('org_id') or 'unresolved'}) [{report['status']}]")
        for step in report["steps"]:
            print(f"  [{step['status'].upper():7}] {step['name']} - {step['message']}")


if __name__ == "__main__":
    raise SystemExit(main())
