"""YAML prompt file loader with version hashing and variable validation.

Prompts are loaded from the llm/prompts/ directory (or an override path).
Variable rendering uses simple {variable} substitution — no eval.
Secret-like values are redacted before rendering.
"""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# Default prompts directory relative to this file
_DEFAULT_PROMPT_DIR = Path(__file__).parent / "prompts"

# Regex for detecting {variable} placeholders
_VARIABLE_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

# Patterns that look like secrets (for redaction)
_SECRET_KEY_PATTERNS = [
    re.compile(r"(?i)(password|secret|api[_-]?key|token|private[_-]?key)\s*[=:]\s*[^\s\n]{8,}"),
    re.compile(r"(?i)(sk-|ghp_|gho_|ghs_|ghu_)[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)-----BEGIN\s+[A-Z ]+PRIVATE KEY-----"),
    re.compile(r"(?i)aws_access_key_id\s*=\s*[A-Z0-9]{16,}"),
]


class PromptLoadError(Exception):
    """Raised when a prompt file cannot be loaded or is malformed."""


class MissingVariableError(PromptLoadError):
    """Raised when required template variables are not provided."""


def load_prompt(name: str, prompt_dir: Path | None = None) -> dict[str, Any]:
    """Load and parse a YAML prompt file by name (without .yaml extension).

    Returns the raw YAML dict for inspection; call render_prompt() to fill variables.
    """
    directory = prompt_dir or _DEFAULT_PROMPT_DIR
    path = directory / f"{name}.yaml"
    if not path.exists():
        raise PromptLoadError(f"Prompt file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise PromptLoadError(f"Cannot read prompt file {path}: {e}") from e
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise PromptLoadError(f"Invalid YAML in prompt file {path}: {e}") from e
    if not isinstance(data, dict):
        raise PromptLoadError(f"Prompt file must be a YAML mapping, got {type(data)}: {path}")
    return data


def prompt_version(name: str, prompt_dir: Path | None = None) -> str:
    """Compute a stable version hash for a prompt file.

    Hash: sha256(file content)[:12].  Changes when prompt content changes.
    """
    directory = prompt_dir or _DEFAULT_PROMPT_DIR
    path = directory / f"{name}.yaml"
    if not path.exists():
        return "unknown"
    content = path.read_text(encoding="utf-8")
    return hashlib.sha256(content.encode()).hexdigest()[:12]


def render_prompt(
    name: str,
    variables: dict[str, Any],
    prompt_dir: Path | None = None,
    *,
    redact_secrets: bool = True,
) -> str:
    """Load a prompt and render it with the provided variables.

    Performs {variable} substitution after optionally redacting secret-like values.
    Raises MissingVariableError if required placeholders are not provided.
    """
    data = load_prompt(name, prompt_dir)
    # Serialize the YAML back to a template string for substitution
    template = yaml.dump(data, default_flow_style=False, allow_unicode=True)

    # Find all placeholders in template
    required_vars = set(_VARIABLE_RE.findall(template))
    missing = required_vars - set(variables.keys())
    if missing:
        raise MissingVariableError(f"Prompt '{name}' requires variables: {sorted(missing)}")

    # Prepare safe values (redact secrets, truncate source code)
    safe_vars = {}
    for k, v in variables.items():
        str_val = _to_str(v)
        if redact_secrets:
            str_val = redact_secret_values(str_val)
        safe_vars[k] = str_val

    rendered = template
    for k, v in safe_vars.items():
        rendered = rendered.replace("{" + k + "}", v)

    return rendered


def detect_missing_variables(name: str, variables: dict[str, Any], prompt_dir: Path | None = None) -> list[str]:
    """Return a list of variable names required by the prompt but not provided."""
    try:
        data = load_prompt(name, prompt_dir)
        template = yaml.dump(data, default_flow_style=False, allow_unicode=True)
        required = set(_VARIABLE_RE.findall(template))
        return sorted(required - set(variables.keys()))
    except PromptLoadError:
        return []


def redact_secret_values(text: str, replacement: str = "[REDACTED]") -> str:
    """Redact patterns that look like secrets in a text string."""
    result = text
    for pat in _SECRET_KEY_PATTERNS:
        result = pat.sub(replacement, result)
    return result


def _to_str(v: Any) -> str:
    """Convert a value to string safely for template rendering."""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        try:
            import json

            return json.dumps(v, default=str, indent=2)[:4000]
        except Exception:
            return str(v)[:4000]
    if isinstance(v, (list, tuple)):
        try:
            import json

            return json.dumps(list(v), default=str)[:2000]
        except Exception:
            return str(v)[:2000]
    return str(v)
