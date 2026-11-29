"""Database engine and session lifecycle."""

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from starlette.requests import HTTPConnection

from gevax.config import Settings


class Base(DeclarativeBase):
    pass


def make_engine(settings: Settings):
    connect_args = (
        {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    )
    engine_options = {"connect_args": connect_args, "pool_pre_ping": True}
    if not settings.database_url.startswith("sqlite"):
        engine_options.update(
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_seconds,
            pool_recycle=settings.db_pool_recycle_seconds,
            connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
        )
    engine = create_engine(settings.database_url, **engine_options)
    if settings.database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def make_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session(request: HTTPConnection) -> Generator[Session, None, None]:
    with request.app.state.SessionLocal() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
