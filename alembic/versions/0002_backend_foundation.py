"""Add agent configuration and immutable workflow snapshots.

Revision ID: 0002_backend_foundation
Revises: 0001_initial
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision = "0002_backend_foundation"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(name: str) -> bool:
    return _inspector().has_table(name)


def _has_column(table: str, column: str) -> bool:
    return any(item["name"] == column for item in _inspector().get_columns(table))


def _has_index(table: str, name: str) -> bool:
    return any(item["name"] == name for item in _inspector().get_indexes(table))


def _has_foreign_key(table: str, name: str) -> bool:
    return any(item.get("name") == name for item in _inspector().get_foreign_keys(table))


def _add_version_reference(table_name: str, constraint_name: str) -> None:
    bind = op.get_bind()
    if not _has_column(table_name, "workflow_version_id"):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(table_name) as batch:
                batch.add_column(sa.Column("workflow_version_id", sa.String(36), nullable=True))
                batch.create_foreign_key(
                    constraint_name,
                    "workflow_versions",
                    ["workflow_version_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )
        else:
            op.add_column(
                table_name,
                sa.Column("workflow_version_id", sa.String(36), nullable=True),
            )
    if not _has_foreign_key(table_name, constraint_name):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table(table_name) as batch:
                batch.create_foreign_key(
                    constraint_name,
                    "workflow_versions",
                    ["workflow_version_id"],
                    ["id"],
                    ondelete="RESTRICT",
                )
        else:
            op.create_foreign_key(
                constraint_name,
                table_name,
                "workflow_versions",
                ["workflow_version_id"],
                ["id"],
                ondelete="RESTRICT",
            )
    index_name = f"ix_{table_name}_workflow_version_id"
    if not _has_index(table_name, index_name):
        op.create_index(index_name, table_name, ["workflow_version_id"])


def _create_workflow_versions() -> None:
    if _has_table("workflow_versions"):
        return
    op.create_table(
        "workflow_versions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("workflow_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(8), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision >= 1", name="ck_workflow_versions_revision_positive"),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"], ["workflows.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workflow_id",
            "revision",
            name="uq_workflow_versions_revision",
        ),
    )
    op.create_index(
        "ix_workflow_versions_workspace_id",
        "workflow_versions",
        ["workspace_id"],
    )
    op.create_index(
        "ix_workflow_versions_workflow_id",
        "workflow_versions",
        ["workflow_id"],
    )
    op.create_index(
        "ix_workflow_versions_workspace_workflow_revision",
        "workflow_versions",
        ["workspace_id", "workflow_id", "revision"],
    )


def _ensure_workflow_connection_node_fks() -> None:
    bind = op.get_bind()
    if _has_foreign_key("workflow_connections", "fk_workflow_connections_source_node") and _has_foreign_key(
        "workflow_connections", "fk_workflow_connections_target_node"
    ):
        return
    missing = bind.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM workflow_connections c
            WHERE NOT EXISTS (
                SELECT 1 FROM workflow_nodes n
                WHERE n.workflow_id = c.workflow_id AND n.node_key = c.source_key
            )
            OR NOT EXISTS (
                SELECT 1 FROM workflow_nodes n
                WHERE n.workflow_id = c.workflow_id AND n.node_key = c.target_key
            )
            """
        )
    ).scalar_one()
    if missing:
        raise RuntimeError(
            f"Cannot add workflow node foreign keys: {missing} existing connection(s) are dangling"
        )
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("workflow_connections") as batch:
            if not _has_foreign_key(
                "workflow_connections", "fk_workflow_connections_source_node"
            ):
                batch.create_foreign_key(
                    "fk_workflow_connections_source_node",
                    "workflow_nodes",
                    ["workflow_id", "source_key"],
                    ["workflow_id", "node_key"],
                    ondelete="CASCADE",
                )
            if not _has_foreign_key(
                "workflow_connections", "fk_workflow_connections_target_node"
            ):
                batch.create_foreign_key(
                    "fk_workflow_connections_target_node",
                    "workflow_nodes",
                    ["workflow_id", "target_key"],
                    ["workflow_id", "node_key"],
                    ondelete="CASCADE",
                )
    else:
        if not _has_foreign_key(
            "workflow_connections", "fk_workflow_connections_source_node"
        ):
            op.create_foreign_key(
                "fk_workflow_connections_source_node",
                "workflow_connections",
                "workflow_nodes",
                ["workflow_id", "source_key"],
                ["workflow_id", "node_key"],
                ondelete="CASCADE",
            )
        if not _has_foreign_key(
            "workflow_connections", "fk_workflow_connections_target_node"
        ):
            op.create_foreign_key(
                "fk_workflow_connections_target_node",
                "workflow_connections",
                "workflow_nodes",
                ["workflow_id", "target_key"],
                ["workflow_id", "node_key"],
                ondelete="CASCADE",
            )


