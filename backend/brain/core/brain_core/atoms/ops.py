"""Operations atoms — Deploy / Release / Rollback / Canary / BuildArtifact /
CiRun / RuntimeError / Alert / SloBudget / Performance / Capacity /
FeatureFlag / Postmortem / Runbook / Cost / TimeWindow / OnCall.

Most are emitted by extractors that consume webhook/runtime envelopes
(``raw.git`` workflow_run, ``raw.runtime`` Sentry/PagerDuty/Datadog,
``raw.cloud_audit``, ``raw.infra``). Together they fill the ``operating``
block of :class:`BrainContextBundle` (see plan §3.1).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.threat import Severity
from brain_core.atoms.types import AtomType

DeployState = Literal[
    "pending",
    "in_progress",
    "success",
    "failure",
    "error",
    "queued",
    "inactive",
]


class DeployPayload(BaseModel):
    """A single deployment event. Used by readiness + change_view."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str  # platform-native id (e.g. GitHub deployment id)
    source: Literal[
        "github",
        "argocd",
        "spinnaker",
        "octopus",
        "kubectl",
        "ado",
        "other",
    ] = "github"
    environment: str  # e.g. "production", "staging"
    state: DeployState = "pending"
    service: str | None = None
    repo: str | None = None
    ref: str | None = None  # git ref / tag
    commit_sha: str | None = None
    actor: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    target_url: str | None = None
    rollback_of_deploy_id: str | None = None  # set on rollback events
    canary_id: str | None = None  # CanaryAtom.id when canary preceded
    build_artifact_ids: list[str] = Field(default_factory=list)


class DeployAtom(BaseAtom):
    type: Literal[AtomType.DEPLOY] = AtomType.DEPLOY
    payload: DeployPayload  # type: ignore[assignment]


class ReleasePayload(BaseModel):
    """A versioned release. May map 1:N to deployments."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: Literal["github", "gitlab", "internal", "other"] = "github"
    tag_name: str
    name: str | None = None
    repo: str | None = None
    prerelease: bool = False
    draft: bool = False
    author: str | None = None
    published_at: str | None = None
    notes: str | None = None
    deploy_ids: list[str] = Field(default_factory=list)
    ticket_ids: list[str] = Field(default_factory=list)
    customer_commitment_ids: list[str] = Field(default_factory=list)


class ReleaseAtom(BaseAtom):
    type: Literal[AtomType.RELEASE] = AtomType.RELEASE
    payload: ReleasePayload  # type: ignore[assignment]


class RollbackPayload(BaseModel):
    """Detected when a revert PR / explicit rollback deploy lands."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str | None = None
    service: str | None = None
    reverted_commit_sha: str | None = None
    reverted_pr_number: int | None = None
    deploy_id: str | None = None  # the rollback deployment itself
    actor: str | None = None
    reason: str | None = None
    detected_by: Literal["github_revert_pr", "deployment_label", "manual"] = (
        "github_revert_pr"
    )


class RollbackAtom(BaseAtom):
    type: Literal[AtomType.ROLLBACK] = AtomType.ROLLBACK
    payload: RollbackPayload  # type: ignore[assignment]


class CanaryPayload(BaseModel):
    """A canary deployment. Linked to a parent DeployAtom on promotion."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    deploy_id: str
    repo: str | None = None
    service: str | None = None
    traffic_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    state: Literal["pending", "ramping", "stable", "rolled_back", "promoted"] = (
        "pending"
    )
    promoted_at: str | None = None
    aborted_at: str | None = None
    metric_window_seconds: int | None = None


class CanaryAtom(BaseAtom):
    type: Literal[AtomType.CANARY] = AtomType.CANARY
    payload: CanaryPayload  # type: ignore[assignment]


class BuildArtifactPayload(BaseModel):
    """A built artifact (container image, jar, wheel, sbom file)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    kind: Literal[
        "container_image",
        "tarball",
        "wheel",
        "jar",
        "binary",
        "npm_pkg",
        "sbom",
        "other",
    ] = "container_image"
    digest: str | None = None  # sha256:...
    size_bytes: int | None = None
    repo: str | None = None
    ci_run_id: str | None = None
    registry: str | None = None
    tag: str | None = None
    download_url: str | None = None
    license_ids: list[str] = Field(default_factory=list)


class BuildArtifactAtom(BaseAtom):
    type: Literal[AtomType.BUILD_ARTIFACT] = AtomType.BUILD_ARTIFACT
    payload: BuildArtifactPayload  # type: ignore[assignment]


