"""Shared helpers for the real-data demo push toolkit."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, MutableMapping, Optional

import httpx
import yaml

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
DEMO_SEED_ROOT = BACKEND_ROOT / "demo_seed"
INDUSTRIES_ROOT = DEMO_SEED_ROOT / "industries"
DEFAULT_SECRETS_PATH = DEMO_SEED_ROOT / "secrets.demo.yaml"
DEFAULT_EXAMPLE_SECRETS_PATH = DEMO_SEED_ROOT / "secrets.demo.example.yaml"

SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|password|private[_-]?key|api[_-]?key|authorization|cookie)",
    re.IGNORECASE,
)
DEMO_LABEL = "ct-real-demo"

PLUGIN_ALIASES = {
    "jira": "atlassian_forge_jira",
    "confluence": "atlassian_forge_confluence",
}

PLUGIN_DEFINITIONS: dict[str, dict[str, str]] = {
    "github": {
        "category": "version_control",
        "credential_type": "app_key",
        "display_name": "GitHub",
    },
    "azure_devops": {
        "category": "version_control",
        "credential_type": "oauth",
        "display_name": "Azure DevOps",
    },
    "slack": {
        "category": "chat",
        "credential_type": "bot_token",
        "display_name": "Slack",
    },
    "linear": {
        "category": "ticket_orchestration",
        "credential_type": "oauth",
        "display_name": "Linear",
    },
    "atlassian_forge_jira": {
        "category": "ticket_orchestration",
        "credential_type": "forge_system_token",
        "display_name": "Atlassian Forge - Jira",
    },
    "notion": {
        "category": "knowledge_base",
        "credential_type": "oauth",
        "display_name": "Notion",
    },
    "atlassian_forge_confluence": {
        "category": "knowledge_base",
        "credential_type": "forge_system_token",
        "display_name": "Atlassian Forge - Confluence",
    },
    "cursor": {
        "category": "ide",
        "credential_type": "api_key",
        "display_name": "Cursor",
    },
    "claude_code": {
        "category": "ide",
        "credential_type": "api_key",
        "display_name": "Claude Code",
    },
}

TOKEN_FIELD_KEYS = {
    "access_token",
    "api_key",
    "bot_token",
    "pat",
    "private_key",
    "refresh_token",
    "system_token",
    "token",
}


def ensure_backend_on_path() -> None:
    """Allow direct module execution from repo root or backend/."""
    backend_str = str(BACKEND_ROOT)
    if backend_str not in sys.path:
        sys.path.insert(0, backend_str)


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )


def redact(value: Any) -> Any:
    """Return a copy of *value* with secret-looking fields redacted."""
    if isinstance(value, Mapping):
        return {
            key: ("<redacted>" if SENSITIVE_KEY_RE.search(str(key)) else redact(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact(item) for item in value)
    return value


def mask_secrets(value: Any) -> Any:
    """Public alias for redacting secret-looking fields in structured output."""
    return redact(value)


def safe_log(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    logger.log(level, "%s %s", message, json.dumps(redact(fields), sort_keys=True, default=str))


def load_yaml_file(path: Path, *, optional: bool = False) -> dict[str, Any]:
    if optional and not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in {path}")
    return data


def industry_dir(industry: str) -> Path:
    return INDUSTRIES_ROOT / industry


def list_industries() -> list[str]:
    return sorted(
        path.name
        for path in INDUSTRIES_ROOT.iterdir()
        if path.is_dir() and not path.name.startswith("_") and (path / "org.yaml").exists()
    )


def load_pack(industry: str) -> dict[str, Any]:
    """Load an industry pack according to industries/_base/PACK_SCHEMA.md."""
    root = industry_dir(industry)
    if not root.exists():
        raise FileNotFoundError(f"Industry pack not found: {industry}")

    sessions = []
    sessions_dir = root / "sessions"
    if sessions_dir.exists():
        for session_path in sorted(sessions_dir.glob("*.yaml")):
            session = load_yaml_file(session_path)
            session["_source_file"] = str(session_path.relative_to(DEMO_SEED_ROOT))
            sessions.append(session)

    return {
        "industry": industry,
        "root": root,
        "org": load_yaml_file(root / "org.yaml"),
        "developers": load_yaml_file(root / "developers.yaml", optional=True),
        "repos": load_yaml_file(root / "repos.yaml", optional=True),
        "tickets": load_yaml_file(root / "tickets.yaml", optional=True),
        "docs": load_yaml_file(root / "docs.yaml", optional=True),
        "slack": load_yaml_file(root / "slack.yaml", optional=True),
        "sessions": sessions,
    }


def load_secrets(path: Optional[str | Path] = None) -> dict[str, Any]:
    secrets_path = Path(path) if path else DEFAULT_SECRETS_PATH
    if not secrets_path.exists():
        raise FileNotFoundError(
            f"Secrets file not found: {secrets_path}. Copy secrets.demo.example.yaml and fill real values."
        )
    return load_yaml_file(secrets_path)


def industry_secrets(secrets: Mapping[str, Any], industry: str) -> dict[str, Any]:
    industries = secrets.get("industries") or {}
    if industry not in industries:
        raise KeyError(f"No secrets configured for industry '{industry}'")
    payload = industries[industry] or {}
    if not isinstance(payload, dict):
        raise ValueError(f"Secrets for industry '{industry}' must be a mapping")
    return payload


def plugin_secret(secrets: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    value = secrets.get(plugin_id) or {}
    if not isinstance(value, dict):
        raise ValueError(f"Secrets for plugin '{plugin_id}' must be a mapping")
    return dict(value)


def default_org_id(pack: Mapping[str, Any], secrets: Mapping[str, Any]) -> int:
    org = pack.get("org") or {}
    raw = secrets.get("org_id") or org.get("default_org_id")
    if raw is None:
        raise ValueError(f"No org_id/default_org_id configured for {org.get('id') or 'industry'}")
    return int(raw)


def assigned_provider(pack: Mapping[str, Any], category: str) -> str:
    return str(((pack.get("org") or {}).get("plugins") or {}).get(category) or "").strip()


def normalize_plugin_id(provider: str) -> str:
    """Return the backend plugin id for a pack-facing provider name."""
    value = str(provider or "").strip()
    return PLUGIN_ALIASES.get(value, value)


@dataclass(frozen=True)
class PluginAssignment:
    category: str
    provider: str
    plugin_id: str
    credential_type: str
    display_name: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "provider": self.provider,
            "plugin_id": self.plugin_id,
            "credential_type": self.credential_type,
            "display_name": self.display_name,
        }


def resolve_plugin_assignments(pack: Mapping[str, Any]) -> list[PluginAssignment]:
    """Resolve an industry pack's plugin assignments to backend plugin ids."""
    raw_plugins = ((pack.get("org") or {}).get("plugins") or {})
    if not isinstance(raw_plugins, Mapping):
        raise ValueError("org.plugins must be a mapping")

    assignments: list[PluginAssignment] = []
    for category, provider in raw_plugins.items():
        provider_name = str(provider or "").strip()
        if not provider_name:
            continue
        plugin_id = normalize_plugin_id(provider_name)
        definition = PLUGIN_DEFINITIONS.get(plugin_id)
        if not definition:
            raise ValueError(f"Unsupported demo plugin provider '{provider_name}'")
        assignments.append(
            PluginAssignment(
                category=str(definition["category"]),
                provider=provider_name,
                plugin_id=plugin_id,
                credential_type=str(definition["credential_type"]),
                display_name=str(definition["display_name"]),
            )
        )
    return assignments


