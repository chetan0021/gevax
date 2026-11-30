import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from gevax.config import Settings
from gevax.db import Base
from gevax.main import app
from gevax.models import User, Workspace
from gevax.security import hash_password, issue_token


class TestEmbedder:
    model_name = "test-hash-384"
    dimensions = 384

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dimensions
            tokens = (
                word.lower().strip(".,!?;:").rstrip("s")
                for word in text.split()
            )
            for token in tokens:
                index = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % self.dimensions
                vector[index] += 1.0
            vectors.append(vector)
        return vectors


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        environment="test", database_url="sqlite://", auth_secret="test-secret-that-is-long-enough"
    )
    app.state.engine = engine
    app.state.SessionLocal = factory
    previous_embedder = app.state.knowledge_embedder
    app.state.knowledge_embedder = TestEmbedder()
    app.state.settings = settings
    with factory() as session:
        workspace = Workspace(name="Test workspace")
        session.add(workspace)
        session.flush()
        owner = User(
            workspace_id=workspace.id,
            email="owner@test.local",
            password_hash=hash_password("owner-password-123"),
            role="owner",
        )
        member = User(
            workspace_id=workspace.id,
            email="member@test.local",
            password_hash=hash_password("member-password-123"),
            role="member",
        )
        other_workspace = Workspace(name="Other workspace")
        session.add(other_workspace)
        session.flush()
        other = User(
            workspace_id=other_workspace.id,
            email="other@test.local",
            password_hash=hash_password("other-password-123"),
            role="owner",
        )
        session.add_all([owner, member, other])
        session.commit()
        owner_token = issue_token(owner, settings)
        member_token = issue_token(member, settings)
        other_token = issue_token(other, settings)
    client = TestClient(app, raise_server_exceptions=False)
    client.owner_headers = {"Authorization": f"Bearer {owner_token}"}
    client.member_headers = {"Authorization": f"Bearer {member_token}"}
    client.other_headers = {"Authorization": f"Bearer {other_token}"}
    yield client
    client.close()
    app.state.knowledge_embedder = previous_embedder
    Base.metadata.drop_all(engine)
    engine.dispose()
