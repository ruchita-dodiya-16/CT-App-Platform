"""Initial Platform V2 schema — all tables from scratch.

Revision ID: 001_initial_v2_schema
Revises: (none)
"""

import sqlalchemy as sa

from alembic import op

revision = "001_initial_v2_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── users ──────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("user_name", sa.String(255), nullable=False),
        sa.Column("avatar_url", sa.String(500), nullable=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("auth_provider", sa.String(50), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("is_verified", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("profile_data", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # ── auth_accounts ──────────────────────────────────────────────────
    op.create_table(
        "auth_accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("provider_user_id", sa.String(255), nullable=True),
        sa.Column("access_token", sa.Text, nullable=True),
        sa.Column("refresh_token", sa.Text, nullable=True),
        sa.Column("token_expires_at", sa.DateTime, nullable=True),
        sa.Column("scopes", sa.String(500), nullable=True),
        sa.Column("provider_data", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("last_sync", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "provider", name="uq_user_provider"),
    )
    op.create_index("ix_auth_accounts_user_id", "auth_accounts", ["user_id"])
    op.create_index("ix_auth_accounts_provider", "auth_accounts", ["provider"])

    # ── subscription_plans ─────────────────────────────────────────────
    op.create_table(
        "subscription_plans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("plan_type", sa.String(50), nullable=False, server_default="free"),
        sa.Column("price_monthly_usd", sa.Float, nullable=False, server_default="0"),
        sa.Column("price_yearly_usd", sa.Float, nullable=False, server_default="0"),
        sa.Column("monthly_usage_limit_usd", sa.Float, nullable=True),
        sa.Column("daily_usage_limit_usd", sa.Float, nullable=True),
        sa.Column("caa_limit_usd", sa.Float, nullable=True),
        sa.Column("pea_limit_usd", sa.Float, nullable=True),
        sa.Column("taa_limit_usd", sa.Float, nullable=True),
        sa.Column("project_analysis_limit_usd", sa.Float, nullable=True),
        sa.Column("max_users", sa.Integer, nullable=True),
        sa.Column("max_repositories", sa.Integer, nullable=True),
        sa.Column("max_organizations", sa.Integer, nullable=True),
        sa.Column("features", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("is_public", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # ── organizations ──────────────────────────────────────────────────
    op.create_table(
        "organizations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("logo_url", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column(
            "subscription_tier",
            sa.String(50),
            nullable=False,
            server_default="free",
        ),
        sa.Column("subscription_data", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("settings", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("features", sa.JSON, nullable=True, server_default="{}"),
        sa.Column(
            "onboarded_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("onboarded_at", sa.DateTime, nullable=True),
        sa.Column("internal_notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)
    op.create_index("idx_org_status", "organizations", ["status"])

    # ── org_members ────────────────────────────────────────────────────
    op.create_table(
        "org_members",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(50), nullable=False, server_default="member"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("settings", sa.JSON, nullable=True, server_default="{}"),
        sa.Column(
            "can_override_settings",
            sa.Boolean,
            nullable=False,
            server_default="false",
        ),
        sa.Column("joined_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
    )
    op.create_index("ix_org_members_organization_id", "org_members", ["organization_id"])
    op.create_index("ix_org_members_user_id", "org_members", ["user_id"])
    op.create_index("idx_orgmember_org_active", "org_members", ["organization_id", "is_active"])

    # ── org_roles ──────────────────────────────────────────────────────
    op.create_table(
        "org_roles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("permissions", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_system", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "name", name="uq_org_role_name"),
    )
    op.create_index("ix_org_roles_organization_id", "org_roles", ["organization_id"])

    # ── org_member_custom_roles ────────────────────────────────────────
    op.create_table(
        "org_member_custom_roles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "member_id",
            sa.Integer,
            sa.ForeignKey("org_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role_id",
            sa.Integer,
            sa.ForeignKey("org_roles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("assigned_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "assigned_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("member_id", "role_id", name="uq_member_custom_role"),
    )
    op.create_index(
        "ix_org_member_custom_roles_member_id",
        "org_member_custom_roles",
        ["member_id"],
    )
    op.create_index(
        "ix_org_member_custom_roles_role_id",
        "org_member_custom_roles",
        ["role_id"],
    )

    # ── org_groups ─────────────────────────────────────────────────────
    op.create_table(
        "org_groups",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("group_type", sa.String(50), nullable=False, server_default="team"),
        sa.Column(
            "parent_id",
            sa.Integer,
            sa.ForeignKey("org_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("settings", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "name", name="uq_org_group_name"),
    )
    op.create_index("ix_org_groups_organization_id", "org_groups", ["organization_id"])

    # ── org_group_members ──────────────────────────────────────────────
    op.create_table(
        "org_group_members",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "group_id",
            sa.Integer,
            sa.ForeignKey("org_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.Integer,
            sa.ForeignKey("org_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("is_leader", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("joined_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("group_id", "member_id", name="uq_group_member"),
    )
    op.create_index("ix_org_group_members_group_id", "org_group_members", ["group_id"])
    op.create_index("ix_org_group_members_member_id", "org_group_members", ["member_id"])

    # ── org_group_roles ────────────────────────────────────────────────
    op.create_table(
        "org_group_roles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "group_id",
            sa.Integer,
            sa.ForeignKey("org_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role_id",
            sa.Integer,
            sa.ForeignKey("org_roles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("assigned_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint("group_id", "role_id", name="uq_group_role"),
    )
    op.create_index("ix_org_group_roles_group_id", "org_group_roles", ["group_id"])
    op.create_index("ix_org_group_roles_role_id", "org_group_roles", ["role_id"])

    # ── org_sso_configs ────────────────────────────────────────────────
    op.create_table(
        "org_sso_configs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("provider", sa.String(50), nullable=False, server_default="saml"),
        sa.Column("config", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("domain_whitelist", sa.JSON, nullable=True, server_default="[]"),
        sa.Column("auto_provision", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("default_role", sa.String(50), nullable=False, server_default="member"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )

    # ── org_repositories ───────────────────────────────────────────────
    op.create_table(
        "org_repositories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("owner", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(512), nullable=False),
        sa.Column("visibility", sa.String(20), nullable=True),
        sa.Column("default_branch", sa.String(255), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="active"),
        sa.Column("settings", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("purposes", sa.JSON, nullable=True, server_default="[]"),
        sa.Column("last_synced", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "external_id",
            name="uq_org_repo",
        ),
    )
    op.create_index(
        "ix_org_repositories_organization_id",
        "org_repositories",
        ["organization_id"],
    )
    op.create_index(
        "idx_orgrepo_org_status",
        "org_repositories",
        ["organization_id", "status"],
    )

    # ── org_invitations ────────────────────────────────────────────────
    op.create_table(
        "org_invitations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("role", sa.String(50), nullable=False, server_default="member"),
        sa.Column("token", sa.String(255), nullable=False, unique=True),
        sa.Column(
            "invited_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("accepted_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_org_invitations_organization_id",
        "org_invitations",
        ["organization_id"],
    )
    op.create_index("ix_org_invitations_email", "org_invitations", ["email"])

    # ── governance_policies ────────────────────────────────────────────
    op.create_table(
        "governance_policies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("mode", sa.String(20), nullable=False, server_default="monitor"),
        sa.Column("rules", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("priority", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_governance_policies_org_id", "governance_policies", ["org_id"])
    op.create_index(
        "idx_gov_policy_org_active",
        "governance_policies",
        ["org_id", "is_active"],
    )

    # ── agent_traces ───────────────────────────────────────────────────
    op.create_table(
        "agent_traces",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "policy_id",
            sa.Integer,
            sa.ForeignKey("governance_policies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("agent_name", sa.String(100), nullable=True),
        sa.Column("ide_source", sa.String(50), nullable=True),
        sa.Column("repo_name", sa.String(500), nullable=True),
        sa.Column("branch_name", sa.String(255), nullable=True),
        sa.Column("commit_sha", sa.String(40), nullable=True),
        sa.Column("working_directory", sa.String(1000), nullable=True),
        sa.Column("user_email", sa.String(255), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=True),
        sa.Column("payload_summary", sa.JSON, nullable=True),
        sa.Column("verdict", sa.String(20), nullable=False, server_default="allow"),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("token_usage", sa.Integer, nullable=True),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_traces_org_id", "agent_traces", ["org_id"])
    op.create_index("ix_agent_traces_user_id", "agent_traces", ["user_id"])
    op.create_index("ix_agent_traces_repo_name", "agent_traces", ["repo_name"])
    op.create_index("ix_agent_traces_branch_name", "agent_traces", ["branch_name"])
    op.create_index("ix_agent_traces_user_email", "agent_traces", ["user_email"])
    op.create_index("idx_trace_org_created", "agent_traces", ["org_id", "created_at"])
    op.create_index("idx_trace_org_verdict", "agent_traces", ["org_id", "verdict"])
    op.create_index("idx_trace_org_event", "agent_traces", ["org_id", "event_type"])

    # ── governance_configs ─────────────────────────────────────────────
    op.create_table(
        "governance_configs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("fail_open", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("default_mode", sa.String(20), nullable=False, server_default="monitor"),
        sa.Column("ide_overrides", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("blocked_commands", sa.JSON, nullable=True, server_default="[]"),
        sa.Column("allowed_domains", sa.JSON, nullable=True, server_default="[]"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_governance_configs_org_id", "governance_configs", ["org_id"])

    # ── ide_sessions ───────────────────────────────────────────────────
    op.create_table(
        "ide_sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("ide_type", sa.String(50), nullable=False, server_default="cursor"),
        sa.Column("extension_version", sa.String(50), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("last_heartbeat", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ide_sessions_user_id", "ide_sessions", ["user_id"])
    op.create_index("ix_ide_sessions_org_id", "ide_sessions", ["org_id"])
    op.create_index("idx_ide_session_org_status", "ide_sessions", ["org_id", "status"])
    op.create_index("idx_ide_session_user", "ide_sessions", ["user_id", "ide_type"])

    # ── ide_setup_tokens ───────────────────────────────────────────────
    op.create_table(
        "ide_setup_tokens",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("nonce", sa.String(128), nullable=False, unique=True),
        sa.Column("jwt", sa.Text, nullable=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("consumed", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ide_setup_tokens_nonce", "ide_setup_tokens", ["nonce"])

    # ── api_tokens ─────────────────────────────────────────────────────
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("token_hash", sa.String(256), nullable=False, unique=True),
        sa.Column("prefix", sa.String(12), nullable=False),
        sa.Column("scopes", sa.String(500), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("last_used_at", sa.DateTime, nullable=True),
        sa.Column("expires_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_api_tokens_org_id", "api_tokens", ["org_id"])
    op.create_index("ix_api_tokens_token_hash", "api_tokens", ["token_hash"])
    op.create_index("idx_api_token_org", "api_tokens", ["org_id", "is_active"])

    # ── integration_configs ────────────────────────────────────────────
    op.create_table(
        "integration_configs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="disconnected"),
        sa.Column("config", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("credentials", sa.Text, nullable=True),
        sa.Column("connected_at", sa.DateTime, nullable=True),
        sa.Column(
            "connected_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("org_id", "provider", name="uq_integration_org_provider"),
    )
    op.create_index("ix_integration_configs_org_id", "integration_configs", ["org_id"])
    op.create_index(
        "idx_integration_org_status",
        "integration_configs",
        ["org_id", "status"],
    )

    # ── webhook_events ─────────────────────────────────────────────────
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(30), nullable=False, server_default="received"),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("processed_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_webhook_events_org_id", "webhook_events", ["org_id"])
    op.create_index("idx_webhook_org_source", "webhook_events", ["org_id", "source"])
    op.create_index("idx_webhook_created", "webhook_events", ["created_at"])

    # ── notification_channels ──────────────────────────────────────────
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel_type", sa.String(50), nullable=False),
        sa.Column("config", sa.JSON, nullable=True, server_default="{}"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("org_id", "channel_type", name="uq_notification_org_type"),
    )
    op.create_index("ix_notification_channels_org_id", "notification_channels", ["org_id"])

    # ── context_events ─────────────────────────────────────────────────
    op.create_table(
        "context_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("platform", sa.String(50), nullable=True),
        sa.Column(
            "actor_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload", sa.JSON, nullable=True),
        sa.Column("event_metadata", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_context_events_org_id", "context_events", ["org_id"])
    op.create_index("idx_context_event_org_type", "context_events", ["org_id", "event_type"])
    op.create_index("idx_context_event_created", "context_events", ["org_id", "created_at"])

    # ── context_enrichments ────────────────────────────────────────────
    op.create_table(
        "context_enrichments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "event_id",
            sa.Integer,
            sa.ForeignKey("context_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("enrichment_type", sa.String(100), nullable=False),
        sa.Column("result", sa.JSON, nullable=True),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_context_enrichments_event_id", "context_enrichments", ["event_id"])
    op.create_index("idx_enrichment_event", "context_enrichments", ["event_id"])

    # ── user_subscriptions ─────────────────────────────────────────────
    op.create_table(
        "user_subscriptions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "plan_id",
            sa.Integer,
            sa.ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("custom_monthly_limit_usd", sa.Float, nullable=True),
        sa.Column("custom_daily_limit_usd", sa.Float, nullable=True),
        sa.Column("billing_cycle", sa.String(20), nullable=False, server_default="monthly"),
        sa.Column("current_period_start", sa.DateTime, nullable=True),
        sa.Column("current_period_end", sa.DateTime, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_user_subscriptions_user_id", "user_subscriptions", ["user_id"])
    op.create_index("ix_user_subscriptions_plan_id", "user_subscriptions", ["plan_id"])

    # ── org_subscriptions ──────────────────────────────────────────────
    op.create_table(
        "org_subscriptions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "organization_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "plan_id",
            sa.Integer,
            sa.ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("custom_monthly_limit_usd", sa.Float, nullable=True),
        sa.Column("custom_daily_limit_usd", sa.Float, nullable=True),
        sa.Column("billing_cycle", sa.String(20), nullable=False, server_default="monthly"),
        sa.Column("current_period_start", sa.DateTime, nullable=True),
        sa.Column("current_period_end", sa.DateTime, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_org_subscriptions_organization_id",
        "org_subscriptions",
        ["organization_id"],
    )
    op.create_index("ix_org_subscriptions_plan_id", "org_subscriptions", ["plan_id"])

    # ── org_member_usage_limits ────────────────────────────────────────
    op.create_table(
        "org_member_usage_limits",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_subscription_id",
            sa.Integer,
            sa.ForeignKey("org_subscriptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.Integer,
            sa.ForeignKey("org_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("monthly_limit_usd", sa.Float, nullable=True),
        sa.Column("daily_limit_usd", sa.Float, nullable=True),
        sa.Column("caa_limit_usd", sa.Float, nullable=True),
        sa.Column("pea_limit_usd", sa.Float, nullable=True),
        sa.Column("taa_limit_usd", sa.Float, nullable=True),
        sa.Column("project_analysis_limit_usd", sa.Float, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "set_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.UniqueConstraint("org_subscription_id", "member_id", name="uq_member_limit"),
    )
    op.create_index(
        "ix_org_member_usage_limits_org_subscription_id",
        "org_member_usage_limits",
        ["org_subscription_id"],
    )
    op.create_index(
        "ix_org_member_usage_limits_member_id",
        "org_member_usage_limits",
        ["member_id"],
    )


def downgrade() -> None:
    op.drop_table("org_member_usage_limits")
    op.drop_table("org_subscriptions")
    op.drop_table("user_subscriptions")
    op.drop_table("context_enrichments")
    op.drop_table("context_events")
    op.drop_table("notification_channels")
    op.drop_table("webhook_events")
    op.drop_table("integration_configs")
    op.drop_table("api_tokens")
    op.drop_table("ide_setup_tokens")
    op.drop_table("ide_sessions")
    op.drop_table("governance_configs")
    op.drop_table("agent_traces")
    op.drop_table("governance_policies")
    op.drop_table("org_invitations")
    op.drop_table("org_repositories")
    op.drop_table("org_sso_configs")
    op.drop_table("org_group_roles")
    op.drop_table("org_group_members")
    op.drop_table("org_groups")
    op.drop_table("org_member_custom_roles")
    op.drop_table("org_roles")
    op.drop_table("org_members")
    op.drop_table("organizations")
    op.drop_table("subscription_plans")
    op.drop_table("auth_accounts")
    op.drop_table("users")
