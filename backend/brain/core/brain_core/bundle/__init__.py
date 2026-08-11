"""BrainContextBundle — the typed envelope every Brain-fed feature consumes.

See ``backend/brain/core/brain_core/bundle/context_bundle.py`` and the
plan ``brain-context-contract`` §2 for the rationale and the seven
typed blocks.
"""

from brain_core.bundle.context_bundle import (
    BrainContextBundle,
    BundleSlice,
    BusinessBlock,
    ComplianceBlock,
    HistoryBlock,
    OperatingBlock,
    OwnershipBlock,
    SecurityBlock,
    WorkBlock,
)

__all__ = [
    "BrainContextBundle",
    "BundleSlice",
    "BusinessBlock",
    "ComplianceBlock",
    "HistoryBlock",
    "OperatingBlock",
    "OwnershipBlock",
    "SecurityBlock",
    "WorkBlock",
]
