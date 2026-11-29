"""Opt-in checks against GEVAX_TEST_POSTGRES_URL; writes are rolled back."""

import os
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gevax.db import Base
from gevax.models import ConversationMessage, User, VoiceSession, WorkflowConnection, Workspace

POSTGRES_URL = os.getenv("GEVAX_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(
    not POSTGRES_URL,
    reason="Set GEVAX_TEST_POSTGRES_URL to run the PostgreSQL integration checks",
)


def _engine():
    return sa.create_engine(
        POSTGRES_URL,
        connect_args={"connect_timeout": 8},
        pool_pre_ping=True,
    )


def test_postgres_schema_matches_sqlalchemy_models():
    engine = _engine()
    inspector = sa.inspect(engine)
    expected_tables = set(Base.metadata.tables)
    actual_tables = set(inspector.get_table_names(schema="public")) - {"alembic_version"}
    assert actual_tables == expected_tables

    for table_name in sorted(expected_tables):
        model = Base.metadata.tables[table_name]
        columns = {column["name"] for column in inspector.get_columns(table_name, schema="public")}
        assert columns == {column.name for column in model.columns}, table_name
        expected_pk = tuple(column.name for column in model.primary_key.columns)
        actual_pk = tuple(
            inspector.get_pk_constraint(table_name, schema="public").get("constrained_columns")
            or ()
        )
        assert actual_pk == expected_pk, table_name
        expected_unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in model.constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        actual_unique = {
            tuple(constraint.get("column_names") or ())
            for constraint in inspector.get_unique_constraints(table_name, schema="public")
        }
        assert expected_unique == actual_unique, table_name
        expected_fks = {
            (
                tuple(element.parent.name for element in constraint.elements),
                tuple(element.target_fullname for element in constraint.elements),
            )
            for constraint in model.foreign_key_constraints
        }
        actual_fks = {
            (
                tuple(fk.get("constrained_columns") or ()),
                tuple(
                    f"{fk.get('referred_table')}.{column}"
                    for column in (fk.get("referred_columns") or ())
                ),
            )
            for fk in inspector.get_foreign_keys(table_name, schema="public")
        }
        assert expected_fks == actual_fks, table_name
        expected_indexes = {index.name for index in model.indexes}
        actual_indexes = {
            index["name"] for index in inspector.get_indexes(table_name, schema="public")
        }
        assert expected_indexes <= actual_indexes, table_name
    engine.dispose()


def test_postgres_reads_writes_unique_fk_and_rollback():
    engine = _engine()
    workspace_id = str(uuid4())
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False)
    try:
        workspace = Workspace(id=workspace_id, name="phase2-transaction-check")
        session.add(workspace)
        session.flush()
        user = User(
            workspace_id=workspace.id,
            email=f"{workspace_id}@phase2.test",
            password_hash="test-only-not-a-real-password-hash",
            role="member",
        )
        session.add(user)
        session.flush()
        assert session.get(User, user.id).email == f"{workspace_id}@phase2.test"
        voice = VoiceSession(workspace_id=workspace.id, user_id=user.id)
        session.add(voice)
        session.flush()
        message = ConversationMessage(
            workspace_id=workspace.id,
            voice_session_id=voice.id,
            role="user",
            text="transaction check",
            sequence=1,
        )
        session.add(message)
        session.flush()
        assert session.get(ConversationMessage, message.id).sequence == 1

        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                User(
                    workspace_id=workspace.id,
                    email=user.email,
                    password_hash="test-only",
                    role="member",
                )
            )
            session.flush()

        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                WorkflowConnection(
                    workspace_id=workspace.id,
                    workflow_id=str(uuid4()),
                    source_key="missing-source",
                    target_key="missing-target",
                )
            )
            session.flush()

        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(
                ConversationMessage(
                    workspace_id=workspace.id,
                    voice_session_id=voice.id,
                    role="assistant",
                    text="duplicate sequence",
                    sequence=1,
                )
            )
            session.flush()
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()

    with engine.connect() as check:
        remaining = check.execute(
            sa.select(sa.func.count())
            .select_from(Base.metadata.tables["workspaces"])
            .where(Base.metadata.tables["workspaces"].c.id == workspace_id)
        ).scalar_one()
        assert remaining == 0
    engine.dispose()
