"""Connect demo industry packs to stored plugin_configs rows.

This module only writes platform connection metadata. It does not call external
providers or run provider-specific push/seed flows.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Mapping

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from demo_seed.realdata.utils import (
    ActionResult,
    DEFAULT_SECRETS_PATH,
    ensure_backend_on_path,
    industry_secrets,
    list_industries,
    load_pack,
    load_secrets,
    mask_secrets,
    non_credential_provider_data,
    pick_first,
    resolve_plugin_assignments,
    secrets_for_assignment,
    setup_logging,
)

logger = logging.getLogger(__name__)


def _access_token(secret: Mapping[str, Any]) -> str | None:
    return pick_first(secret, ("access_token", "token", "bot_token", "pat", "api_key", "system_token"))


def _integration_identifier(secret: Mapping[str, Any], *, industry: str, plugin_id: str) -> str:
    value = pick_first(
        secret,
        (
            "integration_identifier",
            "workspace",
            "workspace_name",
            "team_name",
            "organization",
            "org",
            "cloud_id",
            "account",
        ),
    )
    return str(value or f"{industry}:{plugin_id}")


def _provider_data(secret: Mapping[str, Any], *, assignment: Any) -> dict[str, Any]:
    provider_data = non_credential_provider_data(secret)
    provider_data.setdefault("demo_provider", assignment.provider)

    if assignment.plugin_id == "github" and secret.get("installation_id"):
        installation_id = secret["installation_id"]
        try:
            installation_id = int(installation_id)
        except (TypeError, ValueError):
            pass
        provider_data["installations"] = [
            {
                "installation_id": installation_id,
                "status": "active",
                "account_login": secret.get("account") or secret.get("org") or secret.get("organization"),
            }
        ]

    if assignment.plugin_id in {"atlassian_forge_jira", "atlassian_forge_confluence"}:
        product = "jira" if assignment.plugin_id.endswith("_jira") else "confluence"
        provider_data.setdefault("product", product)
        provider_data.setdefault("installed_products", [product])

    return provider_data


def _config(secret: Mapping[str, Any]) -> dict[str, Any]:
    config = dict(secret.get("config") or {})
    webhook_secret = pick_first(secret, ("webhook_secret", "signing_secret"))
    if webhook_secret:
        byo = dict(config.get("byo") or {})
        byo.setdefault("webhook_secret", webhook_secret)
        config["byo"] = byo
    return config


def _connection_payload(industry: str, assignment: Any, secret: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "plugin_id": assignment.plugin_id,
        "provider": assignment.provider,
        "category": assignment.category,
        "credential_type": str(secret.get("credential_type") or assignment.credential_type),
        "access_token": _access_token(secret),
        "refresh_token": secret.get("refresh_token"),
        "token_scope": secret.get("token_scope") or secret.get("scope"),
        "integration_identifier": _integration_identifier(
            secret,
            industry=industry,
            plugin_id=assignment.plugin_id,
        ),
        "config": _config(secret),
        "provider_data": _provider_data(secret, assignment=assignment),
    }


def connect_industry(industry: str, secrets: Mapping[str, Any], *, dry_run: bool) -> dict[str, Any]:
    pack = load_pack(industry)
    industry_secret = industry_secrets(secrets, industry)
    assignments = resolve_plugin_assignments(pack)
    result = ActionResult(action="connect_plugins", industry=industry, dry_run=dry_run)

    raw_org_id = industry_secret.get("org_id") or (pack.get("org") or {}).get("default_org_id")
    if raw_org_id in (None, ""):
        if dry_run:
            result.skip("resolve_org", "missing org_id/default_org_id")
            org_id = None
        else:
            raise ValueError(f"No org_id configured for industry '{industry}'")
    else:
        org_id = int(raw_org_id)

    planned_payloads: list[dict[str, Any]] = []
    for assignment in assignments:
        secret = secrets_for_assignment(industry_secret, assignment)
        payload = _connection_payload(industry, assignment, secret)
        has_token = bool(payload.get("access_token"))
        planned_payloads.append(payload)
        result.plan(
            "upsert_plugin_config",
            org_id=org_id,
            assignment=assignment.as_dict(),
            credential_present=has_token,
            payload=payload,
        )

    if dry_run:
        return result.as_dict()

    ensure_backend_on_path()
    from database.db import get_db_session
    from database.repositories.plugin_repo import PluginConfigRepository

    with get_db_session() as session:
        repo = PluginConfigRepository(session)
        for payload in planned_payloads:
            row = repo.upsert_connection(
                org_id=int(org_id),
                plugin_id=payload["plugin_id"],
                category=payload["category"],
                credential_type=payload["credential_type"],
                access_token=payload["access_token"],
                refresh_token=payload["refresh_token"],
                token_scope=payload["token_scope"],
                integration_identifier=payload["integration_identifier"],
                config=payload["config"],
                provider_data=payload["provider_data"],
            )
            result.apply(
                "upserted_plugin_config",
                id=row.id,
                org_id=row.org_id,
                plugin_id=row.plugin_id,
                status=row.status,
            )

    return result.as_dict()


def _target_industries(args: argparse.Namespace) -> list[str]:
    if args.all:
        return list_industries()
    if args.industry:
        return [args.industry]
    raise SystemExit("Specify --industry <name> or --all")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upsert demo plugin_configs from secrets.demo.yaml")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--industry", help="Industry pack name, e.g. fintech")
    target.add_argument("--all", action="store_true", help="Process all industry packs")
    parser.add_argument(
        "--secrets-file",
        type=Path,
        default=DEFAULT_SECRETS_PATH,
        help="Path to secrets.demo.yaml",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned upserts without touching the DB")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    setup_logging(args.verbose)
    secrets = load_secrets(args.secrets_file)

    results = []
    for industry in _target_industries(args):
        try:
            results.append(connect_industry(industry, secrets, dry_run=args.dry_run))
        except Exception as exc:
            logger.error("connect failed for %s: %s", industry, exc)
            results.append(
                ActionResult(action="connect_plugins", industry=industry, dry_run=args.dry_run).as_dict()
                | {"errors": [{"step": "connect_industry", "error": str(exc)}]}
            )

    print(json.dumps(mask_secrets({"results": results}), indent=2, sort_keys=True, default=str))
    return 1 if any(item.get("errors") for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
