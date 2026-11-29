"""Store the validation decision with each immutable workflow version.

Revision ID: 0004_phase6_version_validation
Revises: 0003_live_voice_foundation
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_phase6_version_validation"
down_revision = "0003_live_voice_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    connection_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("workflow_connections")
    }
    if "when" not in connection_columns:
        op.add_column("workflow_connections", sa.Column("when", sa.String(8), nullable=True))
    version_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("workflow_versions")
    }
    if "validation_json" not in version_columns:
        op.add_column(
            "workflow_versions",
            sa.Column(
                "validation_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    version_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("workflow_versions")
    }
    if "validation_json" in version_columns:
        op.drop_column("workflow_versions", "validation_json")
    connection_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("workflow_connections")
    }
    if "when" in connection_columns:
        op.drop_column("workflow_connections", "when")
