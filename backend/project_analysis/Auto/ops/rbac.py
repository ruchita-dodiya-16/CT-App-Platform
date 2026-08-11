"""RBAC approval hook placeholder for Tier 2 apply.

Default-deny: if RBAC is not configured, approval is denied with a safe
reason string. When integrated with the platform's auth layer, subclass
``AutoFixApprovalPolicy`` and override ``evaluate``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ApprovalResult:
    allowed: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"allowed": self.allowed, "reason": self.reason}


class AutoFixApprovalPolicy:
    """Base RBAC policy for Tier 2 auto-apply approvals.

    Override ``evaluate`` in a subclass to hook into the platform's
    permission system.
    """

    def evaluate(
        self,
        *,
        user_id: str,
        finding_id: str,
        context: dict[str, Any] | None = None,
    ) -> ApprovalResult:
        """Check whether *user_id* may approve *finding_id* for auto-apply.

        Default implementation: deny with safe reason.
        """
        return ApprovalResult(allowed=False, reason="rbac_not_configured")


_RBAC_ENABLED_VAR = "AUTOFIX_ENABLE_TIER2_RBAC"

_policy: AutoFixApprovalPolicy | None = None


def _get_policy() -> AutoFixApprovalPolicy:
    global _policy
    if _policy is None:
        _policy = AutoFixApprovalPolicy()
    return _policy


def set_policy(policy: AutoFixApprovalPolicy) -> None:
    """Replace the global RBAC policy (for testing or integration)."""
    global _policy
    _policy = policy


def can_approve_tier2_apply(
    user_id: str,
    finding_id: str,
    context: dict[str, Any] | None = None,
) -> ApprovalResult:
    """Check whether *user_id* may approve Tier 2 apply for *finding_id*.

    When ``AUTOFIX_ENABLE_TIER2_RBAC`` is not set or ``false``, this
    returns ``allowed=True`` (passthrough to existing behavior).
    When enabled, delegates to the registered ``AutoFixApprovalPolicy``.
    """
    rbac_on = os.getenv(_RBAC_ENABLED_VAR, "").strip().lower() in ("1", "true", "yes")
    if not rbac_on:
        return ApprovalResult(allowed=True, reason="rbac_passthrough")
    return _get_policy().evaluate(user_id=user_id, finding_id=finding_id, context=context)
