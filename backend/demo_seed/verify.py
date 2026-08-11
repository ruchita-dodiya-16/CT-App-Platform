"""Post-seed feature coverage verification for demo industry packs.

The harness intentionally stays outside the application import graph: import
tests and no-token dry runs must not require the API, database, Celery, or Brain
services to be running.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

try:
    import yaml
except Exception:  # pragma: no cover - reported at runtime by _load_yaml
    yaml = None  # type: ignore[assignment]


ROOT = Path(__file__).resolve().parents[2]
INDUSTRIES_DIR = Path(__file__).resolve().parent / "industries"
DEFAULT_BASE_URL = "http://localhost:8000"

PLUGIN_IDS = {
    "github": "github",
    "azure_devops": "azure_devops",
    "slack": "slack",
    "jira": "jira",
    "linear": "linear",
    "confluence": "confluence",
    "notion": "notion",
    "cursor": "cursor",
    "claude_code": "claude_code",
}

REQUIRED_PLUGIN_CATEGORIES = ("code", "chat", "tickets", "docs", "ide")


@dataclass
class IndustryPack:
    industry: str
    slug: str
    name: str
    default_org_id: int | None
    plugins: dict[str, str]
    path: Path


@dataclass
class CheckResult:
    id: str
    label: str
    status: str
    message: str
    required: bool = True
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "status": self.status,
            "required": self.required,
            "message": self.message,
            "meta": self.meta,
        }


@dataclass
class OrgReport:
    industry: str
    org_id: int | None
    slug: str
    name: str
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, int]:
        counts = {"passed": 0, "skipped": 0, "failed": 0}
        for check in self.checks:
            counts[check.status] = counts.get(check.status, 0) + 1
        counts["total"] = len(self.checks)
        counts["required_failed"] = sum(1 for c in self.checks if c.required and c.status == "failed")
        return counts

    def as_dict(self) -> dict[str, Any]:
        return {
            "industry": self.industry,
            "org_id": self.org_id,
            "slug": self.slug,
            "name": self.name,
            "summary": self.summary,
            "checks": [c.as_dict() for c in self.checks],
        }


class ApiClient:
    def __init__(self, base_url: str, token: str | None, timeout: float, org_id: int | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.org_id = org_id

    def get(self, path: str, params: dict[str, Any] | None = None) -> tuple[int, Any]:
        merged = dict(params or {})
        if self.org_id is not None and "org_id" not in merged:
            merged["org_id"] = self.org_id
        query = urllib.parse.urlencode({k: v for k, v in merged.items() if v is not None})
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{query}"
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return response.status, _decode_body(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _decode_body(exc.read())


def _decode_body(raw: bytes) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text[:500]}


def _load_yaml(path: Path) -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError("PyYAML is required to read demo industry packs")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} must contain a YAML mapping")
    return data


def _load_pack(industry: str) -> IndustryPack:
    path = INDUSTRIES_DIR / industry / "org.yaml"
    data = _load_yaml(path)
    plugins = data.get("plugins") or {}
    if not isinstance(plugins, dict):
        plugins = {}
    org_id = data.get("default_org_id")
    try:
        org_id = int(org_id) if org_id is not None else None
    except (TypeError, ValueError):
        org_id = None
    return IndustryPack(
        industry=str(data.get("industry") or data.get("id") or industry),
        slug=str(data.get("slug") or industry),
        name=str(data.get("name") or industry),
        default_org_id=org_id,
        plugins={str(k): str(v) for k, v in plugins.items() if v},
        path=path,
    )


def _available_industries() -> list[str]:
    return sorted(p.name for p in INDUSTRIES_DIR.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "org.yaml").exists())


def _load_secrets(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    secret_path = Path(path).expanduser()
    if not secret_path.exists():
        raise RuntimeError(f"Secrets file not found: {secret_path}")
    return _load_yaml(secret_path)


def _lookup_nested_token(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    for key in ("token", "api_token", "auth_token", "platform_token", "jwt"):
        token = value.get(key)
        if token:
            return str(token)
    auth = value.get("auth")
    if isinstance(auth, dict):
        return _lookup_nested_token(auth)
    platform = value.get("platform")
    if isinstance(platform, dict):
        return _lookup_nested_token(platform)
    return None


def _token_for_pack(cli_token: str | None, secrets: dict[str, Any], pack: IndustryPack) -> str | None:
    if cli_token:
        return cli_token
    env_token = os.getenv("DEMO_VERIFY_TOKEN") or os.getenv("CT_AUTH_TOKEN")
    if env_token:
        return env_token
    direct = _lookup_nested_token(secrets)
    if direct:
        return direct
    candidate_keys = [pack.industry, pack.slug]
    if pack.default_org_id is not None:
        candidate_keys.append(str(pack.default_org_id))
    for section_name in ("industries", "orgs", "organizations"):
        section = secrets.get(section_name)
        if not isinstance(section, dict):
            continue
        for key in candidate_keys:
            token = _lookup_nested_token(section.get(key))
            if token:
                return token
    return None


def _is_non_empty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return len(value) > 0
    if isinstance(value, dict):
        if value.get("enabled") is False:
            return False
        if value.get("awaiting_data") is True:
            return False
        for key in (
            "items",
            "projects",
            "plugins",
            "policies",
            "traces",
            "controls",
            "gaps",
            "prs",
            "runs",
            "nodes",
            "edges",
            "recent_assessments",
            "templates",
            "widgets",
            "series",
            "data",
            "results",
            "developers",
            "teams",
            "rows",
        ):
            if key in value and _is_non_empty(value[key]):
                return True
        for key in ("count", "total", "total_count", "total_prs_analyzed", "finding_count", "verified_rows"):
            if key in value:
                try:
                    if int(value[key] or 0) > 0:
                        return True
                except (TypeError, ValueError):
                    pass
        return any(_is_non_empty(v) for v in value.values())
    return False


def _first_list(payload: Any, keys: tuple[str, ...]) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value
    data = payload.get("data")
    if isinstance(data, dict):
        return _first_list(data, keys)
    if isinstance(data, list):
        return data
    return []


def _extract_id(item: Any, keys: tuple[str, ...] = ("id",)) -> str | int | None:
    if not isinstance(item, dict):
        return None
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _disabled_message(payload: Any) -> str | None:
    if isinstance(payload, dict) and payload.get("enabled") is False:
        return str(payload.get("message") or "feature disabled")
    return None


def _http_check(
    client: ApiClient,
    check_id: str,
    label: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    required: bool = True,
    expect: Callable[[Any], bool] = _is_non_empty,
    allow_empty: bool = False,
    skip_statuses: set[int] | None = None,
    feature_optional: bool = False,
) -> tuple[CheckResult, Any]:
    skip_statuses = {401, 403, *(skip_statuses or set())}
    try:
        status, payload = client.get(path, params)
    except (TimeoutError, OSError, urllib.error.URLError) as exc:
        return (
            CheckResult(check_id, label, "failed" if required else "skipped", f"request failed: {exc}", required),
            None,
        )

    if status in skip_statuses:
        return (
            CheckResult(check_id, label, "skipped", f"HTTP {status}: permission/token/feature unavailable", required),
            payload,
        )
    if feature_optional and status in {404, 501, 503}:
        return (
            CheckResult(check_id, label, "skipped", f"HTTP {status}: feature unavailable", required=False),
            payload,
        )
    if status < 200 or status >= 300:
        return (
            CheckResult(check_id, label, "failed" if required else "skipped", f"HTTP {status}: {_short_payload(payload)}", required),
            payload,
        )
    disabled = _disabled_message(payload)
    if disabled:
        return (CheckResult(check_id, label, "skipped", disabled, required=False), payload)
    if allow_empty or expect(payload):
        return (CheckResult(check_id, label, "passed", "healthy non-empty response" if not allow_empty else "endpoint reachable", required), payload)
    return (CheckResult(check_id, label, "failed" if required else "skipped", "response was empty or awaiting data", required), payload)


def _short_payload(payload: Any) -> str:
    if payload is None:
        return "empty response"
    if isinstance(payload, dict):
        detail = payload.get("detail") or payload.get("message") or payload.get("error")
        if detail:
            return str(detail)[:300]
    return json.dumps(payload, default=str)[:300]


def _skip_remote_checks(report: OrgReport, pack: IndustryPack) -> None:
    report.checks.extend(
        [
            CheckResult("auth.token", "Platform token", "skipped", "no token supplied; remote verification skipped", required=False),
            CheckResult("metrics.remote", "Metrics endpoints", "skipped", "no token supplied", required=False),
            CheckResult("governance.remote", "Governance endpoints", "skipped", "no token supplied", required=False),
            CheckResult("projects.remote", "Projects and PR analysis", "skipped", "no token supplied", required=False),
            CheckResult("brain.remote", "Brain surfaces", "skipped", "no token supplied", required=False),
            CheckResult(
                "integrations.remote",
                "Settings integrations",
                "skipped",
                f"expected plugins from pack: {', '.join(_expected_plugins(pack)) or '(none)'}",
                required=False,
            ),
            CheckResult("admin.remote", "Admin overview", "skipped", "no token supplied", required=False),
        ]
    )


def _expected_plugins(pack: IndustryPack) -> list[str]:
    return [PLUGIN_IDS.get(plugin, plugin) for _, plugin in sorted(pack.plugins.items()) if plugin]


def _verify_pack_contract(report: OrgReport, pack: IndustryPack) -> None:
    missing = [category for category in REQUIRED_PLUGIN_CATEGORIES if not pack.plugins.get(category)]
    if missing:
        report.checks.append(
            CheckResult(
                "pack.plugins",
                "Industry plugin assignment",
                "failed",
                f"missing plugin categories: {', '.join(missing)}",
                required=True,
                meta={"plugins": pack.plugins},
            )
        )
        return
    report.checks.append(
        CheckResult(
            "pack.plugins",
            "Industry plugin assignment",
            "passed",
            f"expected plugins: {', '.join(_expected_plugins(pack))}",
            required=True,
            meta={"plugins": pack.plugins},
        )
    )


def _verify_integrations(report: OrgReport, client: ApiClient, pack: IndustryPack, fail_fast: bool) -> bool:
    check, payload = _http_check(client, "integrations.list", "Settings integrations list", "/v1/plugins")
    report.checks.append(check)
    if _should_stop(report, fail_fast):
        return False
    if check.status != "passed":
        return True

    plugins = _first_list(payload, ("plugins",))
    by_id = {str(p.get("id") or p.get("plugin_id") or p.get("key")): p for p in plugins if isinstance(p, dict)}
    for plugin_id in _expected_plugins(pack):
        item = by_id.get(plugin_id)
        if not item:
            report.checks.append(
                CheckResult(
                    f"integrations.{plugin_id}",
                    f"Integration connected: {plugin_id}",
                    "failed",
                    "plugin not returned by /v1/plugins",
                    required=True,
                )
            )
        else:
            connection = item.get("connection") or {}
            connected = bool(connection.get("connected") or connection.get("status") == "connected")
            report.checks.append(
                CheckResult(
                    f"integrations.{plugin_id}",
                    f"Integration connected: {plugin_id}",
                    "passed" if connected else "failed",
                    "connected" if connected else f"status={connection.get('status') or 'not_configured'}",
                    required=True,
                    meta={"connection": connection},
                )
            )
        if _should_stop(report, fail_fast):
            return False
    return True


def _verify_remote_surfaces(
    report: OrgReport,
    client: ApiClient,
    brain_client: ApiClient,
    pack: IndustryPack,
    fail_fast: bool,
) -> None:
    checks: list[tuple[str, str, str, dict[str, Any]]] = [
        ("metrics.engineering", "Engineering metrics dashboard", "/v1/metrics/engineering", {"period_days": 30}),
        ("metrics.spend", "Metrics spend-series widget", "/v1/metrics/spend-series", {"days": 30}),
        ("metrics.developers", "Metrics developers widget", "/v1/metrics/developers", {"limit": 20}),
        ("metrics.teams", "Metrics teams widget", "/v1/metrics/teams", {"limit": 20}),
        ("metrics.pr_lineage", "PR lineage widget", "/v1/metrics/pr-lineage/recent", {"limit": 20}),
        ("metrics.widget_catalog", "Metrics widget catalog", "/v1/metrics/dashboard/widget-catalog", {}),
        ("metrics.templates", "Metrics dashboard templates", "/v1/metrics/dashboard/templates", {}),
        ("metrics.compliance_summary", "Compliance summary widget", "/v1/metrics/compliance/summary", {}),
        ("metrics.trust_score", "Governance trust score widget", "/v1/metrics/governance/trust-score", {}),
        ("metrics.risk_heatmap", "Governance risk heatmap widget", "/v1/metrics/governance/risk-heatmap", {}),
        ("metrics.policy_violations", "Governance policy violations widget", "/v1/metrics/governance/policy-violations", {}),
        ("governance.policies", "Governance policies", "/v1/governance/policies", {}),
        ("governance.traces", "Governance telemetry traces", "/v1/governance/telemetry/traces", {"limit": 20}),
        ("governance.analytics", "Governance telemetry analytics", "/v1/governance/telemetry/analytics", {}),
        ("compliance.gaps", "Compliance gaps", "/v1/metrics/compliance/gaps", {}),
    ]
    for check_id, label, path, params in checks:
        check, _ = _http_check(client, check_id, label, path, params=params)
        report.checks.append(check)
        if _should_stop(report, fail_fast):
            return

    project_id = _verify_projects(report, client, brain_client, fail_fast)
    if _should_stop(report, fail_fast):
        return
    _verify_brain(report, client, project_id, fail_fast)
    if _should_stop(report, fail_fast):
        return
    if not _verify_integrations(report, client, pack, fail_fast):
        return
    _verify_admin(report, client)


def _verify_projects(report: OrgReport, client: ApiClient, brain_client: ApiClient, fail_fast: bool) -> int | None:
    check, payload = _http_check(client, "projects.list", "Projects list", "/v1/project-analysis/projects")
    report.checks.append(check)
    if _should_stop(report, fail_fast) or check.status != "passed":
        return None
    projects = _first_list(payload, ("projects", "items"))
    project_id = _extract_id(projects[0]) if projects else None
    if project_id is None:
        report.checks.append(CheckResult("projects.first", "First project id", "failed", "project list had no usable id"))
        return None

    project_paths = [
        ("projects.baseline", "Project baseline presence", f"/v1/project-analysis/projects/{project_id}/baseline/latest", {}, lambda p: isinstance(p, dict) and _is_non_empty(p.get("baseline"))),
        ("projects.prs", "Project PR analysis runs", f"/v1/project-analysis/projects/{project_id}/prs", {"page_size": 20}, lambda p: _is_non_empty(_first_list(p, ("prs", "items")))),
        ("projects.pr_summary", "Project PR analysis summary", f"/v1/project-analysis/projects/{project_id}/pr-analysis/summary", {}, lambda p: isinstance(p, dict) and (_is_non_empty(p.get("latest_baseline")) or int(p.get("total_prs_analyzed") or 0) > 0)),
        ("projects.runs", "Project run history", f"/v1/project-analysis/projects/{project_id}/runs", {"limit": 20}, _is_non_empty),
        ("projects.runs_summary", "Project run summary", f"/v1/project-analysis/projects/{project_id}/runs/summary", {}, _is_non_empty),
    ]
    for check_id, label, path, params, expect in project_paths:
        check, _ = _http_check(client, check_id, label, path, params=params, expect=expect)
        report.checks.append(check)
        if _should_stop(report, fail_fast):
            return int(project_id)

    readiness_path = f"/v2/projects/{project_id}/readiness"
    check, _ = _http_check(
        brain_client,
        "brain.project_readiness",
        "Brain project readiness",
        readiness_path,
        params={"window": "14d"},
        required=False,
        feature_optional=True,
    )
    report.checks.append(check)
    return int(project_id)


def _verify_brain(report: OrgReport, client: ApiClient, project_id: int | None, fail_fast: bool) -> None:
    check, payload = _http_check(
        client,
        "brain.changes",
        "Brain changes list",
        "/v1/governance/changes",
        params={"limit": 20},
        feature_optional=True,
    )
    report.checks.append(check)
    if _should_stop(report, fail_fast):
        return
    changes = _first_list(payload, ("items", "changes")) if check.status == "passed" else []
    change_id = _extract_id(changes[0], ("change_id", "id")) if changes else None

    graph_check, _ = _http_check(
        client,
        "brain.graph_overview",
        "Brain graph overview",
        "/v1/governance/changes/graph/overview",
        params={"limit": 120},
        feature_optional=True,
    )
    report.checks.append(graph_check)
    if _should_stop(report, fail_fast):
        return

    queue_check, _ = _http_check(
        client,
        "brain.review_queue",
        "Brain review queue",
        "/v1/governance/review-queue",
        params={"status": "pending", "limit": 100},
        required=False,
        feature_optional=True,
    )
    report.checks.append(queue_check)
    if _should_stop(report, fail_fast):
        return

    if project_id is not None:
        project_graph, _ = _http_check(
            client,
            "brain.project_graph",
            "Brain project graph",
            f"/v1/governance/projects/{project_id}/graph",
            params={"limit": 300},
            required=False,
            feature_optional=True,
        )
        report.checks.append(project_graph)
        if _should_stop(report, fail_fast):
            return

    if not change_id:
        report.checks.append(
            CheckResult(
                "brain.change_detail",
                "Brain change detail/timeline/graph",
                "skipped" if check.status == "skipped" else "failed",
                "no change id available from Brain changes list",
                required=check.status != "skipped",
            )
        )
        return

    for check_id, label, path in (
        ("brain.change_detail", "Brain change detail", f"/v1/governance/changes/{change_id}"),
        ("brain.timeline", "Brain change timeline", f"/v1/governance/changes/{change_id}/timeline"),
        ("brain.change_graph", "Brain change graph", f"/v1/governance/changes/{change_id}/graph"),
        ("brain.readiness_gate", "Brain change readiness gate", f"/v1/governance/changes/{change_id}/readiness-gate"),
    ):
        check, _ = _http_check(client, check_id, label, path, feature_optional=True)
        report.checks.append(check)
        if _should_stop(report, fail_fast):
            return


def _verify_admin(report: OrgReport, client: ApiClient) -> None:
    version_check, _ = _http_check(
        client,
        "admin.version",
        "Admin/version overview",
        "/v1/admin/version",
        required=False,
        allow_empty=False,
    )
    report.checks.append(version_check)
    rate_check, _ = _http_check(
        client,
        "admin.rate_limits",
        "Admin rate-limit overview",
        "/v1/admin/rate-limits",
        required=False,
        skip_statuses={404},
    )
    report.checks.append(rate_check)


def _should_stop(report: OrgReport, fail_fast: bool) -> bool:
    return fail_fast and any(c.required and c.status == "failed" for c in report.checks)


def verify_pack(
    pack: IndustryPack,
    *,
    org_id_override: int | None,
    base_url: str,
    brain_url: str | None,
    token: str | None,
    timeout: float,
    fail_fast: bool,
) -> OrgReport:
    org_id = org_id_override if org_id_override is not None else pack.default_org_id
    report = OrgReport(pack.industry, org_id, pack.slug, pack.name)
    _verify_pack_contract(report, pack)
    if _should_stop(report, fail_fast):
        return report
    if not token:
        _skip_remote_checks(report, pack)
        return report

    client = ApiClient(base_url, token, timeout, org_id)
    brain_client = ApiClient(brain_url or base_url, token, timeout, org_id)
    _verify_remote_surfaces(report, client, brain_client, pack, fail_fast)
    return report


def _print_text(reports: list[OrgReport]) -> None:
    for report in reports:
        summary = report.summary
        print(f"\n{report.name} ({report.industry}, org_id={report.org_id or 'token-default'})")
        print(
            f"  passed={summary.get('passed', 0)} skipped={summary.get('skipped', 0)} "
            f"failed={summary.get('failed', 0)} required_failed={summary.get('required_failed', 0)}"
        )
        for check in report.checks:
            required = "required" if check.required else "optional"
            print(f"  [{check.status.upper():7}] {check.id} ({required}) - {check.message}")


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify demo seed feature coverage for industry packs.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--industry", help="Industry pack to verify, e.g. fintech")
    target.add_argument("--all", action="store_true", help="Verify every industry pack with an org.yaml")
    parser.add_argument("--org-id", type=int, help="Override org id for the selected pack(s)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"Platform API base URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--brain-url", help="Brain or platform base URL for /v2 readiness checks (default: --base-url)")
    parser.add_argument("--token", help="Bearer token for platform API calls")
    parser.add_argument("--secrets-file", help="YAML file containing platform tokens")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="Report output format")
    parser.add_argument("--fail-fast", action="store_true", help="Stop an org after the first failed required check")
    parser.add_argument("--timeout", type=float, default=8.0, help="HTTP timeout in seconds")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv or sys.argv[1:])
    try:
        secrets = _load_secrets(args.secrets_file)
        industries = _available_industries() if args.all else [args.industry]
        reports: list[OrgReport] = []
        started = time.time()
        for industry in industries:
            pack = _load_pack(industry)
            token = _token_for_pack(args.token, secrets, pack)
            reports.append(
                verify_pack(
                    pack,
                    org_id_override=args.org_id,
                    base_url=args.base_url,
                    brain_url=args.brain_url,
                    token=token,
                    timeout=args.timeout,
                    fail_fast=args.fail_fast,
                )
            )
        failed = sum(report.summary["required_failed"] for report in reports)
        payload = {
            "ok": failed == 0,
            "required_failed": failed,
            "elapsed_seconds": round(time.time() - started, 2),
            "reports": [report.as_dict() for report in reports],
        }
        if args.format == "json":
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            _print_text(reports)
            print(f"\nOverall: {'ok' if failed == 0 else 'failed'} (required_failed={failed})")
        return 1 if failed else 0
    except Exception as exc:
        if args.format == "json":
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        else:
            print(f"verify.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
