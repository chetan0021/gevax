"""Persist Gemini Live resumption state and ordered conversation history.

Revision ID: 0003_live_voice_foundation
Revises: 0002_backend_foundation
"""

import sqlalchemy as sa
from sqlalchemy import select

from alembic import op

revision = "0003_live_voice_foundation"
down_revision = "0002_backend_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    voice_columns = {
        column["name"]: column for column in sa.inspect(bind).get_columns("voice_sessions")
    }
    if "session_resumption_handle" not in voice_columns:
        op.add_column(
            "voice_sessions",
            sa.Column("session_resumption_handle", sa.Text(), nullable=True),
        )

    message_columns = {
        column["name"]: column
        for column in sa.inspect(bind).get_columns("conversation_messages")
    }
    if "sequence" not in message_columns:
        op.add_column(
            "conversation_messages",
            sa.Column("sequence", sa.Integer(), nullable=True),
        )
    messages = sa.Table("conversation_messages", sa.MetaData(), autoload_with=bind)
    rows = list(
        bind.execute(
            select(
                messages.c.id,
                messages.c.voice_session_id,
                messages.c.sequence,
            ).order_by(messages.c.voice_session_id, messages.c.created_at, messages.c.id)
        )
    )
    next_sequence: dict[str, int] = {}
    for row in rows:
        if row.sequence is not None:
            next_sequence[row.voice_session_id] = max(
                next_sequence.get(row.voice_session_id, 0), row.sequence
            )
    for row in rows:
        if row.sequence is None:
            next_sequence[row.voice_session_id] = next_sequence.get(row.voice_session_id, 0) + 1
            bind.execute(
                messages.update()
                .where(messages.c.id == row.id)
                .values(sequence=next_sequence[row.voice_session_id])
            )

    constraints = sa.inspect(bind).get_unique_constraints("conversation_messages")
    has_sequence_unique = any(
        tuple(constraint.get("column_names") or ()) == ("voice_session_id", "sequence")
        for constraint in constraints
    )
    if bind.dialect.name == "sqlite":
        checks = sa.inspect(bind).get_check_constraints("conversation_messages")
        unnamed_role_check = next(
            (
                check
                for check in checks
                if not check.get("name") and "role in" in (check.get("sqltext") or "")
            ),
            None,
        )
        table_args = (
            (
                sa.CheckConstraint(
                    unnamed_role_check["sqltext"], name="ck_conversation_messages_role"
                ),
            )
            if unnamed_role_check
            else ()
        )
        with op.batch_alter_table("conversation_messages", table_args=table_args) as batch:
            if message_columns.get("sequence", {}).get("nullable", True):
                batch.alter_column("sequence", existing_type=sa.Integer(), nullable=False)
            if not has_sequence_unique:
                batch.create_unique_constraint(
                    "uq_conversation_session_sequence", ["voice_session_id", "sequence"]
                )
    else:
        if message_columns.get("sequence", {}).get("nullable", True):
            op.alter_column(
                "conversation_messages",
                "sequence",
                existing_type=sa.Integer(),
                nullable=False,
            )
        if not has_sequence_unique:
            op.create_unique_constraint(
                "uq_conversation_session_sequence",
                "conversation_messages",
                ["voice_session_id", "sequence"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    message_count = bind.execute(sa.text("SELECT COUNT(*) FROM conversation_messages")).scalar_one()
    resumption_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM voice_sessions WHERE session_resumption_handle IS NOT NULL")
    ).scalar_one()
    if message_count or resumption_count:
        raise RuntimeError(
            "Downgrade stopped to preserve transcript ordering or Gemini Live resumption data"
        )

    message_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("conversation_messages")
    }
    if "sequence" in message_columns:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("conversation_messages") as batch:
                batch.drop_constraint("uq_conversation_session_sequence", type_="unique")
                batch.drop_column("sequence")
        else:
            op.drop_constraint(
                "uq_conversation_session_sequence",
                "conversation_messages",
                type_="unique",
            )
            op.drop_column("conversation_messages", "sequence")

    voice_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("voice_sessions")
    }
    if "session_resumption_handle" in voice_columns:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("voice_sessions") as batch:
                batch.drop_column("session_resumption_handle")
        else:
            op.drop_column("voice_sessions", "session_resumption_handle")
