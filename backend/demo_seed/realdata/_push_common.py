"""Shared CLI and fixture helpers for real-data provider push modules."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional

from demo_seed.realdata.utils import (
    DEFAULT_EXAMPLE_SECRETS_PATH,
    DEFAULT_SECRETS_PATH,
    HttpClient,
    default_org_id,
    env_or_secret,
    industry_secrets,
    load_pack,
    load_secrets,
    mask_secrets,
    pick_first,
    require,
    resolve_plugin_assignments,
    secrets_for_assignment,
    setup_logging,
)

logger = logging.getLogger(__name__)


def load_cli_secrets(path: Optional[Path], *, dry_run: bool) -> dict[str, Any]:
    """Load secrets, falling back to the example file for dry-run previews."""
    target = path or DEFAULT_SECRETS_PATH
    try:
        return load_secrets(target)
    except FileNotFoundError:
        if dry_run:
            logger.info("secrets file missing; using example placeholders for dry-run")
            return load_secrets(DEFAULT_EXAMPLE_SECRETS_PATH)
        raise


def provider_secret(
    industry: str,
    provider: str,
    *,
    category: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Resolve either global, industry, or plugin-level secrets to one provider."""
    if not secrets:
        return {}
    payload = dict(secrets)
    if "industries" in payload:
        industry_secret = industry_secrets(payload, industry)
    elif "plugins" in payload:
        industry_secret = payload
    else:
        return payload

    resolved_pack = pack or load_pack(industry)
    assignments = resolve_plugin_assignments(resolved_pack)
    for assignment in assignments:
        if assignment.provider == provider or assignment.plugin_id == provider:
            return secrets_for_assignment(industry_secret, assignment)
    for assignment in assignments:
        if assignment.category == category:
            return secrets_for_assignment(industry_secret, assignment)
    return {}


def token_or_placeholder(
    secret: Mapping[str, Any],
    keys: Iterable[str],
    description: str,
    *,
    dry_run: bool,
    env_name: str = "",
) -> str:
    value = pick_first(secret, keys)
    if value:
        return str(value)
    if env_name:
        env_value = env_or_secret(secret, "", env_name)
        if env_value:
            return env_value
    if dry_run:
        return "dry-run-token"
    return require("", description)


def require_unless_dry_run(value: Any, description: str, *, dry_run: bool, default: str = "dry-run") -> str:
    if value not in (None, ""):
        return str(value)
    if dry_run:
        return default
    return require("", description)


def provider_api_base(secret: Mapping[str, Any], default_base: str) -> str:
    return str(secret.get("api_base_url") or secret.get("base_url") or default_base).rstrip("/")


def json_http_client(
    *,
    base_url: str,
    token: str,
    dry_run: bool,
    auth_scheme: str = "Bearer",
    headers: Optional[Mapping[str, str]] = None,
) -> HttpClient:
    auth_value = token if auth_scheme == "raw" else f"{auth_scheme} {token}"
    return HttpClient(
        base_url=base_url,
        dry_run=dry_run,
        headers={
            "Authorization": auth_value,
            "Content-Type": "application/json",
            **dict(headers or {}),
        },
    )


def developer_lookup(pack: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in (pack.get("developers") or {}).get("developers", [])}


def repo_lookup(pack: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in (pack.get("repos") or {}).get("repos", [])}


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def parse_started_at(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if value:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    return datetime.utcnow()


def trace_timestamp(session: Mapping[str, Any], trace: Mapping[str, Any]) -> str:
    started = parse_started_at(session.get("started_at"))
    return (started + timedelta(seconds=int(trace.get("offset_seconds") or 0))).isoformat()


def print_result(result: Mapping[str, Any]) -> None:
    print(json.dumps(mask_secrets(result), indent=2, sort_keys=True, default=str))


def run_cli(
    *,
    provider: str,
    category: str,
    push_func: Callable[..., dict[str, Any]],
    description: str,
) -> int:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--industry", required=True, help="Industry pack name, e.g. fintech")
    parser.add_argument(
        "--secrets-file",
        type=Path,
        default=DEFAULT_SECRETS_PATH,
        help="Path to secrets.demo.yaml",
    )
    parser.add_argument("--dry-run", action="store_true", help="Plan actions without external calls")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    setup_logging(args.verbose)
    try:
        pack = load_pack(args.industry)
        secrets = load_cli_secrets(args.secrets_file, dry_run=args.dry_run)
        secret = provider_secret(args.industry, provider, category=category, pack=pack, secrets=secrets)
        result = push_func(
            args.industry,
            pack=pack,
            secrets=secret,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        result = {
            "provider": provider,
            "industry": args.industry,
            "dry_run": args.dry_run,
            "planned": [],
            "pushed": [],
            "errors": [{"action": "push", "error": str(exc)}],
        }
    print_result(result)
    return 1 if result.get("errors") else 0


def org_id_for_push(pack: Mapping[str, Any], secret: Mapping[str, Any], *, dry_run: bool) -> int:
    if dry_run and not (secret.get("org_id") or (pack.get("org") or {}).get("default_org_id")):
        return 0
    return default_org_id(pack, secret)
