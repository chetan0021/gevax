"""Add chunked workspace knowledge and upload metadata.

Revision ID: 0008_knowledge_chunks
Revises: 0007_approval_snapshot
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_knowledge_chunks"
down_revision = "0007_approval_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "knowledge_documents" not in tables:
        raise RuntimeError("knowledge_documents must exist before migration 0008.")
    document_columns = {column["name"] for column in inspector.get_columns("knowledge_documents")}
    missing_columns = {
        "source_filename": sa.Column("source_filename", sa.String(length=255), nullable=True),
        "media_type": sa.Column("media_type", sa.String(length=127), nullable=True),
        "file_size_bytes": sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        "page_count": sa.Column("page_count", sa.Integer(), nullable=True),
        "ingestion_error": sa.Column("ingestion_error", sa.Text(), nullable=True),
    }
    missing_columns = {
        name: column for name, column in missing_columns.items() if name not in document_columns
    }
    unique_constraints = {
        constraint.get("name") for constraint in inspector.get_unique_constraints("knowledge_documents")
    }
    if missing_columns or "uq_knowledge_documents_id_workspace" not in unique_constraints:
        with op.batch_alter_table("knowledge_documents") as batch:
            for column in missing_columns.values():
                batch.add_column(column)
            if "uq_knowledge_documents_id_workspace" not in unique_constraints:
                batch.create_unique_constraint(
                    "uq_knowledge_documents_id_workspace", ["id", "workspace_id"]
                )
    document_indexes = {index.get("name") for index in inspector.get_indexes("knowledge_documents")}
    if "ix_knowledge_documents_workspace_status" not in document_indexes:
        op.create_index(
            "ix_knowledge_documents_workspace_status",
            "knowledge_documents",
            ["workspace_id", "status"],
        )
    if "knowledge_chunks" not in tables:
        op.create_table(
            "knowledge_chunks",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workspace_id", sa.String(length=36), nullable=False),
            sa.Column("document_id", sa.String(length=36), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("page_number", sa.Integer(), nullable=True),
            sa.Column("content_text", sa.Text(), nullable=False),
            sa.Column("embedding_json", sa.JSON(), nullable=False),
            sa.Column("embedding_model", sa.String(length=120), nullable=False),
            sa.Column("embedding_dimensions", sa.Integer(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("chunk_index >= 0", name="ck_knowledge_chunks_index_nonnegative"),
            sa.CheckConstraint("embedding_dimensions > 0", name="ck_knowledge_chunks_embedding_dims"),
            sa.ForeignKeyConstraint(
                ["document_id", "workspace_id"],
                ["knowledge_documents.id", "knowledge_documents.workspace_id"],
                name="fk_knowledge_chunks_document_workspace",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunks_doc_index"),
        )
    chunk_indexes = (
        {index.get("name") for index in inspector.get_indexes("knowledge_chunks")}
        if "knowledge_chunks" in tables
        else set()
    )
    if "ix_knowledge_chunks_workspace_document" not in chunk_indexes:
        op.create_index(
            "ix_knowledge_chunks_workspace_document",
            "knowledge_chunks",
            ["workspace_id", "document_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "knowledge_chunks" in tables:
        indexes = {index.get("name") for index in inspector.get_indexes("knowledge_chunks")}
        if "ix_knowledge_chunks_workspace_document" in indexes:
            op.drop_index("ix_knowledge_chunks_workspace_document", table_name="knowledge_chunks")
        op.drop_table("knowledge_chunks")
    if "knowledge_documents" in tables:
        indexes = {index.get("name") for index in inspector.get_indexes("knowledge_documents")}
        constraints = {
            constraint.get("name")
            for constraint in inspector.get_unique_constraints("knowledge_documents")
        }
        columns = {column["name"] for column in inspector.get_columns("knowledge_documents")}
        removable = {"source_filename", "media_type", "file_size_bytes", "page_count", "ingestion_error"} & columns
        if "ix_knowledge_documents_workspace_status" in indexes:
            op.drop_index("ix_knowledge_documents_workspace_status", table_name="knowledge_documents")
        if removable or "uq_knowledge_documents_id_workspace" in constraints:
            with op.batch_alter_table("knowledge_documents") as batch:
                if "uq_knowledge_documents_id_workspace" in constraints:
                    batch.drop_constraint("uq_knowledge_documents_id_workspace", type_="unique")
                for column in sorted(removable):
                    batch.drop_column(column)