CiRunStatus = Literal["queued", "in_progress", "success", "failure", "cancelled", "skipped"]


class CiRunPayload(BaseModel):
    """A CI workflow run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: Literal[
        "github_actions", "gitlab_ci", "circleci", "buildkite", "ado_pipelines", "other"
    ] = "github_actions"
    workflow_name: str
    repo: str | None = None
    head_sha: str | None = None
    status: CiRunStatus = "queued"
    conclusion: CiRunStatus | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: int | None = None
    actor: str | None = None
    target_url: str | None = None
    build_artifact_ids: list[str] = Field(default_factory=list)


class CiRunAtom(BaseAtom):
    type: Literal[AtomType.CI_RUN] = AtomType.CI_RUN
    payload: CiRunPayload  # type: ignore[assignment]


class RuntimeErrorPayload(BaseModel):
    """A runtime exception or error event from Sentry / OTel / logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fingerprint: str  # stable hash for grouping (Sentry-issue id)
    title: str
    service: str | None = None
    repo: str | None = None
    path: str | None = None
    severity: Severity = "high"
    summary: str | None = None
    first_seen: str | None = None
    last_seen: str | None = None
    event_count: int = 1
    user_count: int = 0
    source: Literal["sentry", "otel", "datadog", "rollbar", "logs", "other"] = "sentry"
    url: str | None = None


class RuntimeErrorAtom(BaseAtom):
    type: Literal[AtomType.RUNTIME_ERROR] = AtomType.RUNTIME_ERROR
    payload: RuntimeErrorPayload  # type: ignore[assignment]


class AlertPayload(BaseModel):
    """A monitoring alert (Datadog / PagerDuty / Prometheus / Grafana / etc.)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: Literal[
        "pagerduty", "datadog", "prometheus", "grafana", "opsgenie", "newrelic", "other"
    ] = "pagerduty"
    title: str
    service: str | None = None
    severity: Severity = "high"
    state: Literal["triggered", "acknowledged", "resolved"] = "triggered"
    triggered_at: str
    resolved_at: str | None = None
    summary: str | None = None
    runbook_url: str | None = None
    incident_id: str | None = None
    metric: str | None = None
    threshold: str | None = None


class AlertAtom(BaseAtom):
    type: Literal[AtomType.ALERT] = AtomType.ALERT
    payload: AlertPayload  # type: ignore[assignment]


class SloBudgetPayload(BaseModel):
    """Error-budget snapshot for an SLO."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    slo_name: str
    service: str
    objective_pct: float = Field(..., ge=0.0, le=100.0)  # e.g. 99.9
    window: str  # e.g. "30d"
    remaining_pct: float = Field(..., ge=-100.0, le=100.0)  # may be negative if burned
    burn_rate: float | None = None
    burned_at: str | None = None
    source: Literal["sli_sdk", "datadog", "nobl9", "lightstep", "other"] = "datadog"


class SloBudgetAtom(BaseAtom):
    type: Literal[AtomType.SLO_BUDGET] = AtomType.SLO_BUDGET
    payload: SloBudgetPayload  # type: ignore[assignment]


class PerformancePayload(BaseModel):
    """A perf delta — typically captured before/after a deploy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: str  # e.g. "p99_latency_ms", "rps", "cpu_pct"
    service: str | None = None
    repo: str | None = None
    baseline_value: float
    current_value: float
    delta_pct: float
    window: str  # e.g. "5m"
    direction: Literal["improvement", "regression", "neutral"] = "neutral"
    source: Literal["datadog", "prometheus", "newrelic", "ci_benchmark", "other"] = (
        "datadog"
    )


class PerformanceAtom(BaseAtom):
    type: Literal[AtomType.PERFORMANCE] = AtomType.PERFORMANCE
    payload: PerformancePayload  # type: ignore[assignment]


class CapacityPayload(BaseModel):
    """A capacity / headroom snapshot used by readiness gates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    resource: str  # e.g. "cpu", "ram", "db_connections"
    service: str | None = None
    cluster: str | None = None
    utilization_pct: float = Field(..., ge=0.0, le=200.0)
    threshold_pct: float = Field(..., ge=0.0, le=200.0)
    headroom: str | None = None  # human-friendly description
    captured_at: str
    source: Literal["k8s", "datadog", "cloudwatch", "internal", "other"] = "datadog"


class CapacityAtom(BaseAtom):
    type: Literal[AtomType.CAPACITY] = AtomType.CAPACITY
    payload: CapacityPayload  # type: ignore[assignment]


