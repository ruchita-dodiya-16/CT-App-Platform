"""Provider-agnostic result models for AutoFix revert operations."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class RevertStatus(str, enum.Enum):
    REVERT_PR_OPENED = "revert_pr_opened"
    REVERTED = "reverted"
    ALREADY_REVERTED = "already_reverted"
    FAILED = "failed"


@dataclass
class RevertResult:
    """Structured outcome of :meth:`AutoFixRevertService.revert_tier1_autofix`."""

    status: RevertStatus
    message: str = ""
    revert_pr_url: str = ""
    revert_pr_number: int | None = None
    revert_commit_sha: str = ""
    error_code: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in (RevertStatus.REVERT_PR_OPENED, RevertStatus.REVERTED, RevertStatus.ALREADY_REVERTED)

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "revert_pr_url": self.revert_pr_url,
            "revert_pr_number": self.revert_pr_number,
            "revert_commit_sha": self.revert_commit_sha,
            "message": self.message,
        }

    @staticmethod
    def success_pr(pr_url: str, pr_number: int | None, branch: str = "") -> "RevertResult":
        return RevertResult(
            status=RevertStatus.REVERT_PR_OPENED,
            message=f"Revert PR opened: {pr_url}",
            revert_pr_url=pr_url,
            revert_pr_number=pr_number,
        )

    @staticmethod
    def already_reverted(revert_pr_url: str = "") -> "RevertResult":
        return RevertResult(
            status=RevertStatus.ALREADY_REVERTED,
            message="This AutoFix change was already reverted.",
            revert_pr_url=revert_pr_url,
            error_code="already_reverted",
        )

    @staticmethod
    def failure(message: str, error_code: str = "failed") -> "RevertResult":
        return RevertResult(
            status=RevertStatus.FAILED,
            message=message,
            error_code=error_code,
        )
