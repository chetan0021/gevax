# GEVAX Live Voice-to-Action Verification Report

**Date:** 2026-12-01  
**Commit:** `26a07ea`  
**Database Revision (Read-Only):** `0009_secure_connections` (Supabase PostgreSQL)  
**Server Readiness:** `GET /readyz -> 200 {"status": "ready", "database": "ok"}` on `http://127.0.0.1:8000`

---

## 1. Test Environment
- **OS / Runtime:** Windows, Python 3.11.9 (`.venv`)
- **Voice Model:** `gemini-3.8-live` (`GEVAX_GEMINI_API_KEY` configured locally; `single_user_mode=True`, `environment=development`)
- **Embedding Model:** `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384-d local ONNX via `fastembed 0.9.1`, `MIN_COSINE_SCORE = 0.28`)

## 2. Live Provider & Database Verification Results

### A. Gemini Live WebSocket Handshake (Measured)
- **Session:** `POST /v1/voice-sessions` + `ws://127.0.0.1:8000/v1/voice-sessions/{id}/live`
- **Result:** `PASS` — received `{"type": "session", "status": "active", "model": "gemini-3.8-live", "search_enabled": false, "weather_enabled": true}`
- **Measured Connection Latency:** `2055.4 ms` (1 live handshake session; closed cleanly with `{"type": "stop"}`).

### B. Live Microphone Voice Test Cases (Tests A–I)
Physical microphone audio cannot be spoken by an automated agent; these require user participation in Chrome/Edge at `http://127.0.0.1:8000/`:

| Test | Scenario | Status | Notes / Exact Gap |
|---|---|---|---|
| **Test A** | Basic English conversation | `MANUAL VERIFICATION REQUIRED` | Handshake verified (`2055.4 ms`); live mic audio + playback requires human speech. |
| **Test B** | Natural turn-taking | `MANUAL VERIFICATION REQUIRED` | Requires live mic conversation. |
| **Test C** | Mid-speech interruption | `MANUAL VERIFICATION REQUIRED` | `pcm-capture.js` `speech_start` + `clearPlayback()` verified in code/mock tests; live mic required. |
| **Test D** | Spoken correction | `MANUAL VERIFICATION REQUIRED` | Requires live mic conversation. |
| **Test E** | Hinglish understanding | `MANUAL VERIFICATION REQUIRED` | Multilingual system instruction + `search_knowledge` ready; live mic required. |
| **Test F** | English SOP, Hinglish question | `PASS` (retrieval) / `MANUAL VERIFICATION REQUIRED` (mic) | 7-case retrieval regression passed (`0.6728` & `0.7141` Hinglish vs `0.28` threshold). |
| **Test G** | Workspace creation via voice | `NOT IMPLEMENTED` (voice tool) / `PASS` (REST/UI) | `GeminiLiveGateway` declares `search_knowledge`, `get_weather`, `web_search` only; workspace creation runs via `POST /v1/workspaces` + `WorkspacePlanner`. |
| **Test H** | Task creation & DB persistence | `PASS` (backend/UI) / `MANUAL VERIFICATION REQUIRED` (voice-to-workflow) | Persisted task verified in PostgreSQL (`Execution: succeeded`, `1` task matched). |
| **Test I** | Restricted action & approval | `PASS` | Separation of duties (`403` on self-approval), unapproved block, rejected block, and replay block verified. |

## 3. Knowledge Retrieval Regression (Section 5 — Measured)
Tested against English Equipment Inspection SOP (`MIN_COSINE_SCORE = 0.28`, `FastEmbedder`):
1. English SOP query: `score=0.6497 -> RETRIEVED`
2. Hindi Devanagari query: `score=0.3654 -> RETRIEVED`
3. Romanized Hinglish query: `score=0.7141 -> RETRIEVED`
4. Differently phrased Hinglish paraphrase: `score=0.6728 -> RETRIEVED`
5. Different operational vocabulary: `score=0.5946 -> RETRIEVED`
6. Unrelated adversarial query (Mars rover): `score=0.0356 -> ABSTAIN`
7. Unsupported query (cafeteria Wi-Fi): `score=0.1587 -> ABSTAIN`

## 4. PostgreSQL Persistence & Latency Measurements
- **Workflow Create (`POST /v1/workflows`):** `201` (`199.5 ms`, measured)
- **Approval Request + Approve (`POST /approvals` + `/decision`):** `approved` (`386.7 ms`, measured)
- **Workflow Execution (`POST /v1/workflows/{id}/executions`):** `succeeded` (`508.7 ms`, measured)
- **Persisted Tasks (`GET /v1/tasks`):** `1` matching task verified in PostgreSQL
- **Workspace Executions (`GET /v1/executions`):** `2` persisted executions verified in PostgreSQL
- **Voice Session Connect (`POST` + WS `session`):** `2055.4 ms` (measured)
- **Voice End-of-Speech -> First Audio / Barge-in / Acoustic Resilience:** `Not available` (requires live microphone run)

## 5. Integration Registry Status
- **Slack (`slack`):** `connected` (verified `2026-11-30T19:43:44.472666Z`; no extra external message sent in this pass)
- **GEVAX Workspace (`gevax.workspace`):** internal DB adapter (`PASS`)
- **Discord, GitHub, Google Sheets, Notion, Telegram:** implemented adapters, `not_configured`
- **Google Calendar, Drive, Gmail, Jira, Microsoft 365:** `catalogue_only`
