"""Auto-apply, git, and PR utilities for Tier 1 fixes."""

from .apply_patch import PatchApplyResult, apply_patch
from .config import ALLOWED_AUTO_FIX_PATTERNS, DRY_RUN
from .git_manager import GitActionResult, GitManager
from .pr_creator import PRCreateResult, PRCreator

__all__ = [
    "PatchApplyResult",
    "apply_patch",
    "DRY_RUN",
    "ALLOWED_AUTO_FIX_PATTERNS",
    "GitActionResult",
    "GitManager",
    "PRCreateResult",
    "PRCreator",
]
