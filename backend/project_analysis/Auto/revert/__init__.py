"""AutoFix Tier-1 revert package.

Provides :class:`AutoFixRevertService` — the authoritative place for
safely reverting a Tier-1 auto-merged change.
"""

from project_analysis.Auto.revert.models import RevertResult, RevertStatus
from project_analysis.Auto.revert.service import AutoFixRevertService

__all__ = ["AutoFixRevertService", "RevertResult", "RevertStatus"]
