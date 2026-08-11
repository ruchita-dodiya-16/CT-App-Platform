"""Probe registry for the AutoFix exploit-replay subsystem.

``get_configured_probes()`` reads ``AUTOFIX_VALIDATOR_PROBES`` (via
``validators.config``) and returns instantiated probe objects.  The default
is ``[NoopProbe()]`` which is always safe for CI.

Unknown probe names in the env var cause a ``ValueError`` at config-parse
time (fail-fast), surfacing misconfiguration before any validation runs.
"""

from __future__ import annotations

from project_analysis.Auto.validators.config import get_probe_names
from project_analysis.Auto.validators.probes.base import ExploitProbe
from project_analysis.Auto.validators.probes.noop_probe import NoopProbe
from project_analysis.Auto.validators.probes.trufflehog_probe import TruffleHogProbe
from project_analysis.Auto.validators.probes.zap_probe import ZAPProbe

_PROBE_REGISTRY: dict[str, type[ExploitProbe]] = {
    "noop": NoopProbe,
    "trufflehog": TruffleHogProbe,
    "zap": ZAPProbe,
}


def get_configured_probes() -> list[ExploitProbe]:
    """Return instantiated probes based on ``AUTOFIX_VALIDATOR_PROBES``.

    ``get_probe_names()`` validates probe names and raises ``ValueError`` for
    any unknown name, so this function inherits that fail-fast behaviour.
    """
    names = get_probe_names()
    return [_PROBE_REGISTRY[name]() for name in names]
