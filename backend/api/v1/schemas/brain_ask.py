"""Pydantic schemas for `POST /v1/brain/ask`.

The Ask-the-Brain endpoint is the universal Q&A surface (plan §4.7). It
accepts a free-text question plus optional context hints, routes the
question to the right assembler strategy (one of the 8 fusion strategies
or the semantic-search fallback), and returns a sourced answer with
typed citations and an audit-chain receipt.

The schemas intentionally allow extra fields on the response shape so
that strategy-specific enrichments (debug traces, fallback chains,
explain payloads when ``explain=true``) can flow through without a
schema bump.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class BrainAskContext(BaseModel):
    """Hint bag the caller can use to anchor the answer.

    Every field is optional; the intent router only uses the ones it
    needs. ``channel`` / ``thread_id`` are used by the Slack transport
    so proactive notifications can render in the right place.
    """

    repo: Optional[str] = Field(None, description="GitHub owner/repo, e.g. acme/web.")
    pr: Optional[int] = Field(None, description="Pull request number.")
    change_id: Optional[str] = Field(None, description="Canonical Brain change_id.")
    channel: Optional[str] = Field(None, description="Slack channel id (Slack transport only).")
    thread_id: Optional[str] = Field(
        None, description="Slack thread_ts (Slack transport only)."
    )
    files: list[str] = Field(default_factory=list, max_length=64)


class BrainAskRequest(BaseModel):
    """Body for `POST /v1/brain/ask`."""

    question: str = Field(..., min_length=2, max_length=4000)
    intent_hint: Optional[str] = Field(
        None,
        description=(
            "Override the intent router. When set, the named strategy is "
            "invoked directly. Use the strategy id (e.g. 'ship_now', "
            "'design_history', 'compliance_evidence', 'slack_qa')."
        ),
    )
    context: BrainAskContext = Field(default_factory=BrainAskContext)
    budget_tokens: int = Field(4000, ge=256, le=32000)
    explain: bool = Field(
        False, description="Return the intent router's decision trace + bundle."
    )


class BrainAskCitation(BaseModel):
    """A single atom cited in the answer.

    ``headline`` is the human-readable summary the agent renders. The
    ``url`` is best-effort: PR / Slack / ADR links when we can derive
    them from the atom payload, ``None`` otherwise. ``atom_id`` is
    *internal* and should never be shown to end users — keep it for
    debugging only.
    """

    model_config = ConfigDict(extra="allow")

    atom_id: str
    headline: str
    url: Optional[str] = None
    type: Optional[str] = None
    confidence: Optional[float] = None


class BrainAskResponse(BaseModel):
    """The Ask-the-Brain envelope.

    Always returns 200 (even on degraded fallback) so that Slack /
    IDE transports can render a friendly "no data" instead of an
    error banner. Failures inside Brain produce ``degraded=True``
    plus an empty ``citations`` list and a soft ``fallback_path``
    explaining which strategy was attempted.
    """

    model_config = ConfigDict(extra="allow")

    answer: str
    strategy_used: str
    intent: str
    citations: list[BrainAskCitation] = Field(default_factory=list)
    confidence: float = 0.0
    degraded: bool = False
    latency_ms: int = 0
    chain_hash: Optional[str] = None
    fallback_path: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    explain: Optional[dict[str, Any]] = None
