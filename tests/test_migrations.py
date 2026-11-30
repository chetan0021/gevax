from alembic.config import Config
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    inspect,
)

from alembic import command
from gevax.migration_safety import assert_isolated_sqlite_database


def test_initial_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_path = tmp_path / "migration-test.sqlite"
    database_url = f"sqlite:///{db_path.as_posix()}"
    assert_isolated_sqlite_database(database_url, tmp_path)
    # env.py loads project .env after the test starts, so set a process-level
    # SQLite URL to keep this test isolated from any configured remote database.
    monkeypatch.setenv("GEVAX_DATABASE_URL", database_url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", database_url)
    assert_isolated_sqlite_database(cfg.get_main_option("sqlalchemy.url"), tmp_path)
    command.upgrade(cfg, "head")
    engine = create_engine(database_url)
    tables = set(inspect(engine).get_table_names())
    assert {
        "workspaces",
        "users",
        "workflows",
        "workflow_versions",
        "voice_sessions",
        "executions",
        "execution_steps",
        "workspace_tasks",
        "knowledge_chunks",
        "integration_credentials",
        "oauth_transactions",
    } <= tables
    integration_columns = {
        column["name"] for column in inspect(engine).get_columns("tool_integrations")
    }
    assert {
        "provider_key",
        "external_account_id",
        "external_account_label",
        "granted_scopes_json",
        "connection_status",
        "revision",
        "last_health_at",
    } <= integration_columns
    assert {"ciphertext_b64", "key_id", "nonce_b64", "credential_kind", "workspace_id"} <= {
        column["name"] for column in inspect(engine).get_columns("integration_credentials")
    }
    assert {
        "state_hash",
        "redirect_uri",
        "verifier_ciphertext_b64",
        "expires_at",
        "consumed_at",
    } <= {column["name"] for column in inspect(engine).get_columns("oauth_transactions")}
    assert "config_json" in {column["name"] for column in inspect(engine).get_columns("agents")}
    assert "workflow_version_id" in {
        column["name"] for column in inspect(engine).get_columns("approval_requests")
    }
    assert "integration_snapshot_json" in {
        column["name"] for column in inspect(engine).get_columns("approval_requests")
    }
    assert "session_resumption_handle" in {
        column["name"] for column in inspect(engine).get_columns("voice_sessions")
    }
    assert "sequence" in {
        column["name"] for column in inspect(engine).get_columns("conversation_messages")
    }
    assert "when" in {
        column["name"] for column in inspect(engine).get_columns("workflow_connections")
    }
    assert "source_filename" in {
        column["name"] for column in inspect(engine).get_columns("knowledge_documents")
    }
    assert "validation_json" in {
        column["name"] for column in inspect(engine).get_columns("workflow_versions")
    }
    assert "changes_json" in {
        column["name"] for column in inspect(engine).get_columns("workflow_versions")
    }
    command.downgrade(cfg, "base")
    assert not set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()


def test_secure_connection_migration_adds_to_legacy_0008_sqlite_schema(tmp_path, monkeypatch):
    db_path = tmp_path / "secure-connection-0008.sqlite"
    database_url = f"sqlite:///{db_path.as_posix()}"
    assert_isolated_sqlite_database(database_url, tmp_path)
    monkeypatch.setenv("GEVAX_DATABASE_URL", database_url)
    metadata = MetaData()
    Table(
        "workspaces",
        metadata,
        Column("id", String(36), primary_key=True),
        Column("name", String(120), nullable=False),
    )
    Table(
        "users",
        metadata,
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False),
    )
    Table(
        "tool_integrations",
        metadata,
        Column("id", String(36), primary_key=True),
        Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False),
        Column("tool_key", String(100), nullable=False),
        Column("display_name", String(160), nullable=False),
        Column("enabled", Boolean, nullable=False, default=False),
        Column("credential_ref", String(240)),
        Column("config_json", JSON, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
        UniqueConstraint("workspace_id", "tool_key"),
    )
    Table(
        "alembic_version",
        metadata,
        Column("version_num", String(32), primary_key=True, nullable=False),
    )
    engine = create_engine(database_url)
    metadata.create_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO alembic_version(version_num) VALUES ('0008_knowledge_chunks')"
        )
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")
    inspector = inspect(engine)
    assert {"integration_credentials", "oauth_transactions"} <= set(inspector.get_table_names())
    assert {"provider_key", "granted_scopes_json", "connection_status", "revision"} <= {
        column["name"] for column in inspector.get_columns("tool_integrations")
    }
    command.downgrade(cfg, "0008_knowledge_chunks")
    inspector = inspect(engine)
    assert not {"integration_credentials", "oauth_transactions"} & set(inspector.get_table_names())
    assert not {"provider_key", "granted_scopes_json", "connection_status", "revision"} & {
        column["name"] for column in inspector.get_columns("tool_integrations")
    }
    engine.dispose()
