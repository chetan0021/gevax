# GEVAX Full Product Audit & Capability Matrix (Baseline)

**Audit Date:** 2026-12-01  
**Baseline Test Suite:** `pytest -q` → **142 passed, 3 skipped** (in 18.81s)  
**Database Head:** Supabase PostgreSQL at Alembic revision `0009_secure_integration_connections`  
**Primary Submission:** PS2 (Voice-Driven Agentic Workflow Automation), incorporating PS1 and PS3.

---

## 1. Protected Voice Assistant Architecture (Do Not Regress)

| Component | File | Responsibilities & Events |
|---|---|---|
| AudioWorklet Capture | `src/gevax/static/pcm-capture.js` | `pcm16-capture` processor, 16 kHz mono 20ms Int16 chunks, `speech_start` (RMS > 0.007) & `speech_end` (RMS < 0.004 for 1.4s). |
| Browser Voice Client | `src/gevax/static/app.js` | `startMicrophone()` (`sourceNode -> workletNode -> mutedOutput -> destination`), `openSocket()` (`/v1/voice-sessions/{id}/live`), `playPCM()` (24 kHz + `AnalyserNode`), `shouldReconnect` exponential backoff, `speech_start` / `audio_stream_end` / `stop` control messages. |
| 3D Fluid Blob | `src/gevax/static/voice-blob.js` | Three.js `SphereGeometry(1.22, 128, 128)` + custom GLSL domain-warped jelly shader + 60fps `AnalyserNode` Bass/Mid/Treble music-visualizer sampling + `disconnected`/`idle`/`listening`/`processing`/`speaking`/`interrupted` states. |
| Voice WebSocket Route | `src/gevax/voice_api.py` | Bidirectional relay between browser WebSocket and Gemini Live, `web_search` / `get_weather` / `search_knowledge` non-blocking tool calls, `ConversationMessage` transcript persistence, session resumption. |
| Gemini Live Adapter | `src/gevax/voice_engine.py` | `GeminiLiveGateway` (`gemini-3.8-live`, `v1beta`), `AUDIO` modality, input/output transcription, sliding window compression, multilingual system instruction. |
| Automated Tests | `tests/test_voice_engine.py`, `tests/test_knowledge_voice.py` | Unit & WebSocket integration tests for Gemini Live events, interruption, resumption, and knowledge tool dispatch. |

---

## 2. PS1: Voice-Powered Enterprise Knowledge and Decision Agent

| Capability | Problem statement | Actual implementation | Verification evidence | Status | Required action |
|---|---|---|---|---|---|
| Natural voice & text Q&A | PS1 | `voice_api.py` + `GET /v1/knowledge/search` | `test_voice_engine.py`, `test_knowledge_api.py` pass | **Verified** | Preserve voice flow; keep KB search UI clean. |
| Determine when knowledge is needed | PS1 | `search_knowledge` tool declaration in `voice_engine.py` | `test_knowledge_voice.py` passes | **Verified** | Verify live voice Q&A with uploaded doc in Scenario A. |
| Document ingestion & chunking | PS1 | `document_intelligence.py` + `POST /v1/knowledge/documents/upload` (`.pdf`, `.docx`, `.txt`, `.md`) + `knowledge_chunks` | `test_document_intelligence.py`, `test_knowledge_api.py` pass | **Verified** | Expose supported formats & clear failed-ingestion errors in UI. |
| Vector / hybrid retrieval & citations | PS1 | `knowledge_service.py` + `embeddings.py` + `voice_knowledge_sources` UI list | `test_knowledge_api.py` passes; `GET /v1/knowledge/documents` returns `[]` currently | **Implemented, unverified** | Upload real test document and verify live retrieval + voice citation. |
| Honest handling of missing/unsupported info | PS1 | `system_instruction` + empty-result handling in `voice_api.py` | `test_knowledge_voice.py` | **Verified** | Verify in Scenario A with unsupported question. |
| Multilingual & mixed-language voice | PS1 | `voice_engine.py` multilingual `system_instruction` | Code updated (`1f206e5`); requires live mic test | **Implemented, unverified** | Test mixed-language voice turn manually. |
| Session transcript & context retention | PS1 | `ConversationMessage` DB persistence + `history` replay on reconnect | `test_api.py`, `test_voice_engine.py` | **Verified** | Ensure transcript UI shows clean history. |

---

## 3. PS2: Voice-Driven Agentic Workflow Automation (Primary)

