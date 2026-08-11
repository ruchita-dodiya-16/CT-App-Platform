"""Pydantic schemas for the compliance API."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

# ── Enums ───────────────────────────────────────────────────────────


class ComplianceFramework(str, Enum):
    SOC2 = "soc2"
    ISO_27001 = "iso_27001"
    EU_AI_ACT = "eu_ai_act"


class ExportFormat(str, Enum):
    PDF = "pdf"
    JSON = "json"
    CSV = "csv"
    HTML = "html"
    EXECUTIVE = "executive"


# ── Evidence ────────────────────────────────────────────────────────


class ComplianceEvidenceRequest(BaseModel):
    framework: ComplianceFramework
    scope: str = Field(..., description="Scope filter, e.g. repo name or 'org-wide'")
    period: str = Field(..., description="Time period, e.g. '90d' or '2025-Q1'")


class ControlEvidence(BaseModel):
    control_id: str
    control_name: str
    status: str
    evidence_count: int = 0
    coverage_pct: Optional[float] = None
    details: dict[str, Any] = Field(default_factory=dict)


class ComplianceEvidenceResponse(BaseModel):
    framework: str
    scope: str
    period: str
    controls: list[ControlEvidence] = Field(default_factory=list)
    overall_coverage_pct: Optional[float] = None
    generated_at: Optional[datetime] = None


# ── Export ──────────────────────────────────────────────────────────


class ComplianceExportRequest(BaseModel):
    framework: ComplianceFramework
    scope: str
    period: str
    format: ExportFormat = ExportFormat.JSON
    narratives: bool = False
    remediation: bool = False


class ComplianceExportResponse(BaseModel):
    framework: str
    scope: str
    period: str
    format: str
    download_url: Optional[str] = None
    content: Optional[dict[str, Any]] = None
    chain_hash: Optional[str] = None
    generated_at: Optional[datetime] = None


# ── Coverage ────────────────────────────────────────────────────────


class ComplianceCoverageParams(BaseModel):
    """Query params for coverage endpoint — used for documentation only."""

    framework: ComplianceFramework
    since: str = "90d"
    remediation: bool = False
    executive: bool = False


class CoverageControl(BaseModel):
    control_id: str
    control_name: str
    coverage_pct: float
    gap: Optional[str] = None
    remediation: Optional[str] = None


class ComplianceCoverageResponse(BaseModel):
    framework: str
    since: str
    controls: list[CoverageControl] = Field(default_factory=list)
    overall_coverage_pct: Optional[float] = None
    executive_summary: Optional[str] = None
    generated_at: Optional[datetime] = None


# ── Ask (NL query) ──────────────────────────────────────────────────


class ComplianceAskRequest(BaseModel):
    question: str = Field(..., min_length=5, max_length=2000)
    framework: Optional[ComplianceFramework] = None


class ComplianceAskResponse(BaseModel):
    question: str
    answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    framework: Optional[str] = None
    generated_at: Optional[datetime] = None