def secrets_for_assignment(industry_secret: Mapping[str, Any], assignment: PluginAssignment) -> dict[str, Any]:
    """Return plugin secrets by friendly provider or normalized plugin id."""
    plugins = industry_secret.get("plugins") or {}
    if not isinstance(plugins, Mapping):
        raise ValueError("industry secrets 'plugins' must be a mapping")
    value = plugins.get(assignment.provider)
    if value is None:
        value = plugins.get(assignment.plugin_id)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"Secrets for plugin '{assignment.provider}' must be a mapping")
    return dict(value)


def pick_first(mapping: Mapping[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def non_credential_provider_data(plugin_secret_payload: Mapping[str, Any]) -> dict[str, Any]:
    """Copy provider metadata while keeping token fields out of provider_data."""
    provider_data = copy.deepcopy(plugin_secret_payload.get("provider_data") or {})
    if not isinstance(provider_data, MutableMapping):
        raise ValueError("provider_data must be a mapping when provided")
    for key, value in plugin_secret_payload.items():
        if key in TOKEN_FIELD_KEYS or key in {"config", "provider_data", "scope", "token_scope"}:
            continue
        if key in {"credential_type", "integration_identifier"}:
            continue
        provider_data.setdefault(key, copy.deepcopy(value))
    return dict(provider_data)


def stable_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "demo"


def idempotency_tag(industry: str, provider: str, item_id: str) -> str:
    raw = f"{industry}:{provider}:{item_id}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{DEMO_LABEL}:{industry}:{stable_slug(item_id)}:{digest}"


def demo_headers(tag: str) -> dict[str, str]:
    return {
        "X-CognitivTrust-Demo": DEMO_LABEL,
        "X-CognitivTrust-Demo-Tag": tag,
    }


def compact_text(value: str, limit: int = 280) -> str:
    text = re.sub(r"\s+", " ", (value or "").strip())
    return text[: limit - 3] + "..." if len(text) > limit else text


@dataclass
class PushResult:
    provider: str
    industry: str
    dry_run: bool = False
    planned: list[dict[str, Any]] = field(default_factory=list)
    pushed: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)

    def plan(self, action: str, **fields: Any) -> None:
        self.planned.append({"action": action, **redact(fields)})

    def record(self, action: str, **fields: Any) -> None:
        self.pushed.append({"action": action, **redact(fields)})

    def error(self, action: str, error: Exception | str, **fields: Any) -> None:
        self.errors.append({"action": action, "error": str(error), **redact(fields)})

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "industry": self.industry,
            "dry_run": self.dry_run,
            "planned": self.planned,
            "pushed": self.pushed,
            "errors": self.errors,
        }