| Capability | Problem statement | Actual implementation | Verification evidence | Status | Required action |
|---|---|---|---|---|---|
| Natural-language / voice-to-workflow draft | PS2 | `POST /v1/workflows/generate` + `workflow_generation.py` | `test_workflow_generation.py` passes; UI `#workflow-from-voice` currently disabled/unwired in `app.js` | **Partial** | Wire `#workflow-from-voice` and voice-to-workflow flow cleanly in `app.js` / `workflow-editor.js`. |
| Clarification when info is missing | PS2 | `clarifying_question` in `WorkflowGenerateResponse` + `#workflow-question` | `test_workflow_generation.py` | **Verified** | Surface clarification clearly in Workflow Studio UI. |
| Knowledge-grounded workflow planning | PS2 | `workflow_generation.py` retrieves workspace knowledge & cites sources | `test_workflow_generation.py`; `#workflow-knowledge-sources` currently hidden in `<div hidden>` | **Partial** | Move `#workflow-knowledge-sources` into visible Workflow Studio panel. |
| DAG validation & parameter checking | PS2 | `POST /v1/workflows/validate` + `services.validate_workflow_definition` | `test_api.py` | **Verified** | Wire visible Validate button and display validation errors clearly. |
| Visual DAG rendering & node inspection | PS2 | `workflow-canvas.js` exists, **CSS classes missing**, `workflow-editor.js` bound to hidden `#workflow-map` | Inspected `styles.css` (0 `.dag-` rules) & `index.html` (duplicate IDs + hidden elements) | **Partial** | Add full DAG CSS, connect `workflow-editor.js` to `WorkflowCanvas`, add Node Inspector panel, never fabricate nodes. |
| Approval checkpoint & separation of duties | PS2 | `POST /v1/workflows/{id}/approvals`, `POST /v1/approvals/{id}/decision` | `test_api.py` passes; `#workflow-deny` hidden in `<div hidden>` | **Verified** | Expose Approve & Reject/Deny controls visibly in Approval Centre & Workflow Studio. |
| Real provider execution & timestamps | PS2 | `POST /v1/workflows/{id}/executions` + `Execution` / `ExecutionStep` models | `test_api.py` | **Verified** | Map real `ExecutionStep` outcomes onto DAG nodes; add `GET /v1/executions` for workspace history. |
| Workspace creation & planning | PS2 | `POST /v1/workspaces/plan` (hardcodes capabilities!), `POST /v1/workspaces`, `workspace-planner.js` (uses 450ms `setTimeout` fake progress & missing CSS) | Inspected `main.py:289-327` & `workspace-planner.js:209` | **Partial** | Make `/v1/workspaces/plan` query real connected integrations; remove fake 450ms timer; add Workspace Overview + CSS. |
| Voice tool-call to workspace creation | PS2 | `voice_api.py` only has `web_search`, `get_weather`, `search_knowledge` — no `create_workspace` tool | Inspected `voice_api.py:217` & `voice_engine.py:224-266` | **Not implemented** | Add safe, idempotent `create_workspace` (or workspace creation) voice tool dispatch if needed for Scenario B, OR document exact scope. |

---

## 4. PS3: Customer and Frontline Voice Agents

| Capability | Problem statement | Actual implementation | Verification evidence | Status | Required action |
|---|---|---|---|---|---|
| Unified multilingual frontline voice | PS3 | Single `VoiceSession` + `gemini-3.8-live` | `voice_engine.py` | **Verified** | Keep unified single voice experience. |
| Knowledge-grounded customer answers | PS3 | `search_knowledge` tool in `voice_api.py` | `test_knowledge_voice.py` | **Verified** | Test end-to-end with real frontline doc (Scenario C). |
| Clarification & escalation | PS3 | `system_instruction` clarification; no fake telephony/CRM/ticketing | `voice_engine.py` | **Partial** | Distinguish proposed vs executed actions in UI & voice; escalate via supported tools (Slack/Workspace Task). |
| Action execution & transcript trace | PS3 | `ConversationMessage`, `Task`, `Execution` records | `test_api.py` | **Verified** | Link execution references clearly in Execution History. |

---

## 5. Integration Status Matrix (Live Backend + `src/gevax/integrations.py`)

