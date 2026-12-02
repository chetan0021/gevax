"""Workspace-scoped document persistence, indexing, and semantic retrieval."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from gevax.document_intelligence import (
    CHUNK_MAX_CHARACTERS,
    MAX_EXTRACTED_CHARACTERS,
    ExtractedPage,
    chunk_pages,
)
from gevax.embeddings import Embedder, EmbeddingError, FastEmbedder
from gevax.models import AuditEvent, KnowledgeChunk, KnowledgeDocument
from gevax.security import Principal

MAX_INDEX_CHUNKS = 600
MAX_RETRIEVAL_CANDIDATES = 5000
MAX_SEARCH_RESULTS = 10
MIN_COSINE_SCORE = 0.28

_HINGLISH_TERM_MAP: dict[str, str] = {
    "chhutti": "छुट्टी leave",
    "chutti": "छुट्टी leave",
    "avkash": "अवकाश leave",
    "aag": "आग fire",
    "suraksha": "सुरक्षा safety",
    "khata": "खाता account",
    "anumati": "अनुमति approval",
    "ijazat": "अनुमति approval",
    "tankhwa": "वेतन payroll salary",
    "vetan": "वेतन payroll salary",
    "pehle": "पहले before",
    "pahle": "पहले before",
    "kitne": "कितने how many",
    "din": "दिन days",
    "kaunsa": "कौन सा which",
    "konsa": "कौन सा which",
    "kisko": "किसे to whom",
    "dena": "देना submit",
    "lena": "लेना request",
    "lene": "लेना request",
    "nikle": "निकलें exit",
    "milen": "मिलें assemble",
    "kidhar": "किधर where",
    "kahan": "कहाँ where",
    "kahaan": "कहाँ where",
    "kharab": "खराब broken fault",
    "garam": "गर्म overheating thermal",
    "मशीन": "मशीन machine",
    "गर्म": "गर्म overheating thermal",
    "मेंटेनेंस": "मेंटेनेंस maintenance",
    "प्रोसीजर": "प्रोसीजर procedure",
    "upkaran": "उपकरण equipment",
    "aur": "और",
    "ke": "के",
    "liye": "लिए",
    "mein": "में",
    "hota": "होता",
    "hai": "है",
}


def normalize_multilingual_query(query: str) -> str:
    """Normalize common Romanized Hinglish operational tokens to Hindi/English in-place."""
    words = query.split()
    changed = False
    normalized_words: list[str] = []
    for raw in words:
        clean = raw.strip(".,?!:;\"'()[]{}").lower()
        mapped = _HINGLISH_TERM_MAP.get(clean)
        if mapped:
            normalized_words.append(mapped)
            changed = True
        else:
            normalized_words.append(raw)
    if not changed:
        return query
    return " ".join(normalized_words)


@dataclass(frozen=True)
class KnowledgeHit:
    document_id: str
    title: str
    source_uri: str | None
    source_filename: str | None
    page_number: int | None
    chunk_index: int
    content: str
    score: float

    @property
    def reference(self) -> str:
        source = self.source_filename or self.title
        page = f", page {self.page_number}" if self.page_number is not None else ""
        return f"{source}{page}, section {self.chunk_index + 1}"

    def as_context(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "title": self.title,
            "source_uri": self.source_uri,
            "source_filename": self.source_filename,
            "page_number": self.page_number,
            "chunk_index": self.chunk_index,
            "reference": self.reference,
            "score": round(self.score, 4),
            "content": self.content,
        }


def _audit(session: Session, principal: Principal, action: str, document: KnowledgeDocument) -> None:
    session.add(
        AuditEvent(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type="knowledge_document",
            resource_id=document.id,
            details_json={"status": document.status},
        )
    )


def _document_text(pages: list[ExtractedPage]) -> str:
    text = "\n\n\f\n\n".join(page.text.strip() for page in pages if page.text.strip())
    if not text.strip():
        raise ValueError("Document has no extractable text.")
    if len(text) > MAX_EXTRACTED_CHARACTERS:
        raise ValueError("Extracted text exceeds the 1,000,000 character limit.")
    return text


def _set_failed(
    session: Session,
    document_id: str,
    message: str,
    *,
    fallback_status: str = "failed",
) -> KnowledgeDocument:
    document = session.get(KnowledgeDocument, document_id)
    if document is None:
        raise RuntimeError("Knowledge document disappeared during indexing.")
    document.status = fallback_status
    document.ingestion_error = message[:500]
    session.commit()
    return document


def _persist_vectors(
    session: Session,
    document: KnowledgeDocument,
    chunks: list[ExtractedPage],
    vectors: list[list[float]],
    model_name: str,
) -> KnowledgeDocument:
    if len(chunks) != len(vectors):
        raise EmbeddingError("The local embedding model returned an invalid number of vectors.")
    session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id))
    for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
        dimensions = len(vector)
        if dimensions == 0 or not all(math.isfinite(float(value)) for value in vector):
            raise EmbeddingError("The local embedding model returned an invalid vector.")
        session.add(
            KnowledgeChunk(
                workspace_id=document.workspace_id,
                document_id=document.id,
                chunk_index=index,
                page_number=chunk.page_number,
                content_text=chunk.text,
                embedding_json=vector,
                embedding_model=model_name,
                embedding_dimensions=dimensions,
                content_hash=hashlib.sha256(chunk.text.encode("utf-8")).hexdigest(),
            )
        )
    document.status = "ready"
    document.ingestion_error = None
    session.commit()
    return document


def index_document(
    session: Session,
    principal: Principal,
    *,
    title: str,
    pages: list[ExtractedPage],
    original_hash: str,
    source_uri: str | None = None,
    source_filename: str | None = None,
    media_type: str | None = None,
    file_size_bytes: int | None = None,
    page_count: int | None = None,
    embedder: Embedder | None = None,
) -> tuple[KnowledgeDocument, bool]:
    """Persist extracted text, then index it locally; never store the uploaded binary."""
    text = _document_text(pages)
    existing = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.workspace_id == principal.workspace_id,
            KnowledgeDocument.content_hash == original_hash,
        )
    )
    if existing is not None:
        return existing, True
    chunks = chunk_pages(pages, max_characters=CHUNK_MAX_CHARACTERS)
    if not chunks:
        raise ValueError("Document has no indexable text.")
    if len(chunks) > MAX_INDEX_CHUNKS:
        raise ValueError("Document would create more than 600 chunks; split it into smaller files.")

    document = KnowledgeDocument(
        workspace_id=principal.workspace_id,
        owner_id=principal.user_id,
        title=title[:240],
        content_text=text,
        content_hash=original_hash,
        source_uri=source_uri,
        status="processing",
        source_filename=source_filename,
        media_type=media_type,
        file_size_bytes=file_size_bytes,
        page_count=page_count,
    )
    session.add(document)
    session.flush()
    _audit(session, principal, "knowledge.ingestion_started", document)
    session.commit()

    active_embedder = embedder or FastEmbedder()
    try:
        vectors = active_embedder.embed([chunk.text for chunk in chunks])
        model_name = str(getattr(active_embedder, "model_name", "local-test-embedder"))
        return _persist_vectors(session, document, chunks, vectors, model_name), False
    except Exception as exc:  # noqa: BLE001 - rollback then persist a safe ingestion status
        session.rollback()
        message = (
            str(exc)
            if isinstance(exc, EmbeddingError)
            else "Document indexing failed. Check local embedding dependencies and retry."
        )
        return _set_failed(session, document.id, message), False


def reindex_document(
    session: Session,
    principal: Principal,
    document_id: str,
    *,
    embedder: Embedder | None = None,
) -> KnowledgeDocument | None:
    document = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.workspace_id == principal.workspace_id,
        )
    )
    if document is None:
        return None
    if document.media_type == "application/pdf":
        pages = [
            ExtractedPage(index + 1, text)
            for index, text in enumerate(document.content_text.split("\f"))
        ]
    else:
        pages = [ExtractedPage(None, document.content_text)]
    pages = [page for page in pages if page.text.strip()]
    previous_status = document.status
    chunks = chunk_pages(pages)
    if not chunks or len(chunks) > MAX_INDEX_CHUNKS:
        document.status = "failed"
        document.ingestion_error = "Saved text cannot be indexed within the current chunk limit."
        session.commit()
        return document

    document.status = "processing"
    document.ingestion_error = None
    _audit(session, principal, "knowledge.reindex_started", document)
    session.commit()
    active_embedder = embedder or FastEmbedder()
    try:
        vectors = active_embedder.embed([chunk.text for chunk in chunks])
        return _persist_vectors(
            session,
            document,
            chunks,
            vectors,
            str(getattr(active_embedder, "model_name", "local-test-embedder")),
        )
    except Exception as exc:  # noqa: BLE001 - rollback then preserve/report reindex state
        session.rollback()
        message = (
            str(exc)
            if isinstance(exc, EmbeddingError)
            else "Document indexing failed. Check local embedding dependencies and retry."
        )
        return _set_failed(
            session,
            document.id,
            message,
            fallback_status="ready" if previous_status == "ready" else "failed",
        )


def delete_document(
    session: Session, principal: Principal, document_id: str
) -> bool:
    document = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.workspace_id == principal.workspace_id,
        )
    )
    if document is None:
        return False
    _audit(session, principal, "knowledge.deleted", document)
    session.delete(document)
    session.commit()
    return True


def retrieve_knowledge(
    session: Session,
    workspace_id: str,
    query: str,
    *,
    limit: int = 5,
    embedder: Embedder | None = None,
) -> list[KnowledgeHit]:
    query = " ".join(query.split())
    if len(query) < 2:
        return []
    rows = list(
        session.execute(
            select(KnowledgeChunk, KnowledgeDocument)
            .join(
                KnowledgeDocument,
                (KnowledgeDocument.id == KnowledgeChunk.document_id)
                & (KnowledgeDocument.workspace_id == KnowledgeChunk.workspace_id),
            )
            .where(
                KnowledgeChunk.workspace_id == workspace_id,
                KnowledgeDocument.workspace_id == workspace_id,
                KnowledgeDocument.status == "ready",
            )
            .order_by(KnowledgeChunk.document_id, KnowledgeChunk.chunk_index)
            .limit(MAX_RETRIEVAL_CANDIDATES)
        ).all()
    )
    if not rows:
        return []
    active_embedder = embedder or FastEmbedder()
    active_model_name = getattr(active_embedder, "model_name", None)
    if active_model_name and any(
        chunk.embedding_model != active_model_name for chunk, _document in rows
    ):
        raise EmbeddingError(
            "Workspace knowledge uses an older embedding model. Reindex its documents before searching."
        )
    normalized_query = normalize_multilingual_query(query)
    query_vector = active_embedder.embed([normalized_query])[0]
    query_norm = math.sqrt(sum(float(value) ** 2 for value in query_vector))
    if query_norm == 0:
        return []
    hits: list[KnowledgeHit] = []
    for chunk, document in rows:
        vector = chunk.embedding_json
        if chunk.embedding_dimensions != len(query_vector) or len(vector) != len(query_vector):
            continue
        doc_norm = math.sqrt(sum(float(value) ** 2 for value in vector))
        if doc_norm == 0:
            continue
        score = sum(float(left) * float(right) for left, right in zip(query_vector, vector, strict=True)) / (query_norm * doc_norm)
        if score < MIN_COSINE_SCORE:
            continue
        hits.append(
            KnowledgeHit(
                document_id=document.id,
                title=document.title,
                source_uri=document.source_uri,
                source_filename=document.source_filename,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content_text,
                score=score,
            )
        )
    hits.sort(key=lambda hit: (-hit.score, hit.document_id, hit.chunk_index))
    return hits[: max(1, min(limit, MAX_SEARCH_RESULTS))]
