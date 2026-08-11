"""Person & Team atoms."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class PersonPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    handle: str  # canonical handle (github / slack / email-local)
    email: EmailStr | None = None
    display_name: str | None = None
    role: str | None = None
    teams: list[str] = Field(default_factory=list)


class PersonAtom(BaseAtom):
    type: Literal[AtomType.PERSON] = AtomType.PERSON
    payload: PersonPayload  # type: ignore[assignment]


class TeamPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    summary: str | None = None
    members: list[str] = Field(default_factory=list)


class TeamAtom(BaseAtom):
    type: Literal[AtomType.TEAM] = AtomType.TEAM
    payload: TeamPayload  # type: ignore[assignment]


__all__ = ["PersonAtom", "PersonPayload", "TeamAtom", "TeamPayload"]