class FeatureFlagPayload(BaseModel):
    """A feature flag definition or rollout snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    name: str | None = None
    source: Literal[
        "launchdarkly", "split", "unleash", "flagsmith", "internal", "other"
    ] = "launchdarkly"
    state: Literal["active", "archived", "deprecated"] = "active"
    rollout_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    owner: str | None = None
    description: str | None = None
    repo: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    url: str | None = None


class FeatureFlagAtom(BaseAtom):
    type: Literal[AtomType.FEATURE_FLAG] = AtomType.FEATURE_FLAG
    payload: FeatureFlagPayload  # type: ignore[assignment]


class PostmortemPayload(BaseModel):
    """A retrospective for an incident."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    incident_id: str | None = None
    severity: Severity = "high"
    impact_summary: str | None = None
    root_cause: str | None = None
    contributing_factors: list[str] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)
    url: str | None = None
    author: str | None = None
    published_at: str | None = None


class PostmortemAtom(BaseAtom):
    type: Literal[AtomType.POSTMORTEM] = AtomType.POSTMORTEM
    payload: PostmortemPayload  # type: ignore[assignment]


class RunbookPayload(BaseModel):
    """An operational runbook — playbook for a specific failure mode."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    service: str | None = None
    url: str | None = None
    summary: str | None = None
    triggers: list[str] = Field(default_factory=list)  # alert names / fingerprints
    steps: list[str] = Field(default_factory=list)
    owner: str | None = None
    last_validated_at: str | None = None


class RunbookAtom(BaseAtom):
    type: Literal[AtomType.RUNBOOK] = AtomType.RUNBOOK
    payload: RunbookPayload  # type: ignore[assignment]


class CostPayload(BaseModel):
    """A cost snapshot — daily / monthly cloud or LLM spend per service."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    service: str | None = None
    component: str | None = None
    amount_usd: float = Field(..., ge=0.0)
    period: str  # e.g. "2026-05-26" or "2026-05"
    source: Literal[
        "aws_ce", "gcp_billing", "azure_billing", "openai", "anthropic", "datadog", "other"
    ] = "aws_ce"
    breakdown: dict[str, float] = Field(default_factory=dict)


class CostAtom(BaseAtom):
    type: Literal[AtomType.COST] = AtomType.COST
    payload: CostPayload  # type: ignore[assignment]


class TimeWindowPayload(BaseModel):
    """A freeze / change-window. Readiness blocks deploys outside the window."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    kind: Literal["freeze", "allow_window", "blackout", "maintenance"] = "freeze"
    starts_at: str
    ends_at: str
    scope: Literal["org", "service", "env"] = "org"
    scope_value: str | None = None  # service or env name when not org-wide
    reason: str | None = None
    source: Literal["calendar", "manual", "policy", "other"] = "calendar"


class TimeWindowAtom(BaseAtom):
    type: Literal[AtomType.TIME_WINDOW] = AtomType.TIME_WINDOW
    payload: TimeWindowPayload  # type: ignore[assignment]


class OnCallPayload(BaseModel):
    """Current on-call assignment for a service / schedule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schedule: str
    service: str | None = None
    primary: str  # PersonAtom handle
    secondary: str | None = None
    starts_at: str
    ends_at: str
    timezone: str | None = None
    source: Literal["pagerduty", "opsgenie", "vimcal", "manual", "other"] = "pagerduty"
    escalation_url: str | None = None


class OnCallAtom(BaseAtom):
    type: Literal[AtomType.ON_CALL] = AtomType.ON_CALL
    payload: OnCallPayload  # type: ignore[assignment]


__all__ = [
    "AlertAtom",
    "AlertPayload",
    "BuildArtifactAtom",
    "BuildArtifactPayload",
    "CanaryAtom",
    "CanaryPayload",
    "CapacityAtom",
    "CapacityPayload",
    "CiRunAtom",
    "CiRunPayload",
    "CostAtom",
    "CostPayload",
    "DeployAtom",
    "DeployPayload",
    "DeployState",
    "FeatureFlagAtom",
    "FeatureFlagPayload",
    "OnCallAtom",
    "OnCallPayload",
    "PerformanceAtom",
    "PerformancePayload",
    "PostmortemAtom",
    "PostmortemPayload",
    "ReleaseAtom",
    "ReleasePayload",
    "RollbackAtom",
    "RollbackPayload",
    "RunbookAtom",
    "RunbookPayload",
    "RuntimeErrorAtom",
    "RuntimeErrorPayload",
    "SloBudgetAtom",
    "SloBudgetPayload",
    "TimeWindowAtom",
    "TimeWindowPayload",
]
