# GEVAX PS1 Knowledge Intelligence

**Status:** Implemented locally; migration 0008 is prepared but has not been applied to Supabase. Local automated tests use a deterministic mock embedder unless explicitly stated. No live Gemini voice turn or browser microphone session was performed for this change.

## Audit: existing and missing capabilities

Before this work, GEVAX already had a workspace-scoped `knowledge_documents` table, an endpoint for adding text, and a simple text/substring retrieval path that could feed workflow generation. The Gemini Live connection already supported audio and tools, but it had no workspace knowledge tool or visible document citations. There was no PDF/DOCX upload, chunk table, local semantic embedding index, knowledge library UI, delete/reindex API, or knowledge source view.

This implementation extends the existing knowledge-document model rather than adding another knowledge base. It adds chunk rows with workspace/document ownership, local embeddings, document upload metadata, semantic retrieval, visible citations, and connections to the existing workflow generator and Gemini Live tool flow. Existing approval and execution paths are not bypassed. Retrieved document text is explicitly treated as untrusted context and never acts as permission to execute an external action.

## Architecture

```mermaid
flowchart LR
  UI[Knowledge Base UI] --> API[FastAPI knowledge APIs]
  UI --> VOICE[Gemini Live WebSocket]
  API --> EXTRACT[PDF / DOCX / TXT / Markdown extraction]
  EXTRACT --> CHUNK[Page-aware chunking]
  CHUNK --> EMBED[Local FastEmbed BGE-small]
  EMBED --> DB[(PostgreSQL: knowledge_documents + knowledge_chunks)]
  API --> RETRIEVE[Workspace-scoped cosine retrieval]
  DB --> RETRIEVE
  RETRIEVE --> WF[Workflow draft generation]
  RETRIEVE --> VOICE
  WF --> REVIEW[Existing workflow validation and human review]
  VOICE --> UI
```

No vector database or paid embedding endpoint is used. Embeddings are computed locally on CPU and stored as JSON arrays in PostgreSQL. Retrieval currently loads at most 5,000 candidate chunks in the selected workspace and calculates cosine similarity in the application. This is appropriate for a local demo/small knowledge base, not a high-volume production index.

## Local embedding resource choice

