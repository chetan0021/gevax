"""Add workspace-scoped connection metadata and encrypted credential storage.

Revision ID: 0009_secure_connections
Revises: 0008_knowledge_chunks

This migration is additive. It is prepared for review and MUST NOT be applied to
the configured/remote database as part of this phase without separate approval.
"""

import sqlalchemy as sa

from alembic import op

revision = "0009_secure_connections"
down_revision = "0008_knowledge_chunks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "tool_integrations" not in tables:
        raise RuntimeError("tool_integrations must exist before migration 0009.")
    columns = {column["name"] for column in inspector.get_columns("tool_integrations")}
    additions = (
        sa.Column("provider_key", sa.String(length=80)),
        sa.Column("external_account_id", sa.String(length=255)),
        sa.Column("external_account_label", sa.String(length=255)),
        sa.Column("granted_scopes_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column(
            "connection_status", sa.String(length=24), nullable=False, server_default="configured"
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_health_at", sa.DateTime(timezone=True)),
    )
    for column in additions:
        if column.name not in columns:
            op.add_column("tool_integrations", column)
    # SQLite accepts a unique index as the target key for the composite workspace FK,
    # and PostgreSQL enforces it identically to a UNIQUE constraint.
    unique_pairs = {
        tuple(item.get("column_names") or ())
        for item in inspector.get_unique_constraints("tool_integrations")
    }
    unique_index_pairs = {
        tuple(item.get("column_names") or ())
        for item in inspector.get_indexes("tool_integrations")
        if item.get("unique")
    }
    if ("id", "workspace_id") not in unique_pairs | unique_index_pairs:
        op.create_index(
            "uq_tool_integrations_id_workspace",
            "tool_integrations",
            ["id", "workspace_id"],
            unique=True,
        )

    if "integration_credentials" not in tables:
        op.create_table(
            "integration_credentials",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("integration_id", sa.String(length=36), nullable=False),
            sa.Column("workspace_id", sa.String(length=36), nullable=False),
            sa.Column("credential_kind", sa.String(length=32), nullable=False),
            sa.Column("key_id", sa.String(length=80), nullable=False),
            sa.Column("nonce_b64", sa.String(length=32), nullable=False),
            sa.Column("ciphertext_b64", sa.Text(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "credential_kind in ('access_token','refresh_token','provider_secret')",
                name="ck_integration_credentials_kind",
            ),
            sa.ForeignKeyConstraint(
                ["integration_id", "workspace_id"],
                ["tool_integrations.id", "tool_integrations.workspace_id"],
                name="fk_integration_credentials_workspace_connection",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "integration_id", "credential_kind", name="uq_integration_credentials_kind"
            ),
        )
    credential_indexes = (
        {item.get("name") for item in inspector.get_indexes("integration_credentials")}
        if "integration_credentials" in tables
        else set()
    )
    if "ix_integration_credentials_workspace" not in credential_indexes:
        op.create_index(
            "ix_integration_credentials_workspace", "integration_credentials", ["workspace_id"]
        )

    if "oauth_transactions" not in tables:
        op.create_table(
            "oauth_transactions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workspace_id", sa.String(length=36), nullable=False),
            sa.Column("initiated_by", sa.String(length=36), nullable=True),
            sa.Column("provider_key", sa.String(length=80), nullable=False),
            sa.Column("state_hash", sa.String(length=64), nullable=False),
            sa.Column("redirect_uri", sa.String(length=500), nullable=False),
            sa.Column("requested_scopes_json", sa.JSON(), nullable=False),
            sa.Column("key_id", sa.String(length=80), nullable=False),
            sa.Column("verifier_nonce_b64", sa.String(length=32), nullable=False),
            sa.Column("verifier_ciphertext_b64", sa.Text(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["initiated_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("state_hash", name="uq_oauth_transactions_state_hash"),
        )
    oauth_indexes = (
        {item.get("name") for item in inspector.get_indexes("oauth_transactions")}
        if "oauth_transactions" in tables
        else set()
    )
    if "ix_oauth_transactions_workspace_expiry" not in oauth_indexes:
        op.create_index(
            "ix_oauth_transactions_workspace_expiry",
            "oauth_transactions",
            ["workspace_id", "expires_at"],
        )
    if "ix_oauth_transactions_provider_expiry" not in oauth_indexes:
        op.create_index(
            "ix_oauth_transactions_provider_expiry",
            "oauth_transactions",
            ["provider_key", "expires_at"],
        )


def downgrade() -> None:
    # Downgrade deletes all encrypted provider credentials and outstanding OAuth
    # transactions, then removes connection metadata. This is data loss by design.
    op.drop_index("ix_oauth_transactions_provider_expiry", table_name="oauth_transactions")
    op.drop_index("ix_oauth_transactions_workspace_expiry", table_name="oauth_transactions")
    op.drop_table("oauth_transactions")
    op.drop_index("ix_integration_credentials_workspace", table_name="integration_credentials")
    op.drop_table("integration_credentials")
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "tool_integrations" in tables:
        indexes = {item.get("name") for item in inspector.get_indexes("tool_integrations")}
        if "uq_tool_integrations_id_workspace" in indexes:
            op.drop_index("uq_tool_integrations_id_workspace", table_name="tool_integrations")
        columns = {item["name"] for item in inspector.get_columns("tool_integrations")}
        for name in (
            "last_health_at",
            "revision",
            "connection_status",
            "granted_scopes_json",
            "external_account_label",
            "external_account_id",
            "provider_key",
        ):
            if name in columns:
                op.drop_column("tool_integrations", name)