def _backfill_workflow_versions() -> None:
    bind = op.get_bind()
    workflows = sa.Table("workflows", sa.MetaData(), autoload_with=bind)
    versions = sa.Table("workflow_versions", sa.MetaData(), autoload_with=bind)
    approvals = sa.Table("approval_requests", sa.MetaData(), autoload_with=bind)
    executions = sa.Table("executions", sa.MetaData(), autoload_with=bind)
    existing = {
        (row.workflow_id, row.revision): row.id
        for row in bind.execute(
            sa.select(versions.c.id, versions.c.workflow_id, versions.c.revision)
        )
    }
    current_version_ids: dict[str, str] = {}
    for workflow in bind.execute(sa.select(workflows)):
        key = (workflow.id, workflow.revision)
        version_id = existing.get(key)
        if version_id is None:
            version_id = str(uuid.uuid4())
            bind.execute(
                versions.insert().values(
                    id=version_id,
                    workspace_id=workflow.workspace_id,
                    workflow_id=workflow.id,
                    revision=workflow.revision,
                    schema_version=workflow.schema_version,
                    definition_json=workflow.definition_json,
                    created_by=workflow.owner_id,
                    created_at=workflow.updated_at or datetime.now(UTC),
                )
            )
        current_version_ids[workflow.id] = version_id

    for approval in bind.execute(sa.select(approvals)):
        if approval.workflow_version_id is None:
            version_id = current_version_ids.get(approval.workflow_id)
            if version_id:
                bind.execute(
                    approvals.update()
                    .where(approvals.c.id == approval.id)
                    .values(workflow_version_id=version_id)
                )

    approval_versions = {
        row.id: row.workflow_version_id
        for row in bind.execute(
            sa.select(approvals.c.id, approvals.c.workflow_version_id)
        )
    }
    for execution in bind.execute(sa.select(executions)):
        if execution.workflow_version_id is None:
            version_id = approval_versions.get(execution.approval_id)
            if version_id is None:
                version_id = current_version_ids.get(execution.workflow_id)
            if version_id:
                bind.execute(
                    executions.update()
                    .where(executions.c.id == execution.id)
                    .values(workflow_version_id=version_id)
                )


def upgrade() -> None:
    if not _has_column("agents", "config_json"):
        op.add_column(
            "agents",
            sa.Column(
                "config_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
        )
    _create_workflow_versions()
    _add_version_reference("approval_requests", "fk_approval_workflow_version")
    _add_version_reference("executions", "fk_execution_workflow_version")
    _ensure_workflow_connection_node_fks()
    _backfill_workflow_versions()


def _count_rows(table_name: str) -> int:
    return op.get_bind().execute(sa.text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one()


def downgrade() -> None:
    bind = op.get_bind()
    if _count_rows("workflow_versions") or _count_rows("agents"):
        raise RuntimeError(
            "Downgrade stopped to preserve workflow snapshots or agent configuration data"
        )

    for table_name in ("executions", "approval_requests"):
        index_name = f"ix_{table_name}_workflow_version_id"
        if _has_index(table_name, index_name):
            op.drop_index(index_name, table_name=table_name)

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("workflow_connections") as batch:
            for name in (
                "fk_workflow_connections_source_node",
                "fk_workflow_connections_target_node",
            ):
                if _has_foreign_key("workflow_connections", name):
                    batch.drop_constraint(name, type_="foreignkey")
        for table_name, constraint_name in (
            ("executions", "fk_execution_workflow_version"),
            ("approval_requests", "fk_approval_workflow_version"),
        ):
            with op.batch_alter_table(table_name) as batch:
                if _has_column(table_name, "workflow_version_id"):
                    if _has_foreign_key(table_name, constraint_name):
                        batch.drop_constraint(constraint_name, type_="foreignkey")
                    batch.drop_column("workflow_version_id")
    else:
        for name in (
            "fk_workflow_connections_source_node",
            "fk_workflow_connections_target_node",
        ):
            if _has_foreign_key("workflow_connections", name):
                op.drop_constraint(name, "workflow_connections", type_="foreignkey")
        for table_name, constraint_name in (
            ("executions", "fk_execution_workflow_version"),
            ("approval_requests", "fk_approval_workflow_version"),
        ):
            if _has_foreign_key(table_name, constraint_name):
                op.drop_constraint(constraint_name, table_name, type_="foreignkey")
            if _has_column(table_name, "workflow_version_id"):
                op.drop_column(table_name, "workflow_version_id")

    if _has_column("agents", "config_json"):
        op.drop_column("agents", "config_json")
    if _has_table("workflow_versions"):
        for name in (
            "ix_workflow_versions_workspace_workflow_revision",
            "ix_workflow_versions_workflow_id",
            "ix_workflow_versions_workspace_id",
        ):
            if _has_index("workflow_versions", name):
                op.drop_index(name, table_name="workflow_versions")
        op.drop_table("workflow_versions")