@dataclass
class ActionResult:
    """Structured result used by dry-runs and real connector actions."""

    action: str
    industry: str
    dry_run: bool
    planned: list[dict[str, Any]] = field(default_factory=list)
    applied: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)

    def plan(self, step: str, **fields: Any) -> None:
        self.planned.append({"step": step, **redact(fields)})

    def apply(self, step: str, **fields: Any) -> None:
        self.applied.append({"step": step, **redact(fields)})

    def skip(self, step: str, reason: str, **fields: Any) -> None:
        self.skipped.append({"step": step, "reason": reason, **redact(fields)})

    def error(self, step: str, error: Exception | str, **fields: Any) -> None:
        self.errors.append({"step": step, "error": str(error), **redact(fields)})

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "industry": self.industry,
            "dry_run": self.dry_run,
            "planned": self.planned,
            "applied": self.applied,
            "skipped": self.skipped,
            "errors": self.errors,
        }


class HttpClient:
    """Small sync HTTP wrapper with dry-run and redacted error reporting."""

    def __init__(
        self,
        *,
        base_url: str = "",
        headers: Optional[Mapping[str, str]] = None,
        dry_run: bool = False,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = dict(headers or {})
        self.dry_run = dry_run
        self.timeout = timeout

    def request_json(
        self,
        method: str,
        path_or_url: str,
        *,
        json_body: Optional[Mapping[str, Any]] = None,
        params: Optional[Mapping[str, Any]] = None,
        headers: Optional[Mapping[str, str]] = None,
        allowed_status: Iterable[int] = (200, 201, 202, 204),
    ) -> dict[str, Any]:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}{path_or_url}"
        merged_headers = {**self.headers, **dict(headers or {})}
        if self.dry_run:
            return {
                "dry_run": True,
                "method": method.upper(),
                "url": url,
                "json": redact(json_body or {}),
                "params": redact(params or {}),
            }
        with httpx.Client(timeout=self.timeout) as client:
            response = client.request(
                method.upper(),
                url,
                json=json_body,
                params=params,
                headers=merged_headers,
            )
        if response.status_code not in set(allowed_status):
            detail = response.text[:500]
            raise RuntimeError(f"HTTP {response.status_code} for {method.upper()} {url}: {detail}")
        if not response.content:
            return {}
        return response.json()


def env_or_secret(secret: Mapping[str, Any], key: str, env_name: str = "") -> str:
    value = secret.get(key)
    if value:
        return str(value)
    if env_name:
        return os.getenv(env_name, "")
    return ""


def require(value: str, description: str) -> str:
    if not value:
        raise ValueError(f"Missing required {description}")
    return value


def render_pack_summary(pack: Mapping[str, Any]) -> str:
    org = pack.get("org") or {}
    return f"{org.get('name', org.get('id', 'unknown'))} ({org.get('id', 'unknown')})"

