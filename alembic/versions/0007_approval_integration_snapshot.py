"""Bind workflow approvals to integration configuration.

Revision ID: 0007_approval_integration_snapshot
Revises: 0006_workflow_version_changes
"""

import sqlalchemy as sa

from alembic import op

revision = "0007_approval_integration_snapshot"
down_revision = "0006_workflow_version_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("approval_requests")
    }
    if "integration_snapshot_json" not in columns:
        op.add_column(
            "approval_requests",
            sa.Column(
                "integration_snapshot_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
        )


def downgrade() -> None:
    columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("approval_requests")
    }
    if "integration_snapshot_json" in columns:
        op.drop_column("approval_requests", "integration_snapshot_json")
