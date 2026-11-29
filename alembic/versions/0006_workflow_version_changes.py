"""Store an author-readable change summary on workflow versions.

Revision ID: 0006_workflow_version_changes
Revises: 0005_execution_step_timestamps
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_workflow_version_changes"
down_revision = "0005_execution_step_timestamps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("workflow_versions")}
    if "changes_json" not in columns:
        op.add_column(
            "workflow_versions",
            sa.Column("changes_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("workflow_versions")}
    if "changes_json" in columns:
        op.drop_column("workflow_versions", "changes_json")