| Integration | In catalogue | Credentials configured | Backend adapter implemented | Real connection tested | Real action tested | Status |
|---|---|---|---|---|---|---|
| **GEVAX Workspace** (`gevax.workspace`) | Yes | N/A (internal) | Yes (`workspace.task.create`) | N/A (DB native) | Yes (via tests) | **Verified** |
| **Slack** (`slack`) | Yes | Yes (local env) | Yes (`slack.message.send`) | Yes (`2026-11-30T19:43:44Z`) | Yes (live test) | **Verified** |
| **Discord** (`discord`) | Yes | No | Yes (`discord.message.send`) | No | No | **Implemented, unverified** (`not_configured`) |
| **Telegram** (`telegram`) | Yes | No | Yes (`telegram.message.send`) | No | No | **Implemented, unverified** (`not_configured`) |
| **GitHub Issues** (`github`) | Yes | No | Yes (`github.issue.create`) | No | No | **Implemented, unverified** (`not_configured`) |
| **Google Sheets** (`google.sheets`) | Yes | No | Yes (`google.sheets.rows.append`) | No | No | **Implemented, unverified** (`not_configured`) |
| **Notion** (`notion`) | Yes | No | Yes (`notion.page.create`) | No | No | **Implemented, unverified** (`not_configured`) |
| **Google Calendar** (`google.calendar`) | Yes | No | No | No | No | **Catalogue only** |
| **Gmail** (`google.gmail`) | Yes | No | No | No | No | **Catalogue only** |
| **Google Drive** (`google.drive`) | Yes | No | No | No | No | **Catalogue only** |
| **Jira** (`jira`) | Yes | No | No | No | No | **Catalogue only** |
| **Microsoft 365** (`microsoft.graph`) | Yes | No | No | No | No | **Catalogue only** |

---

## 6. Frontend Pages Audit Matrix

| Page | Existing functionality | Current defects | Backend data available | Required improvements |
|---|---|---|---|---|
| **Voice Assistant** | 3D blob, Start/Stop, live transcript, web/KB sources | `#error` element is inside `<div hidden>`; raw latency shown in topbar | `/v1/voice-sessions`, WebSocket `/live` | Preserve blob & voice logic; make `#error` visible when errors occur; move raw latency out of main topbar. |
| **Dashboard** | 3 static cards | Exposes `Migration 0009`, `Loopback single-user`, `gemini-3.8-live`, `owner@localhost`; zero live counts | `/v1/workspaces`, `/v1/integrations/connections`, `/v1/workflows`, `/v1/approvals`, `/v1/executions`, `/v1/knowledge/documents`, `/readyz` | Rebuild around real operational metrics (availability, workspaces, verified integrations, pending approvals, executions, KB status) with restrained layout. |
| **Workspaces** | `WorkspacePlanner` form & stages | Missing `.ws-planner*` CSS; fake 450ms timers; `/v1/workspaces/plan` hardcodes Slack even when unconfigured; no workspace overview | `/v1/workspaces`, `/v1/workspaces/plan`, `/v1/workspaces/{id}/switch`, `/v1/integrations/connections` | Add Workspace Overview, real capability check in backend `/plan`, remove fake timers, add complete CSS. |
| **Workflow Graph** | Prompt box + `WorkflowCanvas` | Missing `.dag-*` CSS; duplicate IDs (`#workflow-save`, `#workflow-editor-open`); `#workflow-from-voice`, `#workflow-result`, `#workflow-knowledge-sources` broken/hidden; no Node Inspector | `/v1/workflows*`, `/v1/workflows/{id}/executions` | Fix duplicate IDs, wire `workflow-editor.js` <-> `WorkflowCanvas`, add Node Inspector, expose real lifecycle & empty state. |
| **Marketplace** | Grid with authentic SVG logos, Connect/Test/Disconnect | Needs clearer distinction between `Catalogue only`, `Not configured`, `Configured`, and `Connection verified` | `/v1/integrations/catalog`, `/v1/integrations/connections` | Refine badges & details (last tested, auth method, capabilities) without exposing secrets. |
| **Knowledge Base** | Upload, document list, search | Uses inline raw styles on inputs; no reindex/delete controls despite backend support | `/v1/knowledge/documents*`, `/v1/knowledge/search` | Style inputs consistently; wire delete/reindex; show supported formats & real status. |
| **Approval Centre** | Renders `#workflow-approvals` via `workflow-editor.js` | `#workflow-deny` hidden; relies on hidden `#workflow-approval-picker`; empty state minimal | `/v1/approvals`, `/v1/approvals/{id}/decision` | Clean dedicated approval cards with sanitized input, reason, Approve & Reject buttons, and timestamps. |
| **Workspace Tasks** | Lists tasks from `/v1/tasks` | Minimal styling, no status/timestamps or empty-state guidance | `/v1/tasks` | Structured task list with status, timestamps, and empty state. |
| **Execution History** | Relies on `#workflow-executions` in `workflow-editor.js` | No workspace-wide `GET /v1/executions` endpoint; requires picking a workflow first; cannot click execution to inspect DAG | `/v1/workflows/{id}/executions`, `/v1/executions/{id}` | Add `GET /v1/executions` backend route; show workspace execution timeline; allow opening execution in DAG view. |
| **Settings & Diagnostics** | **Does not exist** | Internal details leaked onto Dashboard & Sidebar instead | `/readyz`, `/v1/monitoring/summary`, `/v1/workspaces` | Add dedicated quiet Settings & Diagnostics view (sanitized health, workspace info, voice/integration summary, no secrets). |
