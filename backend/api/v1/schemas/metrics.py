"""Pydantic schemas for AI Engineering Metrics API (Phase 2 + Phase 3).

Covers all 13 GET endpoints + PR lineage response models +
dashboard preferences + widget catalog (Phase 3).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

# ── Shared / Common ──────────────────────────────────────────────


class PeriodFilter(BaseModel):
    """Query params for period-based metric requests."""

    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None


class MetricBreakdownItem(BaseModel):
    key: str
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    trace_count: int = 0
    pct_of_total: float = 0.0


# ── Category Responses ───────────────────────────────────────────


class QualityDelta(BaseModel):
    revert_rate_ai: float = 0.0
    revert_rate_manual: float = 0.0


class ImpactInsightsResponse(BaseModel):
    prs_ai_assisted: int = 0
    prs_manual: int = 0
    total_traces: int = 0
    agent_contribution_pct: float = 0.0
    quality_delta: QualityDelta = Field(
        default_factory=QualityDelta,
    )
    estimated_hours_saved: float = 0.0
    estimated_cost_saved_usd: float = 0.0
    developer_hourly_rate_usd: Optional[float] = None


class WorkflowInsightsResponse(BaseModel):
    intent_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    mode_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    background_agent_traces: int = 0


class SpendInsightsResponse(BaseModel):
    group_by: str = "model"
    total_cost_usd: float = 0.0
    breakdown: List[MetricBreakdownItem] = Field(
        default_factory=list,
    )


class SpendBucket(BaseModel):
    date: str
    cost_usd: float = 0.0


class SpendTimeSeriesResponse(BaseModel):
    buckets: List[SpendBucket] = Field(default_factory=list)
    total_cost_usd: float = 0.0


class TaskUsageResponse(BaseModel):
    event_type_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    total_events: int = 0


class AcceptanceRateResponse(BaseModel):
    ide_acceptance_rate: float = 0.0
    outcome_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    code_attributions_total: int = 0
    code_survival_30d_rate: float = 0.0


class ReviewOriginStats(BaseModel):
    pr_count: int = 0
    avg_review_hours: float = 0.0


class ReviewTimeResponse(BaseModel):
    ai: Optional[ReviewOriginStats] = None
    manual: Optional[ReviewOriginStats] = None


class DefectOriginStats(BaseModel):
    total_prs: int = 0
    reverted_prs: int = 0
    defect_rate: float = 0.0


class DefectRateResponse(BaseModel):
    ai: Optional[DefectOriginStats] = None
    manual: Optional[DefectOriginStats] = None


class SurvivalWindowStats(BaseModel):
    total: int = 0
    survived: int = 0
    rate: float = 0.0


class CodeTurnoverResponse(BaseModel):
    ai_code_survival: Dict[str, SurvivalWindowStats] = Field(default_factory=dict)


class FeatureVelocityItem(BaseModel):
    feature_tag: str
    trace_count: int = 0
    total_cost_usd: float = 0.0
    duration_hours: Optional[float] = None


class FeatureVelocityResponse(BaseModel):
    features: List[FeatureVelocityItem] = Field(
        default_factory=list,
    )
    total_features: int = 0


class LeadTimeResponse(BaseModel):
    avg_lead_time_hours: float = 0.0
    deployed_pr_count: int = 0


class CostPerFeatureItem(BaseModel):
    feature_tag: str
    dev_cost_usd: float = 0.0
    fix_cost_usd: float = 0.0
    total_cost_usd: float = 0.0
    trace_count: int = 0


class CostPerFeatureResponse(BaseModel):
    features: List[CostPerFeatureItem] = Field(
        default_factory=list,
    )


class PrePRMetricsResponse(BaseModel):
    trace_count: int = 0
    total_spend_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    session_count: int = 0
    retry_rate: float = 0.0
    intent_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )


class PostPRMetricsResponse(BaseModel):
    trace_count: int = 0
    total_spend_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    intent_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    fix_pr_count: int = 0
    enhancement_pr_count: int = 0
    total_fix_cost_usd: float = 0.0
    time_to_first_fix_hours: Optional[float] = None


# ── PR Lineage (defined before FeatureDetail) ────────────────────


class PRLineageLinkResponse(BaseModel):
    child_pr_id: int
    child_pr_number: Optional[int] = None
    parent_pr_id: int
    lineage_type: str
    detection_method: str
    confidence: float
    parent_feature_tag: Optional[str] = None
    child_feature_tag: Optional[str] = None
    created_at: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


class PRLineageChainResponse(BaseModel):
    feature_tag: str
    links: List[PRLineageLinkResponse] = Field(
        default_factory=list,
    )
    total_cost: Optional[Dict[str, Any]] = None


# ── Composite / Dashboard ────────────────────────────────────────


class EngineeringMetricsResponse(BaseModel):
    """Full dashboard response with all categories."""

    impact: ImpactInsightsResponse = Field(
        default_factory=ImpactInsightsResponse,
    )
    workflow: WorkflowInsightsResponse = Field(
        default_factory=WorkflowInsightsResponse,
    )
    spend: SpendInsightsResponse = Field(
        default_factory=SpendInsightsResponse,
    )
    task_usage: TaskUsageResponse = Field(
        default_factory=TaskUsageResponse,
    )
    acceptance: AcceptanceRateResponse = Field(
        default_factory=AcceptanceRateResponse,
    )
    review_time: ReviewTimeResponse = Field(
        default_factory=ReviewTimeResponse,
    )
    defect_rate: DefectRateResponse = Field(
        default_factory=DefectRateResponse,
    )
    code_turnover: CodeTurnoverResponse = Field(
        default_factory=CodeTurnoverResponse,
    )
    feature_velocity: FeatureVelocityResponse = Field(
        default_factory=FeatureVelocityResponse,
    )
    lead_time: LeadTimeResponse = Field(
        default_factory=LeadTimeResponse,
    )
    cost_per_feature: CostPerFeatureResponse = Field(
        default_factory=CostPerFeatureResponse,
    )
    pre_pr: PrePRMetricsResponse = Field(
        default_factory=PrePRMetricsResponse,
    )
    post_pr: PostPRMetricsResponse = Field(
        default_factory=PostPRMetricsResponse,
    )
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None


# ── Waste Detection ──────────────────────────────────────────────


class WastePatternResponse(BaseModel):
    pattern_name: str
    severity: str
    affected_users: List[str] = Field(
        default_factory=list,
    )
    affected_count: int = 0
    estimated_waste_usd: float = 0.0
    recommendation: str = ""
    details: Dict[str, Any] = Field(
        default_factory=dict,
    )


class WasteReportResponse(BaseModel):
    patterns: List[WastePatternResponse] = Field(
        default_factory=list,
    )
    total_estimated_waste_usd: float = 0.0
    scan_period_start: Optional[datetime] = None
    scan_period_end: Optional[datetime] = None


# ── Developer / Team ─────────────────────────────────────────────


class DeveloperMetricsResponse(BaseModel):
    user_id: int
    trace_count: int = 0
    total_spend_usd: float = 0.0
    session_count: int = 0
    acceptance_rate: float = 0.0
    retry_rate: float = 0.0
    intent_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    model_usage: Dict[str, int] = Field(
        default_factory=dict,
    )
    avg_context_usage_pct: Optional[float] = None


class TeamMetricsResponse(BaseModel):
    team_id: int
    member_count: int = 0
    total_traces: int = 0
    total_spend_usd: float = 0.0
    avg_acceptance_rate: float = 0.0
    top_models: List[Dict[str, Any]] = Field(
        default_factory=list,
    )


# ── Session ──────────────────────────────────────────────────────


class SessionDetailResponse(BaseModel):
    conversation_id: str
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    status: str = "unknown"
    trace_count: int = 0
    total_cost_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    composer_mode: Optional[str] = None
    is_background_agent: Optional[bool] = None
    dominant_intent: Optional[str] = None
    work_category: Optional[str] = None


# ── Feature ──────────────────────────────────────────────────────


class FeatureDetailResponse(BaseModel):
    feature_tag: str
    trace_count: int = 0
    total_cost_usd: float = 0.0
    session_count: int = 0
    user_count: int = 0
    pr_count: int = 0
    intent_distribution: Dict[str, int] = Field(
        default_factory=dict,
    )
    lineage: Optional[PRLineageChainResponse] = None


# ── PR Lifecycle ─────────────────────────────────────────────────


class PRLifecycleResponse(BaseModel):
    pr_number: Optional[int] = None
    branch: str = ""
    pre_pr: PrePRMetricsResponse = Field(
        default_factory=PrePRMetricsResponse,
    )
    post_pr: PostPRMetricsResponse = Field(
        default_factory=PostPRMetricsResponse,
    )
    intent_shift: Dict[str, float] = Field(
        default_factory=dict,
    )
    cost_split: Dict[str, float] = Field(
        default_factory=dict,
    )


# ── Code Attribution ─────────────────────────────────────────────


class CodeAttributionResponse(BaseModel):
    total_attributions: int = 0
    ai_attributions: int = 0
    human_attributions: int = 0
    ai_ratio: float = 0.0
    by_repo: Dict[str, int] = Field(
        default_factory=dict,
    )
    survival_rates: Dict[str, float] = Field(
        default_factory=dict,
    )


# ── Dashboard Preferences (Phase 3) ──────────────────────────────


class WidgetSettingsModel(BaseModel):
    period: Optional[str] = "30d"
    group_by: Optional[str] = None
    filters: Optional[Dict[str, Any]] = None


class WidgetConfigModel(BaseModel):
    id: str
    type: str
    title: str
    size: str = "medium"
    height: str = "default"
    settings: Optional[Dict[str, Any]] = Field(default_factory=dict)
    group_id: Optional[str] = None
    visibility: Optional[Dict[str, Any]] = Field(default_factory=lambda: {"mode": "all"})


class LayoutItemModel(BaseModel):
    i: str
    x: int
    y: int
    w: int
    h: int
    min_w: int = Field(2, alias="minW")
    min_h: int = Field(2, alias="minH")

    class Config:
        populate_by_name = True


class WidgetGroupModel(BaseModel):
    id: str
    title: str
    order: int = 0
    collapsed: bool = False
    visibility: Optional[Dict[str, Any]] = Field(default_factory=lambda: {"mode": "all"})


class DashboardPreferencesRequest(BaseModel):
    dashboard_key: str = "engineering_metrics"
    layout_json: List[Dict[str, Any]] = Field(default_factory=list)
    widgets_json: List[Dict[str, Any]] = Field(default_factory=list)
    groups_json: Optional[List[Dict[str, Any]]] = None
    persona: Optional[str] = None


class DashboardPreferencesResponse(BaseModel):
    id: Optional[int] = None
    dashboard_key: str = "engineering_metrics"
    layout_json: List[Dict[str, Any]] = Field(default_factory=list)
    widgets_json: List[Dict[str, Any]] = Field(default_factory=list)
    groups_json: Optional[List[Dict[str, Any]]] = None
    persona: Optional[str] = None
    is_default: bool = False
    source: str = "personal"
    updated_at: Optional[datetime] = None


# ── Dashboard Views (Dynamic view categories) ─────────────────────


class DashboardViewVisibility(BaseModel):
    roles: List[str] = Field(default_factory=lambda: ["owner", "admin", "manager", "developer", "viewer"])
    member_ids: List[int] = Field(default_factory=list)


class DashboardViewCreateRequest(BaseModel):
    label: str
    scope: str = "personal"
    template_key: Optional[str] = None
    icon: Optional[str] = None
    visibility: Optional[DashboardViewVisibility] = None


class DashboardViewUpdateRequest(BaseModel):
    label: Optional[str] = None
    icon: Optional[str] = None
    sort_order: Optional[int] = None
    visibility: Optional[DashboardViewVisibility] = None


class DashboardViewResponse(BaseModel):
    id: int
    org_id: int
    owner_user_id: Optional[int] = None
    slug: str
    label: str
    icon: Optional[str] = None
    scope: str = "org"
    sort_order: int = 0
    template_key: Optional[str] = None
    visibility_json: Optional[Dict[str, Any]] = None
    created_by: Optional[int] = None
    dashboard_key: str
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class DashboardViewsListResponse(BaseModel):
    org_views: List[DashboardViewResponse] = Field(default_factory=list)
    personal_views: List[DashboardViewResponse] = Field(default_factory=list)
    total: int = 0


# ── Widget Catalog (Phase 3) ──────────────────────────────────────


class WidgetInfoModel(BaseModel):
    summary: str = ""
    benefits: List[str] = Field(default_factory=list)
    key_metrics: List[str] = Field(default_factory=list)
    best_for: str = ""
    data_source: str = ""


class WidgetCatalogItem(BaseModel):
    type: str
    title: str
    description: str
    category: str
    default_size: str = "medium"
    sizes: List[str] = Field(default_factory=list)
    required_permission: str = "metrics:read"
    icon: Optional[str] = None
    info: Optional[WidgetInfoModel] = None
    requires_settings: Optional[Dict[str, str]] = None


class WidgetCatalogResponse(BaseModel):
    widgets: List[WidgetCatalogItem] = Field(default_factory=list)
    total: int = 0


# ── System Templates ──────────────────────────────────────────────


class SystemTemplateResponse(BaseModel):
    key: str
    label: str
    icon: Optional[str] = None
    description: str = ""


class SystemTemplatesResponse(BaseModel):
    templates: List[SystemTemplateResponse] = Field(default_factory=list)
