"""
Normalized error hierarchy for the AI runtime layer.

All LLM and agent errors raised by ai_runtime descend from AIRuntimeError.
Business logic catches these, never provider-specific exceptions.
"""

from __future__ import annotations

from typing import Any


class AIRuntimeError(Exception):
    """Base class for all ai_runtime errors."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.context: dict[str, Any] = context or {}


# ---------------------------------------------------------------------------
# LLM Router errors
# ---------------------------------------------------------------------------


class LLMRouterError(AIRuntimeError):
    """Generic error from the LLM router."""


class LLMTimeoutError(LLMRouterError):
    """LLM call timed out."""


class LLMFallbackError(LLMRouterError):
    """All fallback models exhausted without success."""


class LLMRateLimitError(LLMRouterError):
    """Provider rate-limit hit and no fallback available."""


class LLMBudgetExceededError(LLMRouterError):
    """Token/cost budget exceeded."""


class LLMInvalidResponseError(LLMRouterError):
    """Model returned an unparseable or non-conforming response."""


class LLMProviderError(LLMRouterError):
    """Upstream provider returned an error (4xx/5xx)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        provider: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, context=context)
        self.status_code = status_code
        self.provider = provider


# ---------------------------------------------------------------------------
# Configuration errors
# ---------------------------------------------------------------------------


class ProfileNotFoundError(AIRuntimeError):
    """Requested LLM profile does not exist."""


class AliasNotFoundError(AIRuntimeError):
    """Requested model alias is not defined in the active profile."""


class ProfileValidationError(AIRuntimeError):
    """YAML profile failed validation at startup."""


class MissingSecretError(AIRuntimeError):
    """Required environment variable / secret is not set."""


# ---------------------------------------------------------------------------
# Agent runtime errors
# ---------------------------------------------------------------------------


class AgentRuntimeError(AIRuntimeError):
    """Generic agent execution error."""


class AgentTimeoutError(AgentRuntimeError):
    """Agent execution exceeded allowed time."""


class AgentToolError(AgentRuntimeError):
    """A tool call inside an agent failed."""


class AgentOutputError(AgentRuntimeError):
    """Agent produced invalid or missing output."""


class SubagentError(AgentRuntimeError):
    """A sub-agent invocation failed."""


# ---------------------------------------------------------------------------
# Audit errors (non-fatal — never propagated to callers)
# ---------------------------------------------------------------------------


class AuditWriteError(AIRuntimeError):
    """Audit record could not be persisted. Never re-raised to callers."""
