"""LLM layer configuration loaded from environment variables.

Defaults:
- AUTOFIX_LLM_ENABLED defaults to 1 (enabled); set to 0 to disable
- AUTOFIX_LLM_PROVIDER defaults to "fake" (no real calls)
- No network access required when provider=fake
- AUTOFIX_LLM_ANTHROPIC_MODEL: model used when provider=litellm and no explicit model
  is set. Default: claude-3-5-sonnet-20241022 (Anthropic Sonnet via LiteLLM).
  Gemini and other non-Anthropic providers are not supported for AutoFix patch generation.

Production requirements:
- Set AUTOFIX_LLM_PROVIDER=litellm (or ensure ANTHROPIC_API_KEY is present).
- AUTOFIX_LLM_PROVIDER=fake is only allowed in tests or when
  AUTOFIX_ALLOW_FAKE_IN_PRODUCTION=1 is explicitly set (for local dev without API key).
- If fake is detected in a non-test context a loud diagnostic is emitted so the
  misconfiguration is immediately visible in logs.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_ALLOWED_PROVIDERS = {"fake", "litellm"}
_DEFAULT_MAX_TOKENS = 20_000
_DEFAULT_MAX_COST_USD = 1.00
_DEFAULT_TIMEOUT_SECONDS = 60
_DEFAULT_MAX_CANDIDATES = 3
_DEFAULT_MAX_REPAIR_ROUNDS = 3

# Default Anthropic Claude Sonnet model name for LiteLLM routing.
# Can be overridden via AUTOFIX_LLM_ANTHROPIC_MODEL.
# Gemini/OpenAI models must NOT be used for AutoFix patch or simulation agents.
AUTOFIX_ANTHROPIC_SONNET_DEFAULT = "claude-sonnet-4-20250514"


def normalize_litellm_model(model: str) -> str:
    """Ensure LiteLLM receives a provider-qualified model id.

    LiteLLM requires ``anthropic/<model>`` (not bare ``claude-...``).  Bare
    names fail immediately with ``LLM Provider NOT provided`` before any API call.
    """
    cleaned = (model or "").strip()
    if not cleaned:
        cleaned = AUTOFIX_ANTHROPIC_SONNET_DEFAULT
    if "/" in cleaned:
        return cleaned
    if cleaned.startswith("claude-"):
        return f"anthropic/{cleaned}"
    return cleaned


def _is_test_environment() -> bool:
    """Return True when running under pytest or in an explicitly flagged test context."""
    # pytest sets PYTEST_CURRENT_TEST; also check the common TESTING / CI_TEST flags.
    return bool(
        os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("TESTING", "").strip().lower() in {"1", "true", "yes"}
        or os.environ.get("CI_TEST", "").strip().lower() in {"1", "true", "yes"}
    )


def validate_production_provider(provider: str) -> None:
    """Emit a loud diagnostic when the fake provider is used outside tests.

    In production, AUTOFIX_LLM_PROVIDER must be 'litellm' (pointing to
    Anthropic Claude Sonnet).  Using 'fake' in production means no real patches
    are generated — findings silently receive placeholder patches.

    Set AUTOFIX_ALLOW_FAKE_IN_PRODUCTION=1 to suppress this warning in local
    development environments that intentionally lack an API key.
    """
    if provider != "fake":
        return
    if _is_test_environment():
        return
    allow_fake = os.environ.get("AUTOFIX_ALLOW_FAKE_IN_PRODUCTION", "").strip().lower()
    if allow_fake in {"1", "true", "yes"}:
        logger.info(
            "AutoFix LLM: fake provider in use (AUTOFIX_ALLOW_FAKE_IN_PRODUCTION=1). No real patches will be generated."
        )
        return
    # Not a test, not explicitly allowed — emit a strong warning.
    logger.warning(
        "AutoFix LLM MISCONFIGURATION: provider='fake' is active outside a test "
        "environment. Set AUTOFIX_LLM_PROVIDER=litellm and ensure ANTHROPIC_API_KEY "
        "is present to enable real patch generation. "
        "To suppress this warning in local dev, set AUTOFIX_ALLOW_FAKE_IN_PRODUCTION=1. "
        "Current run will produce placeholder patches only — findings will NOT be fixed."
    )


@dataclass
class LLMConfig:
    """All LLM layer settings, loaded from environment at runtime."""

    enabled: bool
    provider: str
    model: str
    max_candidates: int
    max_repair_rounds: int
    max_tokens_per_run: int
    max_cost_usd: float
    timeout_seconds: int
    prompt_dir: Path | None
    record_fixtures: bool

    @classmethod
    def from_env(cls) -> "LLMConfig":
        enabled = os.environ.get("AUTOFIX_LLM_ENABLED", "1").strip().lower() not in {"0", "false", "no"}
        provider = os.environ.get("AUTOFIX_LLM_PROVIDER", "fake").strip().lower()
        if provider not in _ALLOWED_PROVIDERS:
            provider = "fake"
        model = os.environ.get("AUTOFIX_LLM_MODEL", "").strip()
        # When using the real provider and no explicit model is set, default to
        # the Anthropic Sonnet model. AUTOFIX_LLM_ANTHROPIC_MODEL allows
        # overriding to a different Claude version without changing source.
        if provider == "litellm":
            if not model:
                model = (
                    os.environ.get("AUTOFIX_LLM_ANTHROPIC_MODEL", AUTOFIX_ANTHROPIC_SONNET_DEFAULT).strip()
                    or AUTOFIX_ANTHROPIC_SONNET_DEFAULT
                )
            model = normalize_litellm_model(model)
        max_candidates = _safe_int(os.environ.get("AUTOFIX_LLM_MAX_CANDIDATES", ""), _DEFAULT_MAX_CANDIDATES)
        max_candidates = max(1, min(10, max_candidates))
        max_repair_rounds = _safe_int(os.environ.get("AUTOFIX_LLM_MAX_REPAIR_ROUNDS", ""), _DEFAULT_MAX_REPAIR_ROUNDS)
        max_repair_rounds = max(0, min(5, max_repair_rounds))
        max_tokens_per_run = _safe_int(os.environ.get("AUTOFIX_LLM_MAX_TOKENS_PER_RUN", ""), _DEFAULT_MAX_TOKENS)
        max_tokens_per_run = max(1000, max_tokens_per_run)
        max_cost_usd = _safe_float(os.environ.get("AUTOFIX_LLM_MAX_COST_USD_PER_RUN", ""), _DEFAULT_MAX_COST_USD)
        max_cost_usd = max(0.0, max_cost_usd)
        timeout_seconds = _safe_int(os.environ.get("AUTOFIX_LLM_TIMEOUT_SECONDS", ""), _DEFAULT_TIMEOUT_SECONDS)
        timeout_seconds = max(5, timeout_seconds)
        prompt_dir_str = os.environ.get("AUTOFIX_LLM_PROMPT_DIR", "").strip()
        prompt_dir = Path(prompt_dir_str) if prompt_dir_str else None
        record_fixtures = os.environ.get("AUTOFIX_LLM_RECORD_FIXTURES", "0").strip().lower() in {"1", "true", "yes"}
        # Emit production diagnostic when fake provider is used outside tests.
        if enabled:
            validate_production_provider(provider)
            if provider == "litellm":
                _validate_anthropic_credentials()
        return cls(
            enabled=enabled,
            provider=provider,
            model=model,
            max_candidates=max_candidates,
            max_repair_rounds=max_repair_rounds,
            max_tokens_per_run=max_tokens_per_run,
            max_cost_usd=max_cost_usd,
            timeout_seconds=timeout_seconds,
            prompt_dir=prompt_dir,
            record_fixtures=record_fixtures,
        )

    @classmethod
    def disabled(cls) -> "LLMConfig":
        """Return an explicitly-disabled config (safe default for tests)."""
        return cls(
            enabled=False,
            provider="fake",
            model="",
            max_candidates=_DEFAULT_MAX_CANDIDATES,
            max_repair_rounds=_DEFAULT_MAX_REPAIR_ROUNDS,
            max_tokens_per_run=_DEFAULT_MAX_TOKENS,
            max_cost_usd=_DEFAULT_MAX_COST_USD,
            timeout_seconds=_DEFAULT_TIMEOUT_SECONDS,
            prompt_dir=None,
            record_fixtures=False,
        )

    @classmethod
    def for_tests(cls, **overrides: object) -> "LLMConfig":
        """Deterministic fake config for tests.  No env reads, no network."""
        base = cls(
            enabled=True,
            provider="fake",
            model="fake-model",
            max_candidates=3,
            max_repair_rounds=3,
            max_tokens_per_run=_DEFAULT_MAX_TOKENS,
            max_cost_usd=_DEFAULT_MAX_COST_USD,
            timeout_seconds=_DEFAULT_TIMEOUT_SECONDS,
            prompt_dir=None,
            record_fixtures=False,
        )
        for k, v in overrides.items():
            object.__setattr__(base, k, v)
        return base


def _safe_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _validate_anthropic_credentials() -> None:
    """Emit diagnostic when litellm provider is enabled without Anthropic credentials."""
    if _is_test_environment():
        return
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    has_litellm = bool(os.environ.get("LITELLM_API_KEY", "").strip())
    if has_key or has_litellm:
        return
    logger.warning(
        "AutoFix LLM: provider=litellm but ANTHROPIC_API_KEY (or LITELLM_API_KEY) is not set. "
        "Patch and simulation calls will fail until credentials are configured."
    )


def _safe_float(value: str, default: float) -> float:
    try:
        return float(value)
    except (ValueError, TypeError):
        return default
