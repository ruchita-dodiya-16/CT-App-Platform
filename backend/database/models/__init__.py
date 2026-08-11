"""
Database Models — SQLAlchemy ORM models organized by domain.

All models are imported here so Alembic and relationship wiring
can discover them in one place.
"""

from database.models.api_token_models import ApiToken
from database.models.auth_models import AuthAccount
from database.models.autofix_run_models import (
    AutoFixAudit,
    AutoFixMergeQueue,
    AutoFixRun,
    AutoFixRunStatus,
    MergeQueueStatus,
)
from database.models.base import Base
from database.models.baseline_run_models import (
    BaselineAnalysisRun,
    BaselineRunStatus,
)
from database.models.context_models import (
    ContextEnrichment,
    ContextEvent,
)
from database.models.document_models import (
    OrgDocument,
    ProjectExternalLink,
    WebhookSubscription,
)
from database.models.governance_models import (
    AgentTrace,
    GovernanceConfig,
    GovernancePolicy,
    HookVerdict,
    PolicyMode,
    VerificationAdvisory,
    VerificationAdvisoryVerdict,
    VerificationOverride,
)
from database.models.ide_models import (
    IdeSession,
    IdeSetupToken,
)
from database.models.integration_models import (
    BrainOutboxEvent,
    IntegrationConfig,
    NotificationChannel,
    WebhookEvent,
)
from database.models.metrics_models import (
    CodeAttribution,
    DevSession,
    MetricsSnapshot,
    PRLineage,
    TraceRelationship,
)
from database.models.organization_models import (
    Organization,
    OrgGroup,
    OrgGroupMember,
    OrgGroupRole,
    OrgInvitation,
    OrgMember,
    OrgMemberCustomRole,
    OrgMemberRoleEnum,
    OrgRepository,
    OrgRole,
    OrgSSOConfig,
    OrgStatus,
    SubscriptionTier,
)
from database.models.permission_group_models import OrgPermissionGroup
from database.models.plugin_config_models import PluginConfig
from database.models.org_slack_channels import OrgSlackChannel
from database.models.repo_acl_models import UserRepoACL
from database.models.pr_analysis_models import (
    ACTIVE_STATUSES,
    TRIGGERABLE_STATUSES,
    PRAnalysisRun,
    PRAnalysisRunStatus,
)
from database.models.project_models import Project
from database.models.sca_ai import SCAAIFeedback, SCAAIInvocation
from database.models.subscription_models import (
    OrgMemberUsageLimit,
    OrgSubscription,
    SubscriptionPlan,
    UserSubscription,
)
from database.models.threat_model_models import (
    PRThreatAssessment,
    ThreatModelBaseline,
)
from database.models.user_models import User

__all__ = [
    "Base",
    "User",
    "AuthAccount",
    "Organization",
    "OrgMember",
    "OrgRole",
    "OrgMemberCustomRole",
    "OrgGroup",
    "OrgGroupMember",
    "OrgGroupRole",
    "OrgSSOConfig",
    "OrgRepository",
    "OrgInvitation",
    "OrgMemberRoleEnum",
    "SubscriptionTier",
    "OrgStatus",
    "GovernancePolicy",
    "AgentTrace",
    "GovernanceConfig",
    "PolicyMode",
    "HookVerdict",
    "VerificationAdvisory",
    "VerificationAdvisoryVerdict",
    "VerificationOverride",
    "IdeSession",
    "IdeSetupToken",
    "ApiToken",
    "BrainOutboxEvent",
    "IntegrationConfig",
    "WebhookEvent",
    "NotificationChannel",
    "ContextEvent",
    "ContextEnrichment",
    "SubscriptionPlan",
    "UserSubscription",
    "OrgSubscription",
    "OrgMemberUsageLimit",
    "PluginConfig",
    "Project",
    "OrgPermissionGroup",
    "UserRepoACL",
    "OrgSlackChannel",
    "OrgDocument",
    "ProjectExternalLink",
    "WebhookSubscription",
    "ThreatModelBaseline",
    "PRThreatAssessment",
    "PRAnalysisRun",
    "PRAnalysisRunStatus",
    "ACTIVE_STATUSES",
    "TRIGGERABLE_STATUSES",
    "BaselineAnalysisRun",
    "BaselineRunStatus",
    "AutoFixRun",
    "AutoFixRunStatus",
    "AutoFixAudit",
    "AutoFixMergeQueue",
    "MergeQueueStatus",
    "DevSession",
    "CodeAttribution",
    "MetricsSnapshot",
    "PRLineage",
    "TraceRelationship",
    "SCAAIInvocation",
    "SCAAIFeedback",
]
