"""brain_sdk — official Python SDK for Context Brain V1.

Quickstart:

    from brain_sdk import BrainClient
    c = BrainClient("http://brain-api:8080", token=os.environ["BRAIN_JWT"])
    timeline = await c.change("chg_8a2f").timeline()
    report = await c.change("chg_8a2f").verify(action, explain=False)
"""

from brain_sdk.client import AsyncBrainClient, BrainClient
from brain_sdk.errors import BrainError, BrainHttpError, BrainRateLimitError
from brain_sdk.models import (
    AgentSpec,
    AssembleRequest,
    ContextBundle,
    ProposedAction,
    ReadinessSnapshot,
    VerifyReason,
    VerifyResult,
)

__all__ = [
    "AgentSpec",
    "AssembleRequest",
    "AsyncBrainClient",
    "BrainClient",
    "BrainError",
    "BrainHttpError",
    "BrainRateLimitError",
    "ContextBundle",
    "ProposedAction",
    "ReadinessSnapshot",
    "VerifyReason",
    "VerifyResult",
]
