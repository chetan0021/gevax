from pathlib import Path

import pytest
from alembic.config import Config

from alembic import command
from gevax.migration_safety import (
    REMOTE_MIGRATION_CONFIRMATION,
    assert_isolated_sqlite_database,
    assert_migration_target,
    explicit_migration_authorization,
)


def test_sqlite_migration_target_is_allowed_without_remote_opt_in(tmp_path):
    target = f"sqlite:///{(tmp_path / 'safe.sqlite').as_posix()}"
    assert_migration_target(target, operation="upgrade", authorization=None)
    assert_isolated_sqlite_database(target, tmp_path)


def test_postgres_migration_target_requires_explicit_process_authorization():
    target = "postgresql+psycopg://user:secret@db.example.test:5432/app"
    with pytest.raises(RuntimeError, match="explicit Alembic authorization") as exc:
        assert_migration_target(target, operation="upgrade", authorization=None)
    assert "secret" not in str(exc.value)
    assert "db.example.test" not in str(exc.value)


def test_postgres_authorization_is_exact_and_not_boolean_like():
    target = "postgresql+psycopg://user:secret@db.example.test:5432/app"
    for authorization in (None, "true", "yes", "I_APPROVE"):
        with pytest.raises(RuntimeError, match="stopped before connecting"):
            assert_migration_target(target, operation="downgrade", authorization=authorization)

    assert_migration_target(
        target,
        operation="upgrade",
        authorization=REMOTE_MIGRATION_CONFIRMATION,
    )


def test_read_only_revision_inspection_does_not_require_write_authorization():
    target = "postgresql+psycopg://user:secret@db.example.test:5432/app"
    assert_migration_target(target, operation="current", authorization=None)


def test_remote_write_authorization_requires_an_explicit_alembic_argument_or_attribute(monkeypatch):
    assert explicit_migration_authorization(
        cli_arguments=None, config_attributes=None
    ) is None
    assert explicit_migration_authorization(
        cli_arguments={"remote_migration_confirmation": REMOTE_MIGRATION_CONFIRMATION},
        config_attributes=None,
    ) == REMOTE_MIGRATION_CONFIRMATION
    assert explicit_migration_authorization(
        cli_arguments=None,
        config_attributes={"remote_migration_confirmation": REMOTE_MIGRATION_CONFIRMATION},
    ) == REMOTE_MIGRATION_CONFIRMATION

    # A .env or process environment value is not consulted by this function.
    monkeypatch.setenv("GEVAX_ALLOW_REMOTE_MIGRATIONS", REMOTE_MIGRATION_CONFIRMATION)
    authorization = explicit_migration_authorization(cli_arguments=None, config_attributes=None)
    assert authorization is None
    with pytest.raises(RuntimeError, match="stopped before connecting"):
        assert_migration_target(
            "postgresql+psycopg://user:secret@db.example.test/app",
            operation="upgrade",
            authorization=authorization,
        )


def test_programmatic_alembic_upgrade_refuses_postgres_before_connecting(monkeypatch):
    marker = "safety-test-secret"
    monkeypatch.setenv(
        "GEVAX_DATABASE_URL",
        f"postgresql+psycopg://user:{marker}@127.0.0.1:5432/should_not_connect",
    )
    monkeypatch.delenv("GEVAX_ALLOW_REMOTE_MIGRATIONS", raising=False)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", "sqlite:///should-not-be-used.sqlite")

    with pytest.raises(RuntimeError, match="stopped before connecting") as exc:
        command.upgrade(cfg, "head")
    assert marker not in str(exc.value)
    assert "127.0.0.1" not in str(exc.value)


def test_migration_test_guard_rejects_postgres_and_out_of_tree_sqlite(tmp_path):
    with pytest.raises(AssertionError, match="temporary SQLite"):
        assert_isolated_sqlite_database(
            "postgresql+psycopg://user:secret@db.example.test/app", tmp_path
        )
    with pytest.raises(AssertionError, match="outside pytest"):
        assert_isolated_sqlite_database(
            f"sqlite:///{(Path.cwd() / 'not-temporary.sqlite').as_posix()}", tmp_path
        )