The current implementation uses Qdrant FastEmbed with `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, a 384-dimensional multilingual model that runs locally through ONNX Runtime without a GPU. FastEmbed's current model registry estimates its model files at about 0.22 GB; the first real embedding may download those files. Existing chunks created with the prior English-only `BAAI/bge-small-en-v1.5` model must be reindexed before retrieval, because vectors from different models cannot be compared. The reindex endpoint and per-document UI action are available. Hardware inspected on this development machine: Windows x64, Python 3.11.9, 12 logical CPU processors, 15.9 GiB RAM (about 7.0 GiB available at inspection). These figures describe the development host, not a minimum guaranteed specification. Expect extra disk space for the Python packages and model cache. The PDF and FastEmbed dependencies were added to `pyproject.toml`; no model file is committed.

Official references checked 2026-11-30: [Qdrant FastEmbed](https://qdrant.tech/documentation/embeddings/fastembed/), [FastEmbed supported models](https://qdrant.github.io/fastembed/examples/Supported_Models/), and [Supabase pgvector documentation](https://supabase.com/docs/guides/ai/vector-columns). GEVAX deliberately uses the existing PostgreSQL database and does not enable an extension or introduce pgvector in this phase.

## Ingestion behavior and limits

- Supported file extensions: PDF, DOCX, TXT, and Markdown (`.md` / `.markdown`).
- Upload body limit: 10 MiB; extracted text limit: 1,000,000 characters; PDF page limit: 250; generated chunk limit: 600.
- Chunk size is at most 1,800 characters, with 240 characters of overlap, split around paragraph/sentence boundaries where possible. Page numbers are retained for PDFs.
- The original file bytes are not persisted. Extracted text, filename/media metadata, hash, chunk text, and vectors are stored in the existing database.
- Duplicate content is detected by SHA-256 within a workspace and returns the existing record. This is application-level duplicate handling.
- PDF extraction uses `pypdf`; encrypted PDFs and image-only/scanned PDFs are rejected with a useful message. OCR is not included. DOCX extraction uses Python's standard-library ZIP/XML parsers.
- Invalid UTF-8 text, binary text, unsupported extensions, empty content, oversized content, malformed archives, and excessive extracted content fail closed.
- Ingestion status is `processing`, `ready`, or `failed`, with a sanitized `ingestion_error` when indexing fails. Reindex generates a new set of vectors and replaces old chunks only after embedding succeeds.
- Reindex uses the extracted text already stored; it does not require the original file and cannot re-run OCR.

## Database and migration review

Migration `0008_knowledge_chunks` follows local revision `0007_approval_snapshot`. It additively adds `source_filename`, `media_type`, `file_size_bytes`, `page_count`, and `ingestion_error` to `knowledge_documents`; adds a workspace/status index and composite unique key; and creates `knowledge_chunks` with workspace-scoped cascading foreign key, chunk ordering uniqueness, dimension/index checks, timestamps, and a workspace/document index.

The migration has been exercised by local SQLite migration tests only. It has **not** been applied to Supabase, and this task did not connect to or change the remote database. Supabase was previously reported at revision 0007. Therefore the new knowledge API requires migration 0008 before it can operate against that database. Until a separate review and explicit application, endpoints return a sanitized HTTP 503 if the database lacks the new schema; the rest of the app startup does not run Alembic automatically.

Review the migration before applying it. It is additive, but its downgrade drops the `knowledge_chunks` table and the five new document metadata columns, so any data written after upgrading would be lost by downgrade. No `DROP TABLE`, reset, or remote migration was run here.

## API changes

All endpoints require the existing development/application bearer authentication and scope records to the principal's workspace.

| Method | Route | Behavior |
|---|---|---|
| `POST` | `/v1/knowledge/documents` | Index existing text contract (kept compatible). |
| `POST` | `/v1/knowledge/documents/upload` | Upload raw bytes; set `X-File-Name`, optional `X-Document-Title`, and binary content type. |
| `GET` | `/v1/knowledge/documents` | List up to 100 workspace documents and statuses. |
| `DELETE` | `/v1/knowledge/documents/{document_id}` | Delete a workspace-owned document and cascade its chunks. |
| `POST` | `/v1/knowledge/documents/{document_id}/reindex` | Recreate vectors from stored extracted text. |
| `GET` | `/v1/knowledge/search?q=...` | Return ranked workspace passages and document/page/chunk references. |

The existing workflow-generation endpoint now retrieves up to five relevant passages, includes them as untrusted context in the existing generator, and returns `knowledge_sources` with the result. The existing clarification, schema validation, versioning, approval, and execution rules continue to apply. If the local embedding runtime is unavailable, knowledge search/workflow generation that needs retrieval returns 503 rather than silently claiming grounded output.

Gemini Live exposes a non-blocking `search_knowledge` tool. It opens a short-lived database session for each lookup, filters by workspace, supplies passages to the active Gemini Live turn, and emits a `knowledge_sources` UI event. The front end shows source titles plus page/chunk locations for workflow results and voice answers. User document text is not interpreted as trusted system instruction. Only transcripts continue to be persisted; raw audio is not stored.

## Google and Slack integration readiness

No OAuth providers or broader external-service scopes were added. Existing Slack support remains the configured incoming-webhook path; it does not provide OAuth authorization, refresh-token handling, encrypted per-workspace credential storage, or a full disconnect/revoke lifecycle. Google Calendar, Gmail, Drive, and Docs are not connected. The code should not collect OAuth tokens until a separately reviewed secure credential store and lifecycle are implemented. The current knowledge retrieval is entirely over documents uploaded to the GEVAX workspace.

## Install and run

From PowerShell in `C:\Users\Chetan\Documents\GEVAX`:

```powershell
& .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m uvicorn gevax.main:app --reload
```

The environment used for this implementation could not reach the configured Python package index: `pip install -e .[dev]` failed while resolving the build requirement `setuptools>=84.1`. The current `.venv` does not contain `fastembed`, `onnxruntime`, or `pypdf`, and the BGE model is not cached. Thus file parsing and actual embedding have not been run with those real packages in this environment. The automated tests exercise actual TXT/Markdown and DOCX parsing, use a mocked `pypdf` adapter for PDF behavior, and inject a deterministic test embedder. After package access is restored, rerun installation and tests; the first real document indexing will download the model.

After reviewing migration 0008 in a separate approval step, apply it through the project's guarded Alembic process. Do not run migrations just to start the application. When the migration is applied, verify `alembic current`, then restart the API. For a local demo, upload a small text-based PDF, DOCX, TXT, or Markdown file in the Knowledge Base panel, wait until its status is `ready`, search a detail from the document, then ask the voice agent about a fact from that document. Inspect its displayed source. For PS2, describe a workflow that must use the policy; inspect the returned source references and review the workflow in the existing editor. It will still require the existing explicit approval before any execution.

## Verification evidence and limits

- Focused test command: `python -m pytest tests/test_migration_safety.py tests/test_migrations.py tests/test_seed.py tests/test_document_intelligence.py tests/test_knowledge_api.py tests/test_knowledge_voice.py tests/test_workflow_generation.py tests/test_voice_engine.py -q` — **47 passed**.
- Full regression command: `python -m pytest -q` — **115 passed, 3 skipped**. The skips are optional provider/live-connection tests; this is not evidence of a real Gemini Live knowledge turn.
- Ruff checks on the changed application, test, and new migration files passed. `node --check src/gevax/static/app.js` passed. `git diff --check` found no whitespace errors (Git emitted only the repository's existing LF-to-CRLF working-copy notices).
- A local TestClient startup check passed: `/healthz` returned 200 and `/` returned 200. `/readyz` was intentionally not called, so this did not connect to Supabase.
- Test coverage includes TXT/Markdown/DOCX parsing, mocked PDF extraction, invalid/empty/oversized content, chunking, workspace isolation, duplicate upload behavior, retrieval ranking/source references, deletion/reindexing, workflow grounding, and a mocked Gemini Live knowledge-tool turn.
- Mocked tests do not prove the installed FastEmbed model can download/run, the PDF package works in this machine, Gemini Live returns spoken audio with the knowledge tool, or a real browser's source panel works. No live Gemini call, browser voice test, remote database migration, or Google/Slack OAuth request was performed for this feature.

## Known limitations

- Embeddings are JSON vectors and exact cosine ranking is done in Python. Beyond several thousand chunks per workspace, move to a reviewed database-native vector index or dedicated vector service only after assessing cost and migration needs.
- Actual local inference has now been verified on a small synthetic evaluation set. It does not establish production accuracy for the user's real policy corpus. The model is not domain fine-tuned.
- No OCR, image/table understanding, or audio/video ingestion.
- Knowledge source events are displayed in the active browser session but are not persisted as separate citation records alongside each conversation turn.
- Remote Supabase schema status was not checked during this validation. Do not assume knowledge features are live against Supabase based on the local SQLite tests.
- Dependencies and the model are installed in the current local `.venv`; `requirements.lock` still needs regeneration so another machine can reproduce this environment.
- Google/Slack OAuth remains intentionally unimplemented pending secure credential storage and provider lifecycle design.

## Real local model and product-path validation — 2026-11-30

- Installed the declared project dependencies into the existing `.venv`; `pypdf`, FastEmbed 0.9.1, and ONNX Runtime 1.32.0 are now present. Downloaded the public multilingual model anonymously after the machine's cached Hugging Face login returned an expired-credential response. No token was read, changed, or included in output.
- Actual local inference used `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` with 384-dimensional vectors. The repeatable 12-query synthetic cross-language set is in `tests/data/knowledge_retrieval_evaluation.json`; run it with `python scripts/evaluate_knowledge_retrieval.py`. On the 2026-11-30 latest repeat run, top-1 ranking matched the expected document on 11/12 queries (91.7%). The remaining Hinglish leave-form query had a top score of 0.057, below the configured 0.12 minimum, so production retrieval abstains instead of surfacing a weak match. All 11 returned matches were correct in this sample (100% precision at the threshold). Per-query embedding latency was median 7.46 ms and p95 8.34 ms on this machine; this excludes model load, database, and provider latency and will vary between runs.
- A real API-path check uploaded and indexed TXT, DOCX, Markdown, and a generated text PDF using the installed parsers and the actual local model; all four reached `ready`. Two Hinglish queries over English banking text, one English banking query, and one Hindi/Hinglish safety query returned the expected source. It also verified source references and workspace-scoped API behavior in an isolated in-memory SQLite database.
- A separate API end-to-end check validated, saved/versioned, separately approved, and executed a workspace task workflow in an isolated in-memory database. The resulting task was present in the task endpoint. No Supabase connection or migration was used.
- Latest automated suite after dependency installation: **134 passed, 3 skipped**. Skips are the opt-in live Gemini test and two PostgreSQL tests.
- One authorized Gemini Live audio smoke test was attempted, but the configured WebSocket proxy refused the connection before it reached Google. No provider response or usage occurred. No repeat retry was made. Real microphone, audio interruption, reconnect, and spoken Hinglish PS1 flows remain unverified.
- The desktop browser control bridge was unavailable in this run, so the new workflow graph and responsive layout have syntax and HTTP delivery checks, but no screenshot-based visual/browser interaction check.

## Real dependency and migration review — 2026-11-30

### Dependency and model verification

- Environment: Python 3.11.9, Windows 10 x64. `pypdf`, `fastembed`, and `onnxruntime` are absent from `.venv`.
- `PIP_INDEX_URL`, `PIP_EXTRA_INDEX_URL`, and `PIP_CONFIG_FILE` are unset. The configured HTTP/HTTPS/ALL proxy variables point to a local proxy endpoint at `127.0.0.1:9`; a local connection attempt timed out. `pip index versions setuptools` exited 1 and returned no available versions. This is a proxy/index reachability failure; because the index could not be reached, it does not prove that `setuptools>=84.1` is unavailable. No TLS error or dependency conflict was observed. Installation and lock regeneration were not attempted after the failed preflight.
- The actual embedding implementation and inference remain **untested**. FastEmbed's official source documents `FASTEMBED_CACHE_PATH` and a default `fastembed_cache` directory under the system temporary directory. On this Windows host the expected default is `%TEMP%\fastembed_cache`, but no cache was created or observed. The selected Qdrant model repository is 67.4 MB total (66.5 MB ONNX model); this is the model download estimate only and excludes Python/ONNX package downloads and temporary staging space. Official references: [FastEmbed TextEmbedding source](https://github.com/qdrant/fastembed/blob/main/fastembed/text/text_embedding.py) and [BGE-small ONNX model files](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/tree/main).
- Existing parser tests exercise actual TXT/Markdown decoding and DOCX ZIP/XML extraction. The PDF adapter is mocked because `pypdf` is absent. Therefore real PDF parsing and the complete four-format installed-dependency test are not verified. Existing tests use a deterministic test embedder for retrieval ranking, duplicate handling, reindex/delete, source references, and workspace isolation; those tests are not model-inference evidence.

### Read-only Supabase schema comparison

Read-only inspection returned revision `0007_approval_snapshot`. `public.knowledge_documents` exists with its original ten columns (`id`, `workspace_id`, `owner_id`, `title`, `source_uri`, `content_text`, `content_hash`, `status`, `created_at`, `updated_at`); it has its existing workspace index and no unique constraints. `public.knowledge_chunks` is absent. The remote database was not changed.

### Migration 0008 review

- Revision `0008_knowledge_chunks` is 21 characters and descends from `0007_approval_snapshot`, matching the actual remote revision.
- The migration adds five nullable document metadata fields, a composite unique key on `(id, workspace_id)`, a workspace/status index, and a new chunk table. The parent composite key is compatible with the chunk table's composite foreign key. `ON DELETE CASCADE` removes a document's chunks; chunk index uniqueness is `(document_id, chunk_index)`. The workspace/document index supports scoped retrieval.
- The embedding column uses portable SQLAlchemy JSON rather than requiring pgvector. Its database check requires dimensions greater than zero; the application checks the configured model's 384-length finite output. The database itself does not enforce that exact 384 dimension, allowing model-version variation but relying on service validation and retrieval dimension checks.
- New document fields are nullable, so existing rows need no destructive rewrite. Existing document text is not backfilled into chunks; indexing/reindexing is required before it can appear in semantic results. New timestamp columns are non-null and have Python-side ORM defaults consistent with the shared `Timestamped` model; direct SQL inserts must supply timestamps.
- SQLite migration tests validate local migration behavior, but do not prove PostgreSQL execution. PostgreSQL DDL is standard `ALTER TABLE`, `CREATE INDEX`, JSON, constraints, and a composite foreign key; no PostgreSQL test database was configured. Treat this as reviewed, not PG-tested.
- Downgrade drops `knowledge_chunks` and the new metadata/index/constraint, permanently deleting chunk and metadata data written after upgrade. Do not downgrade after ingestion unless that loss is acceptable.
- `alembic/env.py` loads the project `.env` explicitly without overriding process variables. `migration_safety.py` permits remote PostgreSQL read-only `current`, `check`, and `show`; schema-changing commands stop before connecting unless the exact authorization is supplied through Alembic `-x` or a `Config` attribute. SQLite migration tests separately require a temporary database path.

**Review outcome:** No structural correction is required before a separate human review. Migration 0008 is additive and is ready to be considered for a separate explicit application approval, but it is not PostgreSQL-tested and must not be described as such. This task did not authorize or perform application.

### End-to-end readiness evidence

- Latest full automated suite: **115 passed, 3 skipped**. Skips are the opt-in billable Gemini Live call and two PostgreSQL integration tests requiring `GEVAX_TEST_POSTGRES_URL`.
- PS1 API tests use isolated SQLite and a deterministic test embedder; they cover TXT upload, semantic-rank behavior under the test vectors, references, duplicate detection, reindex, delete/cascade, and workspace isolation. DOCX parsing has an actual stdlib ZIP/XML test. PDF parser and FastEmbed model behavior remain unverified.
- PS1 + PS2 tests use mocked workflow generation and test embeddings. They verify passages are supplied as untrusted context, source references are returned, clarification/validation still gate persistence, and no execution is initiated.
- Gemini Live knowledge-tool tests use a fake Live gateway and isolated database. They verify workspace-scoped lookup, function response and source event shape, and short-lived database sessions. They do not verify a real provider or browser session. Raw audio remains unpersisted by this path.
- No workflow action was executed during this review; no billable Gemini request was made; no Supabase write or migration was run.
