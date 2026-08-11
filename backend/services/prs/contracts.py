from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


PRSTargetSurface = Literal["ui", "pr_comment", "ci_check", "mcp_tool"]
PRSBand = Literal["ready", "warn", "blocked"]
PRSGateRecommendation = Literal["READY", "NEEDS_REVIEW", "NOT_READY"]
PRSWindow = Literal["7d", "14d", "30d"]
PRSProjectChangesStatus = Literal["open", "merged", "all"]


class PRSIfMergedSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_score_now: float
    project_score_if_merged: float
    delta: float


class PRSPublicListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_ref: str = Field(min_length=16, max_length=4096)
    pr_number: int | None = None
    branch: str | None = None
    change_score: int = Field(ge=0, le=100)
    band: PRSBand
    impact_weight: float = Field(ge=0.0)
    projected_project_score: float = Field(ge=0.0, le=100.0)
    gate_recommendation: PRSGateRecommendation
    top_drivers: list[str] = Field(default_factory=list, max_length=3)
    improvement_actions: list[str] = Field(default_factory=list, max_length=3)
    change_status: str
    last_event_at: datetime


class PRSPublicProjectChangesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    items: list[PRSPublicListItem]
    next_cursor: str | None = None
    count: int = Field(ge=0)
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSPublicProjectSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    org_id: int = Field(ge=1)
    window: PRSWindow
    project_score: float = Field(ge=0.0, le=100.0)
    open_pr_exposure: float = Field(ge=0.0, le=100.0)
    worst_if_merged: float = Field(ge=0.0, le=100.0)
    band_distribution: dict[str, int] = Field(default_factory=dict)
    gate_recommendation_distribution: dict[str, int] = Field(default_factory=dict)
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSPublicProjectTimeseriesItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str
    project_score: float = Field(ge=0.0, le=100.0)
    open_pr_exposure: float = Field(ge=0.0, le=100.0)
    mean_confidence: float = Field(ge=0.0, le=1.0)
    n_changes: int = Field(ge=0)


class PRSPublicProjectTimeseriesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    view: Literal["sprint", "week", "day"]
    items: list[PRSPublicProjectTimeseriesItem] = Field(default_factory=list)
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSPublicPresentationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str
    summary: str = ""
    summary_line: str = ""
    score: int = Field(ge=0, le=100)
    band: PRSBand
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: PRSGateRecommendation
    gate_rationale: str = ""
    top_drivers: list[str] = Field(default_factory=list, max_length=5)
    improvement_actions: list[str] = Field(default_factory=list, max_length=5)
    if_merged: PRSIfMergedSummary | None = None


class PRSPresentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_ref: str = Field(min_length=16, max_length=4096)


class PRSMcpReadinessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int = Field(ge=1)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    change_id: str | None = Field(default=None, min_length=1, max_length=128)
    repo_full_name: str | None = Field(default=None, min_length=3, max_length=500)
    pr_number: int | None = Field(default=None, ge=1)
    base_branch: str | None = Field(default=None, min_length=1, max_length=255)
    head_sha: str | None = Field(default=None, min_length=7, max_length=64)


class PRSMcpReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str | None = None
    pr_number: int | None = None
    branch: str | None = None
    score: int = Field(ge=0, le=100)
    band: PRSBand
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: PRSGateRecommendation
    summary: str = ""
    gate_rationale: str = ""
    top_drivers: list[str] = Field(default_factory=list, max_length=5)
    improvement_actions: list[str] = Field(default_factory=list, max_length=5)
    if_merged: PRSIfMergedSummary | None = None
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSCIGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int = Field(ge=1)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    change_id: str | None = Field(default=None, min_length=1, max_length=128)
    repo_full_name: str | None = Field(default=None, min_length=3, max_length=500)
    pr_number: int | None = Field(default=None, ge=1)
    base_branch: str | None = Field(default=None, min_length=1, max_length=255)
    head_sha: str | None = Field(default=None, min_length=7, max_length=64)
    score_threshold: int | None = Field(default=None, ge=0, le=100)


class PRSCIGateDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    score: int = Field(ge=0, le=100)
    band: PRSBand
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: PRSGateRecommendation
    threshold: int = Field(ge=0, le=100)
    reason: str
    summary: str = ""


class PRSRenderedComment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=6000)
    headline: str
    summary_line: str
