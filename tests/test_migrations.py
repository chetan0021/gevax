from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command


def test_initial_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    monkeypatch.delenv("GEVAX_DATABASE_URL", raising=False)
    db_path = tmp_path / "migration-test.sqlite"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.upgrade(cfg, "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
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
    } <= tables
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
    assert "validation_json" in {
        column["name"] for column in inspect(engine).get_columns("workflow_versions")
    }
    assert "changes_json" in {
        column["name"] for column in inspect(engine).get_columns("workflow_versions")
    }
    command.downgrade(cfg, "base")
    assert not set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()
