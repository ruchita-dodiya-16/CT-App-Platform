from __future__ import annotations


class SCAEngineError(Exception):
    """Base error for deterministic SCA processing."""


class SCAUnsupportedEcosystemError(SCAEngineError):
    """Reserved for adapter validation; engine degrades unsupported ecosystems."""


class SCATotalSourceFailureError(SCAEngineError):
    """Raised when every required upstream source fails for a package."""


class SCARegistrySourceError(SCAEngineError):
    """Raised when a registry metadata source fails."""


class SCAOSVSourceError(SCAEngineError):
    """Raised when OSV advisory lookup fails."""
