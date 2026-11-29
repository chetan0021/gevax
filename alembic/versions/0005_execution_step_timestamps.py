"""Add start and finish timestamps to execution steps.

Revision ID: 0005_execution_step_timestamps
Revises: 0004_phase6_version_validation
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_execution_step_timestamps"
down_revision = "0004_phase6_version_validation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("execution_steps")}
    if "started_at" not in columns:
        op.add_column("execution_steps", sa.Column("started_at", sa.DateTime(timezone=True)))
    if "finished_at" not in columns:
        op.add_column("execution_steps", sa.Column("finished_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("execution_steps")}
    if "finished_at" in columns:
        op.drop_column("execution_steps", "finished_at")
    if "started_at" in columns:
        op.drop_column("execution_steps", "started_at")
