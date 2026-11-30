"""Fail-closed guards for Alembic migration targets."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

REMOTE_MIGRATION_CONFIRMATION = "I_APPROVE_REMOTE_SCHEMA_CHANGES"
READ_ONLY_ALEMBIC_COMMANDS = {"current", "check", "show"}


def explicit_migration_authorization(
    *, cli_arguments: dict[str, str] | None, config_attributes: dict | None
) -> str | None:
    """Read authorization only from an explicit Alembic -x argument or Config attribute."""
    attributes = config_attributes or {}
    arguments = cli_arguments or {}
    return attributes.get("remote_migration_confirmation") or arguments.get(
        "remote_migration_confirmation"
    )


def assert_migration_target(
    database_url: str,
    *,
    operation: str | None,
    authorization: str | None,
) -> None:
    """Permit local SQLite freely; require explicit Alembic authorization for PostgreSQL writes."""
    try:
        backend = make_url(database_url).get_backend_name()
    except (ArgumentError, TypeError, ValueError):
        raise RuntimeError("Alembic stopped: the database target URL is invalid.") from None

    if backend == "sqlite":
        return
    if backend != "postgresql":
        raise RuntimeError("Alembic stopped: only SQLite and PostgreSQL migration targets are allowed.")
    if operation in READ_ONLY_ALEMBIC_COMMANDS:
        return
    if authorization != REMOTE_MIGRATION_CONFIRMATION:
        raise RuntimeError(
            "Alembic stopped before connecting: PostgreSQL schema changes require an explicit "
            "Alembic authorization. No database URL or credentials were logged."
        )


def assert_isolated_sqlite_database(database_url: str, temporary_root: Path) -> None:
    """Ensure migration tests target a SQLite file beneath pytest's temporary directory."""
    try:
        url = make_url(database_url)
    except (ArgumentError, TypeError, ValueError):
        raise AssertionError("Migration test did not select a valid isolated SQLite URL.") from None
    if url.get_backend_name() != "sqlite" or url.database in {None, "", ":memory:"}:
        raise AssertionError("Migration test must use a temporary SQLite database file.")

    database_path = Path(url.database).resolve()
    root = temporary_root.resolve()
    try:
        database_path.relative_to(root)
    except ValueError:
        raise AssertionError("Migration test SQLite file is outside pytest's temporary directory.") from None
