from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from alembic import command
from gevax.migration_safety import assert_isolated_sqlite_database
from gevax.models import User, Workspace
from gevax.seed import seed_demo


def test_demo_seed_is_repeatable_and_hashes_passwords(tmp_path, monkeypatch):
    database_url = f"sqlite:///{(tmp_path / 'seed.sqlite').as_posix()}"
    assert_isolated_sqlite_database(database_url, tmp_path)
    monkeypatch.setenv("GEVAX_ENV", "development")
    monkeypatch.setenv("GEVAX_DATABASE_URL", database_url)
    monkeypatch.delenv("GEVAX_DEMO_OWNER_PASSWORD", raising=False)
    monkeypatch.delenv("GEVAX_DEMO_MEMBER_PASSWORD", raising=False)

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url)
    assert_isolated_sqlite_database(config.get_main_option("sqlalchemy.url"), tmp_path)
    command.upgrade(config, "head")
    seed_demo()
    seed_demo()

    engine = create_engine(database_url)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Workspace)) == 1
        users = list(session.scalars(select(User).order_by(User.email)))
        assert [user.email for user in users] == ["member@localhost", "owner@localhost"]
        assert all(user.password_hash.startswith("scrypt$") for user in users)
        assert all(len(user.password_hash) > 40 for user in users)
    engine.dispose()
