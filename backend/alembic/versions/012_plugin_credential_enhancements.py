"""Plugin credential enhancements for GitHub App integration.

* GIN index on plugin_configs.provider_data for JSONB @> queries
  (used to resolve installation_id -> org_id when Redis cache misses)
* Data migration: marks existing GitHub OAuth connections as
  credential_status = 'requires_migration' so operators can see
  which orgs need to re-connect via the GitHub App install flow.

Revision ID: 012_plugin_credential_enhancements
Revises: 011_pr_analysis_runs
"""

import sqlalchemy as sa

from alembic import op

revision = "012_plugin_credential_enhance"
down_revision = "011_pr_analysis_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The provider_data column was created as json in migration 001.
    # We need jsonb for the GIN index (jsonb_path_ops requires jsonb).
    # Casting json->jsonb is safe; the binary representation is equivalent
    # and all existing rows are valid JSON.
    op.execute(
        """
        ALTER TABLE plugin_configs
        ALTER COLUMN provider_data TYPE jsonb
        USING provider_data::text::jsonb
        """
    )

    # GIN index on provider_data for JSONB path operator queries.
    # jsonb_path_ops supports @> (contains) which is used by
    # get_by_nested_provider_data() to find platform orgs that have a
    # specific installation_id inside their installations[] array.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_plugin_provider_data_gin
        ON plugin_configs
        USING GIN (provider_data jsonb_path_ops)
        """
    )

    # Add credential_expires_at column if missing (was optional before)
    # This is a no-op if the column already exists (idempotent)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name='plugin_configs'
                AND column_name='credential_expires_at'
            ) THEN
                ALTER TABLE plugin_configs
                ADD COLUMN credential_expires_at TIMESTAMP WITHOUT TIME ZONE;
            END IF;
        END $$;
        """
    )

    # Data migration: flag existing GitHub OAuth connections so operators
    # know they must re-connect via the GitHub App install flow.
    # We do NOT auto-migrate because OAuth tokens cannot be converted to
    # App installation tokens.
    op.execute(
        """
        UPDATE plugin_configs
        SET credential_status = 'requires_migration',
            credential_error  = 'OAuth integration migrated to GitHub App. '
                               'Please re-connect by installing the GitHub App '
                               'on your GitHub organization.'
        WHERE plugin_id = 'github'
          AND credential_type = 'oauth'
          AND status = 'connected'
        """
    )


def downgrade() -> None:
    # Revert the data migration (restore to 'valid' — best effort)
    op.execute(
        """
        UPDATE plugin_configs
        SET credential_status = 'valid',
            credential_error  = NULL
        WHERE plugin_id = 'github'
          AND credential_status = 'requires_migration'
        """
    )

    op.execute("DROP INDEX IF EXISTS idx_plugin_provider_data_gin")

    # Revert jsonb back to json
    op.execute(
        """
        ALTER TABLE plugin_configs
        ALTER COLUMN provider_data TYPE json
        USING provider_data::text::json
        """
    )
