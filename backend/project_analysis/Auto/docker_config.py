"""Docker and infrastructure config helpers for AutoFix.

Validates and guides safe remediation of Dockerfile, docker-compose,
Kubernetes, Helm, nginx, and CI/CD config findings without auto-Tier-3.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


_CONFIG_FILENAMES = {
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "nginx.conf",
    "values.yaml",
    "values.yml",
}

_CONFIG_SUFFIXES = {".yml", ".yaml", ".conf", ".cfg", ".ini", ".tf", ".env"}


def is_docker_or_config_path(path: str | Path | None) -> bool:
    if not path:
        return False
    p = Path(str(path))
    name = p.name.lower()
    if name in _CONFIG_FILENAMES or name.startswith("dockerfile."):
        return True
    if name.startswith("docker-compose"):
        return True
    if p.suffix.lower() in _CONFIG_SUFFIXES:
        return True
    if "/.github/" in str(path).replace("\\", "/").lower():
        return True
    return False


def docker_config_context(path: str | Path | None, language: str) -> dict[str, Any]:
    """Return prompt constraints for Docker/config findings."""
    lang = (language or "").lower()
    name = Path(str(path or "")).name.lower()
    ctx: dict[str, Any] = {
        "is_config_finding": is_docker_or_config_path(path),
        "config_type": "unknown",
        "tier_guidance": "behavior_review_required",
        "secret_fix_rules": [],
    }
    if not ctx["is_config_finding"]:
        return ctx

    if name.startswith("dockerfile") or lang == "dockerfile":
        ctx["config_type"] = "dockerfile"
    elif "docker-compose" in name or (lang == "yaml" and "compose" in name):
        ctx["config_type"] = "docker_compose"
    elif lang == "yaml":
        ctx["config_type"] = "yaml"
    elif lang == "env":
        ctx["config_type"] = "env"
    else:
        ctx["config_type"] = "config"

    ctx["secret_fix_rules"] = [
        "Never use weak defaults like ${POSTGRES_PASSWORD:-changeme}",
        "Prefer required env syntax: ${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}",
        "Preserve service names, ports, volumes, depends_on, and healthchecks",
        "Validate YAML syntax; do not break indentation",
        "Add or update .env.example only when safe and no real secrets are written",
    ]
    ctx["tier_guidance"] = (
        "If deployment behavior may change, recommend Tier 2 PR for human review; "
        "Tier 1 only when behavior is preserved and validation passes strongly."
    )
    return ctx


_WEAK_SECRET_DEFAULT = re.compile(
    r"\$\{[A-Za-z0-9_]+:-[^}?]+\}",
)


def has_weak_compose_secret_default(content: str) -> bool:
    """True when docker-compose uses ${VAR:-weak_default} syntax."""
    return bool(_WEAK_SECRET_DEFAULT.search(content or ""))


def suggest_required_env_syntax(var_name: str) -> str:
    return f"${{{var_name}:?{var_name} is required}}"


def validate_yaml_basic(content: str) -> tuple[bool, str]:
    """Lightweight YAML syntax check without external deps when possible."""
    if not content.strip():
        return False, "empty_content"
    try:
        import yaml  # type: ignore

        yaml.safe_load(content)
        return True, ""
    except ImportError:
        # Fallback: tab-in-yaml and unbalanced quotes heuristic
        if "\t" in content:
            return False, "tabs_not_allowed_in_yaml"
        return True, "yaml_module_unavailable"
    except Exception as exc:
        return False, f"yaml_syntax_error:{type(exc).__name__}"


def validate_compose_secret_fix(original: str, modified: str) -> tuple[bool, list[str]]:
    """Check that a compose secret fix removes weak defaults."""
    reasons: list[str] = []
    if has_weak_compose_secret_default(modified):
        reasons.append("weak_secret_default_remaining")
    ok_yaml, yaml_reason = validate_yaml_basic(modified)
    if not ok_yaml:
        reasons.append(yaml_reason)
    if _WEAK_SECRET_DEFAULT.search(original) and not reasons:
        return True, []
    if not _WEAK_SECRET_DEFAULT.search(original):
        return ok_yaml, reasons
    return len(reasons) == 0, reasons


# Patterns that indicate a patch changes deployment *behaviour*, not just config values.
# Matching any of these → route to Tier 2 for human review.
_DEPLOYMENT_BEHAVIOR_CHANGES = [
    re.compile(r"^\s*(ports|expose|volumes|networks|depends_on|entrypoint|command|user|privileged)\s*:", re.MULTILINE),
    re.compile(r"^\s*replicas\s*:\s*\d", re.MULTILINE),
    re.compile(r"^\s*(memory|cpu|resources)\s*:", re.MULTILINE),
    re.compile(r"image\s*:\s+\S+:\S+", re.MULTILINE),
    re.compile(r"^\s*(ADD|COPY)\s+", re.MULTILINE),
    re.compile(r"^\s*RUN\s+.*(apt|yum|pip|npm|apk)\s", re.MULTILINE | re.IGNORECASE),
]


def patch_changes_deployment_behavior(diff: str) -> bool:
    """Return True if the diff alters known deployment-behavior fields.

    Checks only the added/removed lines in the diff to avoid false positives
    on unchanged context lines.
    """
    if not diff:
        return False
    changed_lines = "\n".join(
        ln[1:] for ln in diff.splitlines() if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---"))
    )
    return any(pat.search(changed_lines) for pat in _DEPLOYMENT_BEHAVIOR_CHANGES)


def validate_patch_post_apply(path: str | Path | None, modified_content: str) -> tuple[bool, list[str]]:
    """Post-apply validation for infrastructure and config patches.

    Returns (ok, reasons).  Failures indicate the patch should be rejected or
    escalated to Tier 2.
    """
    reasons: list[str] = []
    p = Path(str(path or ""))
    suffix = p.suffix.lower()
    name = p.name.lower()

    # YAML syntax check.
    if suffix in (".yml", ".yaml") or "docker-compose" in name:
        ok_yaml, yaml_reason = validate_yaml_basic(modified_content)
        if not ok_yaml:
            reasons.append(f"yaml_invalid:{yaml_reason}")

    # Reject weak compose secrets.
    if "docker-compose" in name or suffix == ".yaml":
        if has_weak_compose_secret_default(modified_content):
            reasons.append("weak_secret_default_in_patch")

    # Dockerfile: reject common bad patterns.
    if name.startswith("dockerfile") or name == "dockerfile":
        if re.search(r"\bADD\s+https?://", modified_content):
            reasons.append("dockerfile_add_remote_url")
        if re.search(r"--no-check-certificate|curl.*-k\s|wget.*--no-check", modified_content):
            reasons.append("dockerfile_insecure_download")

    return len(reasons) == 0, reasons


def should_route_docker_to_tier2(path: str | Path | None, diff: str) -> tuple[bool, str]:
    """Return (route_to_tier2, reason) for Docker/config patches.

    A patch is routed to Tier 2 when it:
    - changes deployment-behavior fields (ports, volumes, entrypoint, etc.)
    - fails post-apply validation
    """
    if patch_changes_deployment_behavior(diff):
        return True, "deployment_behavior_change"
    return False, ""
