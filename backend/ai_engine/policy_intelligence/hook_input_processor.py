"""
Hook input processor (Phase 4). Pure structured request — stdlib only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class HookRequest:
    """Normalized hook payload for downstream intent + guidance."""

    user_prompt: str
    org_id: str
    project_id: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def process_hook_input(
    user_prompt: str,
    org_id: str,
    project_id: str,
    metadata: dict[str, Any] | None = None,
) -> HookRequest:
    """Build a stable request object (trim strings, copy metadata)."""
    return HookRequest(
        user_prompt=(user_prompt or "").strip(),
        org_id=(org_id or "").strip(),
        project_id=(project_id or "").strip(),
        metadata=dict(metadata or {}),
    )
