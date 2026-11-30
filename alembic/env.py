import os
from logging.config import fileConfig
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool

from gevax.migration_safety import assert_migration_target, explicit_migration_authorization

PROJECT_ROOT = Path(__file__).resolve().parents[1]

load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)

import gevax.models  # noqa: F401 - registers model metadata
from alembic import context
from gevax.db import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
database_url = os.getenv("GEVAX_DATABASE_URL") or config.get_main_option("sqlalchemy.url")
command = getattr(getattr(config, "cmd_opts", None), "cmd", None)
operation = command if isinstance(command, str) else getattr(command, "__name__", None)
REMOTE_MIGRATION_AUTHORIZATION = explicit_migration_authorization(
    cli_arguments=context.get_x_argument(as_dictionary=True),
    config_attributes=config.attributes,
)
assert_migration_target(
    database_url,
    operation=operation,
    authorization=REMOTE_MIGRATION_AUTHORIZATION,
)
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(
        config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
