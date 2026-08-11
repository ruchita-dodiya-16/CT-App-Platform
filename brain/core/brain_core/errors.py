"""Typed exceptions for the Brain core. Never use bare `except:` anywhere."""

from __future__ import annotations


class BrainError(Exception):
    """Base for all Brain-raised exceptions."""


class AtomValidationError(BrainError):
    """An atom failed schema or invariant validation."""


class EdgeValidationError(BrainError):
    """An edge failed schema or invariant validation (e.g. org_id mismatch)."""


class SupersessionError(BrainError):
    """An invalid bi-temporal supersession was attempted."""


class TenantIsolationError(BrainError):
    """An operation attempted to cross org_id boundaries."""


class CorroborationError(BrainError):
    """Confidence corroboration math received invalid input."""


class CacheStampedeError(BrainError):
    """Cache single-flight failed in an unexpected way."""


class BudgetExceededError(BrainError):
    """A latency or token budget was exceeded; degraded response is required."""
