"""Knowledge atoms — Document / Rfc / Adr / MeetingDecision / Pattern /
Antipattern / LibraryRecommendation.

Together they fill the ``history`` block of :class:`BrainContextBundle`.
They are emitted by ``docs_extractor`` (Confluence / Notion / repo docs)
and ``slack_extractor`` (meeting decisions captured from threads).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class DocumentPayload(BaseModel):
    """A generic knowledge-base document. RFC/ADR specialise via dedicated atoms."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    source: Literal[
        "confluence", "notion", "google_docs", "gitbook", "repo_markdown", "other"
    ] = "repo_markdown"
    url: str | None = None
    summary: str | None = None
    authors: list[str] = Field(default_factory=list)
    published_at: str | None = None
    last_updated_at: str | None = None
    tags: list[str] = Field(default_factory=list)
    linked_files_glob: list[str] = Field(default_factory=list)
    body_excerpt: str | None = None  # PII-scrubbed, first ~2KB


class DocumentAtom(BaseAtom):
    type: Literal[AtomType.DOCUMENT] = AtomType.DOCUMENT
    payload: DocumentPayload  # type: ignore[assignment]


class RfcPayload(BaseModel):
    """A Request for Comments — design document under deliberation/accepted."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rfc_id: str  # repo-local id, e.g. "RFC-014"
    title: str
    status: Literal["draft", "review", "accepted", "rejected", "superseded"] = "draft"
    summary: str | None = None
    authors: list[str] = Field(default_factory=list)
    deciders: list[str] = Field(default_factory=list)
    url: str | None = None
    superseded_by_rfc_id: str | None = None
    linked_files_glob: list[str] = Field(default_factory=list)
    affected_services: list[str] = Field(default_factory=list)
    decision_date: str | None = None


class RfcAtom(BaseAtom):
    type: Literal[AtomType.RFC] = AtomType.RFC
    payload: RfcPayload  # type: ignore[assignment]


class AdrPayload(BaseModel):
    """An Architecture Decision Record — narrower than an RFC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    adr_id: str  # e.g. "ADR-023"
    title: str
    status: Literal["proposed", "accepted", "deprecated", "superseded"] = "accepted"
    summary: str
    context: str | None = None
    decision: str | None = None
    consequences: str | None = None
    deciders: list[str] = Field(default_factory=list)
    decision_date: str | None = None
    url: str | None = None
    superseded_by_adr_id: str | None = None
    linked_files_glob: list[str] = Field(default_factory=list)
    affected_services: list[str] = Field(default_factory=list)
    related_rfcs: list[str] = Field(default_factory=list)


class AdrAtom(BaseAtom):
    type: Literal[AtomType.ADR] = AtomType.ADR
    payload: AdrPayload  # type: ignore[assignment]


class MeetingDecisionPayload(BaseModel):
    """A decision captured from a meeting / Slack thread / standup."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    summary: str
    deciders: list[str] = Field(default_factory=list)
    captured_at: str
    source: Literal["slack", "doc", "video_call", "manual", "other"] = "slack"
    source_url: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    affected_files_glob: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)


class MeetingDecisionAtom(BaseAtom):
    type: Literal[AtomType.MEETING_DECISION] = AtomType.MEETING_DECISION
    payload: MeetingDecisionPayload  # type: ignore[assignment]


class PatternPayload(BaseModel):
    """A canonical good-pattern the IDE/PR critic should encourage."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    summary: str
    rationale: str | None = None
    good_example: str | None = None
    bad_example: str | None = None
    languages: list[str] = Field(default_factory=list)
    linked_files_glob: list[str] = Field(default_factory=list)
    related_adr_ids: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)


class PatternAtom(BaseAtom):
    type: Literal[AtomType.PATTERN] = AtomType.PATTERN
    payload: PatternPayload  # type: ignore[assignment]


class AntipatternPayload(BaseModel):
    """A pattern to flag at PR / IDE / plan_check time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    summary: str
    why_bad: str | None = None
    detection_hint: str | None = None  # regex / AST cue for static detection
    safer_pattern_id: str | None = None  # PatternAtom.id of preferred alternative
    languages: list[str] = Field(default_factory=list)
    related_cwe_id: str | None = None


class AntipatternAtom(BaseAtom):
    type: Literal[AtomType.ANTIPATTERN] = AtomType.ANTIPATTERN
    payload: AntipatternPayload  # type: ignore[assignment]


class LibraryRecommendationPayload(BaseModel):
    """An organisation-blessed library + version pin."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    library: str
    ecosystem: Literal[
        "pypi", "npm", "go", "cargo", "maven", "rubygems", "nuget", "other"
    ]
    recommended_version: str | None = None
    minimum_version: str | None = None
    summary: str | None = None
    enforcement: Literal["block", "warn", "advisory"] = "warn"
    alternatives_blocked: list[str] = Field(default_factory=list)
    rationale: str | None = None
    related_adr_ids: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class LibraryRecommendationAtom(BaseAtom):
    type: Literal[AtomType.LIBRARY_RECOMMENDATION] = AtomType.LIBRARY_RECOMMENDATION
    payload: LibraryRecommendationPayload  # type: ignore[assignment]


__all__ = [
    "AdrAtom",
    "AdrPayload",
    "AntipatternAtom",
    "AntipatternPayload",
    "DocumentAtom",
    "DocumentPayload",
    "LibraryRecommendationAtom",
    "LibraryRecommendationPayload",
    "MeetingDecisionAtom",
    "MeetingDecisionPayload",
    "PatternAtom",
    "PatternPayload",
    "RfcAtom",
    "RfcPayload",
]
