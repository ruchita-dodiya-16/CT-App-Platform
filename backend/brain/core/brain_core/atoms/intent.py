"""Intent / IDEPrompt / Discussion / Incident atoms.

Intent is the *origin* of a Change. IDEPrompt is one prompt event. Discussion
captures Slack / chat threads. Incident captures runtime / on-call events.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.threat import Severity
from brain_core.atoms.types import AtomType


class IntentPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    summary: str  # the human-readable description of the intent
    actor: str  # PersonAtom id
    surface: Literal["secure_intent", "ide", "doc", "ticket"] = "secure_intent"
    affected_repos: list[str] = Field(default_factory=list)
    affected_services: list[str] = Field(default_factory=list)
    raw_prompt: str | None = None  # PII-scrubbed before persistence


class IntentAtom(BaseAtom):
    type: Literal[AtomType.INTENT] = AtomType.INTENT
    payload: IntentPayload  # type: ignore[assignment]


class IDEPromptPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    actor: str
    ide_kind: Literal["cursor", "claude_code", "antigravity", "other"]
    prompt_text: str  # already PII-scrubbed
    selected_files: list[str] = Field(default_factory=list)
    accepted: bool | None = None  # populated when feedback arrives


class IDEPromptAtom(BaseAtom):
    type: Literal[AtomType.IDE_PROMPT] = AtomType.IDE_PROMPT
    payload: IDEPromptPayload  # type: ignore[assignment]


class DiscussionPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    channel: str
    actor: str
    body: str  # PII-scrubbed
    thread_root_id: str | None = None
    surface: Literal["slack", "discord", "teams", "github_issue", "jira", "confluence", "other"] = "slack"


class DiscussionAtom(BaseAtom):
    type: Literal[AtomType.DISCUSSION] = AtomType.DISCUSSION
    payload: DiscussionPayload  # type: ignore[assignment]


class IncidentPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    summary: str
    severity: Severity = "high"
    affected_services: list[str] = Field(default_factory=list)
    affected_paths: list[str] = Field(default_factory=list)
    started_at: str
    resolved_at: str | None = None
    runbook_url: str | None = None
    source: Literal["pagerduty", "sentry", "opsgenie", "slack", "manual", "other"] = "manual"


class IncidentAtom(BaseAtom):
    type: Literal[AtomType.INCIDENT] = AtomType.INCIDENT
    payload: IncidentPayload  # type: ignore[assignment]


__all__ = [
    "DiscussionAtom",
    "DiscussionPayload",
    "IDEPromptAtom",
    "IDEPromptPayload",
    "IncidentAtom",
    "IncidentPayload",
    "IntentAtom",
    "IntentPayload",
]
