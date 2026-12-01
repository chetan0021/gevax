# GEVAX Architecture and Data Flow

**Derived directly from inspected source code (`src/gevax/`) and database schema (Alembic revision `0009_secure_connections`).**

## 1. High-Level Architecture

```mermaid
flowchart LR
  User["Browser UI (index.html, app.js)"] -->|"16kHz PCM / JSON (WebSocket)"| VoiceAPI["voice_api.py (/v1/voice-sessions/{id}/live)"]
  User -->|"REST JSON / Binary Upload"| FastAPI["main.py (FastAPI)"]
  VoiceAPI -->|"v1beta Live Bidi"| Gemini["voice_engine.py (GeminiLiveGateway: gemini-3.8-live)"]
  VoiceAPI -->|"search_knowledge"| KB["knowledge_service.py + FastEmbedder"]
  FastAPI --> Services["services.py (Workflow & Approval Engine)"]
  FastAPI --> Planner["Workspace Planner (/v1/workspaces/plan)"]
  Services --> Integrations["integration_framework.py + integrations.py"]
  Services --> DB[("Supabase PostgreSQL (alembic 0009)")]
  KB --> DB
  Integrations -->|"Webhook / HTTPS"| External["Slack (verified), Discord, GitHub, Telegram, Notion, Sheets"]
```

## 2. Voice-to-Workflow & Approval Sequence

```mermaid
sequenceDiagram
  participant U as Operator (Browser)
  participant V as voice_api.py + voice_engine.py
  participant K as knowledge_service.py
  participant S as services.py
  participant DB as Supabase PostgreSQL

  U->>V: Audio PCM (pcm-capture.js) -> WebSocket
  V->>K: search_knowledge(query) [normalize_multilingual_query + FastEmbedder]
  K->>DB: SELECT knowledge_chunks (cosine >= 0.28)
  K-->>V: Grounded passages + references
  V-->>U: Spoken 24kHz PCM + transcript + knowledge_sources
  U->>S: POST /v1/workflows/generate -> POST /v1/workflows
  S->>DB: Persist Workflow + WorkflowVersion
  U->>S: POST /v1/workflows/{id}/approvals
  S->>DB: Persist ApprovalRequest (pending)
  U->>S: POST /v1/approvals/{id}/decision (separate approver)
  S->>DB: Enforce separation_of_duties -> approved
  U->>S: POST /v1/workflows/{id}/executions?approval_id=...
  S->>DB: Persist Execution, ExecutionStep, Task
```

## 3. Core Modules, Routes & Database Models
- **API & App Entry (`src/gevax/main.py`):** `/readyz`, `/healthz`, `/v1/workspaces*`, `/v1/voice-sessions*`, `/v1/knowledge/*`, `/v1/workflows*`, `/v1/approvals*`, `/v1/executions`, `/v1/integrations/*`, `/v1/tasks`, `/v1/monitoring/summary` (plus dev-only `/v1/evaluation/*` returning `404` in `production`).
- **Voice Pipeline (`src/gevax/voice_api.py`, `src/gevax/voice_engine.py`, `src/gevax/static/pcm-capture.js`, `src/gevax/static/voice-blob.js`):** 16 kHz PCM capture, 24 kHz playback + `AnalyserNode` 60fps Three.js blob visualizer, `search_knowledge` / `get_weather` / `web_search` non-blocking tools, `ConversationMessage` persistence.
- **Knowledge (`src/gevax/knowledge_service.py`, `src/gevax/embeddings.py`, `src/gevax/document_intelligence.py`):** `.pdf`/`.docx`/`.txt`/`.md` extraction, `FastEmbedder` (`paraphrase-multilingual-MiniLM-L12-v2`, 384-d), `normalize_multilingual_query`, `MIN_COSINE_SCORE = 0.28`.
- **Database Models (`src/gevax/models.py`):** `Workspace`, `User`, `Agent`, `VoiceSession`, `ConversationMessage`, `KnowledgeDocument`, `KnowledgeChunk`, `Workflow`, `WorkflowVersion`, `ApprovalRequest`, `Execution`, `ExecutionStep`, `Task`, `ToolIntegration`, `IntegrationCredential`, `OAuthTransaction`, `AuditEvent`.
