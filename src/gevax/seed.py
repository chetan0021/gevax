"""Seed local development identities and workspace; never used in production."""

import os
import secrets

from sqlalchemy import select

from gevax.config import Settings
from gevax.db import make_engine, make_session_factory
from gevax.models import User, Workspace
from gevax.security import hash_password


def seed_demo() -> None:
    settings = Settings.from_env()
    if settings.environment != "development":
        raise RuntimeError("Demo seed is disabled outside development")
    owner_password = os.getenv("GEVAX_DEMO_OWNER_PASSWORD") or secrets.token_urlsafe(32)
    member_password = os.getenv("GEVAX_DEMO_MEMBER_PASSWORD") or secrets.token_urlsafe(32)
    if len(owner_password) < 12 or len(member_password) < 12:
        raise RuntimeError("Demo passwords must be at least 12 characters")
    engine = make_engine(settings)
    SessionLocal = make_session_factory(engine)
    try:
        with SessionLocal() as session, session.begin():
            workspaces = list(
                session.scalars(
                    select(Workspace).where(Workspace.name == settings.demo_workspace_name)
                )
            )
            if len(workspaces) > 1:
                raise RuntimeError(
                    "Configured demo workspace name matches multiple rows; resolve duplicates first"
                )
            workspace = workspaces[0] if workspaces else None
            if workspace is None:
                workspace = Workspace(name=settings.demo_workspace_name)
                session.add(workspace)
                session.flush()
            demo_users = (
                (settings.demo_user_email, owner_password, "owner"),
                ("member@localhost", member_password, "member"),
            )
            if demo_users[0][0] == demo_users[1][0]:
                raise RuntimeError(
                    "GEVAX_DEMO_USER_EMAIL must differ from the reserved member@localhost account"
                )
            for email, password, role in demo_users:
                user = session.scalar(
                    select(User).where(User.workspace_id == workspace.id, User.email == email)
                )
                if user is None:
                    session.add(
                        User(
                            workspace_id=workspace.id,
                            email=email,
                            password_hash=hash_password(password),
                            role=role,
                        )
                    )
                elif email == settings.demo_user_email and (
                    not user.active or user.role not in {"owner", "admin"}
                ):
                    raise RuntimeError(
                        "Configured demo user exists but is inactive or lacks owner/admin role; "
                        "resolve that record without deleting it"
                    )
    finally:
        engine.dispose()


if __name__ == "__main__":
    seed_demo()
