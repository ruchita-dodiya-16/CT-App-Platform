"""Feature flag matrix for the AutoFix subsystem.

Documents every operational flag, its purpose, default, safety impact,
and which D1 task introduced it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FeatureFlag:
    name: str
    env_var: str
    purpose: str
    default: str
    production_recommendation: str
    safety_impact: str
    related_task: str
    behavior_when_disabled: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "env_var": self.env_var,
            "purpose": self.purpose,
            "default": self.default,
            "current_value": self._current(),
            "production_recommendation": self.production_recommendation,
            "safety_impact": self.safety_impact,
            "related_task": self.related_task,
            "behavior_when_disabled": self.behavior_when_disabled,
        }

    def _current(self) -> str:
        return os.getenv(self.env_var, self.default)


_FLAG_REGISTRY: tuple[FeatureFlag, ...] = (
    FeatureFlag(
        name="Dry Run",
        env_var="AUTOFIX_DRY_RUN",
        purpose="Simulate Tier 1/2 apply without actual file changes, git commits, or PRs",
        default="false",
        production_recommendation="false (actual fixes applied)",
        safety_impact="When true, no files are modified; patches are produced but not applied",
        related_task="D1-T5 (engine default)",
        behavior_when_disabled="Patches are applied for real",
    ),
    FeatureFlag(
        name="Allowed Patterns",
        env_var="AUTOFIX_ALLOWED_PATTERNS",
        purpose="Restrict Tier 1 auto-apply to a specific subset of pattern IDs",
        default="(empty = all patterns allowed)",
        production_recommendation="Leave unset to allow all patterns",
        safety_impact="When set, only listed patterns can auto-apply; others downgrade to Tier 2",
        related_task="D1-T5 (default changed to allow-all)",
        behavior_when_disabled="All registered patterns are eligible for Tier 1 auto-apply",
    ),
    FeatureFlag(
        name="Enable Watchdog",
        env_var="AUTOFIX_ENABLE_WATCHDOG",
        purpose="Start a pre-merge watchdog window after opening a PR",
        default="false",
        production_recommendation="true when CI pipelines are available",
        safety_impact="When enabled, monitors CI and can auto-revert failing PRs",
        related_task="D1-T4",
        behavior_when_disabled="No post-PR monitoring; PR stays open until manual review",
    ),
    FeatureFlag(
        name="Watchdog Dry Run",
        env_var="AUTOFIX_WATCHDOG_DRY_RUN",
        purpose="Run watchdog monitors but skip actual PR close/revert",
        default="true",
        production_recommendation="true until watchdog is validated in staging",
        safety_impact="When true, verdicts are computed but PRs are never auto-closed",
        related_task="D1-T5",
        behavior_when_disabled="Watchdog will close PRs on red signals",
    ),
    FeatureFlag(
        name="Enable Context Evidence",
        env_var="AUTOFIX_ENABLE_EVIDENCE",
        purpose="Attach context graph evidence to findings before processing",
        default="false",
        production_recommendation="false (Context Graph not yet available)",
        safety_impact="None (stub returns placeholder)",
        related_task="D1-T2",
        behavior_when_disabled="Evidence summary shows 'context_graph_not_configured'",
    ),
    FeatureFlag(
        name="Fail Fast",
        env_var="AUTOFIX_FAIL_FAST",
        purpose="Stop processing remaining findings after the first failure",
        default="false",
        production_recommendation="false (process all findings)",
        safety_impact="When true, one bad finding stops the entire run",
        related_task="D1-T2",
        behavior_when_disabled="Engine continues after individual finding failures",
    ),
)


@dataclass(frozen=True)
class FeatureFlagMatrix:
    flags: tuple[FeatureFlag, ...] = _FLAG_REGISTRY

    def to_dict(self) -> list[dict[str, Any]]:
        return [f.to_dict() for f in self.flags]

    def get_flag(self, name: str) -> FeatureFlag | None:
        for f in self.flags:
            if f.name == name or f.env_var == name:
                return f
        return None


def get_feature_flags() -> FeatureFlagMatrix:
    """Return the current feature flag matrix."""
    return FeatureFlagMatrix()


def get_feature_flag_docs() -> list[dict[str, Any]]:
    """Return the documentation matrix as a serializable list."""
    return get_feature_flags().to_dict()
