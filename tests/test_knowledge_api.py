from __future__ import annotations

from hashlib import sha256

from sqlalchemy import func, select

from gevax.document_intelligence import ExtractedPage
from gevax.knowledge_service import index_document, retrieve_knowledge
from gevax.models import KnowledgeChunk, User
from gevax.security import Principal


def test_upload_indexes_text_deduplicates_and_returns_retrieval_source(client):
    content = b"# Emergency policy\n\nDuring a fire, staff should use the east exit and meet outside."
    headers = {"X-File-Name": "emergency.md"}
    first = client.post(
        "/v1/knowledge/documents/upload", headers={**headers, **client.owner_headers}, content=content
    )
    assert first.status_code == 201
    created = first.json()
    assert created["status"] == "ready"
    assert created["source_filename"] == "emergency.md"
    assert created["media_type"] == "text/markdown"
    assert created["file_size_bytes"] == len(content)

    duplicate = client.post(
        "/v1/knowledge/documents/upload", headers={**headers, **client.owner_headers}, content=content
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == created["id"]
    assert duplicate.json()["deduplicated"] is True

    response = client.get(
        "/v1/knowledge/search",
        params={"q": "What exit during a fire?"},
        headers=client.owner_headers,
    )
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["document_id"] == created["id"]
    assert result["reference"] == "emergency.md, section 1"
    assert "east exit" in result["excerpt"]


def test_document_list_reindex_and_delete_are_workspace_scoped(client):
    uploaded = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "staff.txt", **client.owner_headers},
        content=b"Staff can request vacation by submitting a leave form to the supervisor.",
    )
    document_id = uploaded.json()["id"]

    same_workspace = client.get("/v1/knowledge/documents", headers=client.member_headers)
    assert same_workspace.status_code == 200
    assert any(row["id"] == document_id for row in same_workspace.json())

    other_workspace = client.get("/v1/knowledge/documents", headers=client.other_headers)
    assert other_workspace.status_code == 200
    assert all(row["id"] != document_id for row in other_workspace.json())
    hidden = client.get(
        "/v1/knowledge/search",
        params={"q": "vacation leave request"},
        headers=client.other_headers,
    )
    assert hidden.status_code == 200
    assert hidden.json()["results"] == []
    assert client.delete(
        f"/v1/knowledge/documents/{document_id}", headers=client.other_headers
    ).status_code == 404

    reindexed = client.post(
        f"/v1/knowledge/documents/{document_id}/reindex", headers=client.owner_headers
    )
    assert reindexed.status_code == 200
    assert reindexed.json()["status"] == "ready"
    with client.app.state.SessionLocal() as session:
        assert session.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(
                KnowledgeChunk.document_id == document_id
            )
        ) >= 1

    deleted = client.delete(
        f"/v1/knowledge/documents/{document_id}", headers=client.owner_headers
    )
    assert deleted.status_code == 204
    with client.app.state.SessionLocal() as session:
        assert session.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(
                KnowledgeChunk.document_id == document_id
            )
        ) == 0


def test_failed_reindex_keeps_previous_ready_chunks(client):
    uploaded = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "procedure.txt", **client.owner_headers},
        content=b"If the alarm sounds, leave the building through the east exit.",
    )
    document_id = uploaded.json()["id"]

    class BrokenEmbedder:
        model_name = "broken-test-model"

        def embed(self, _texts):
            raise RuntimeError("implementation detail must not be returned")

    client.app.state.knowledge_embedder = BrokenEmbedder()
    response = client.post(
        f"/v1/knowledge/documents/{document_id}/reindex", headers=client.owner_headers
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert "implementation detail" not in response.json()["ingestion_error"]
    with client.app.state.SessionLocal() as session:
        assert session.scalar(
            select(func.count()).select_from(KnowledgeChunk).where(
                KnowledgeChunk.document_id == document_id
            )
        ) >= 1


def test_upload_and_search_reject_invalid_requests_and_return_no_result_cleanly(client):
    invalid = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "photo.png", **client.owner_headers},
        content=b"not an allowed document",
    )
    assert invalid.status_code == 422

    no_result = client.get("/v1/knowledge/search", params={"q": "astronomy"}, headers=client.owner_headers)
    assert no_result.status_code == 200
    assert no_result.json()["results"] == []

    malformed = client.get("/v1/knowledge/search", params={"q": "x"}, headers=client.owner_headers)
    assert malformed.status_code == 422


def test_search_explains_when_documents_need_reindexing_for_current_model(client):
    class OldModelEmbedder:
        model_name = "BAAI/bge-small-en-v1.5"

        def embed(self, texts):
            return [[1.0] + [0.0] * 383 for _ in texts]

    class CurrentEmbedder:
        model_name = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

        def embed(self, texts):
            return [[1.0] + [0.0] * 383 for _ in texts]

    client.app.state.knowledge_embedder = OldModelEmbedder()
    uploaded = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "legacy-policy.txt", **client.owner_headers},
        content=b"Employees must get manager approval before changing account information.",
    )
    assert uploaded.status_code == 201

    client.app.state.knowledge_embedder = CurrentEmbedder()
    response = client.get(
        "/v1/knowledge/search",
        params={"q": "Who approves account changes?"},
        headers=client.owner_headers,
    )

    assert response.status_code == 503
    assert "Reindex its documents" in response.json()["detail"]


def test_upload_without_authentication_is_rejected(client):
    response = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "notes.txt"},
        content=b"A private note.",
    )
    assert response.status_code == 401


def test_semantic_retrieval_finds_paraphrase_and_ranks_the_matching_chunk(client):
    class ConceptEmbedder:
        model_name = "test-concepts"

        def embed(self, texts):
            vectors = []
            for text in texts:
                vector = [0.0] * 384
                tokens = {word.strip(".,!?;:") for word in text.lower().split()}
                if tokens & {"vacation", "holiday", "leave", "paid"}:
                    vector[0] = 1.0
                if tokens & {"vehicle", "engine", "oil"}:
                    vector[1] = 1.0
                vectors.append(vector)
            return vectors

    embedder = ConceptEmbedder()
    with client.app.state.SessionLocal() as session:
        owner = session.scalar(select(User).where(User.email == "owner@test.local"))
        principal = Principal(owner.id, owner.workspace_id, owner.role)
        index_document(
            session,
            principal,
            title="Leave procedure",
            pages=[ExtractedPage(4, "Employees may request paid leave from the supervisor.")],
            original_hash=sha256(b"leave-policy").hexdigest(),
            source_filename="leave.pdf",
            media_type="application/pdf",
            file_size_bytes=1024,
            page_count=7,
            embedder=embedder,
        )
        result = retrieve_knowledge(
            session, principal.workspace_id, "How do I use vacation?", embedder=embedder
        )
    assert result
    assert result[0].reference == "leave.pdf, page 4, section 1"
    assert "paid leave" in result[0].content
