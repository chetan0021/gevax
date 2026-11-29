"""Initial GEVAX foundation schema.

Revision ID: 0001_initial
Revises:
"""

import gevax.models  # noqa: F401
from alembic import op
from gevax.db import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # Baseline migration is sourced from the checked-in SQLAlchemy metadata.
    Base.metadata.create_all(bind=op.get_bind())


def downgrade():
    Base.metadata.drop_all(bind=op.get_bind())
