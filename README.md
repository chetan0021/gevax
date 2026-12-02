# GEVAX — From Conversation to Execution

**Track:** PS2 — Voice-Driven Agentic Workflow Automation (Primary) | PS1 — Enterprise Knowledge & Decision Agent | PS3 — Customer & Frontline Voice Agents

GEVAX is an enterprise voice-to-execution platform powered by **Gemini Live (`gemini-3.8-live`)**, **FastAPI**, **Supabase PostgreSQL + pgvector**, and a **Three.js WebGL voice interface**. A user speaks naturally in English, Hindi, or Hinglish; GEVAX retrieves grounded enterprise SOPs and past workspace incidents, plans a directed workflow DAG, enforces human approval with separation of duties, executes validated backend tools, and reports verified outcomes.

---

## Architecture

```mermaid
flowchart LR
    UI["Browser UI (Three.js 3D Blob, Noise-Gated PCM16 AudioWorklet, DAG Canvas)"]
    API["FastAPI Backend + WebSocket (/v1/voice-sessions/{id}/live)"]
    LIVE["Gemini Live (gemini-3.8-live)"]
    TOOLS["Validated Backend Tools (search_knowledge, search_workspace_history, get_weather, web_search)"]
    WF["Workflow DAG Engine (validate, approval gate, idempotent execution)"]
    DB["Supabase PostgreSQL + pgvector (0009_secure_connections)"]
    EXT["External Providers (Slack Webhook, Tavily, Open-Meteo, GitHub, Google Sheets)"]

    UI <-->|"PCM16 audio + JSON events"| API
    API <-->|"Bidi audio + tool calls"| LIVE
    API --> TOOLS
    TOOLS --> DB
    TOOLS --> EXT
    API --> WF
    WF --> DB
    WF --> EXT
```

---

## PS1 / PS2 / PS3 Capability Mapping

| Track | Implemented Capabilities | Verification |
|---|---|---|
| **PS1 — Enterprise Knowledge** | PDF/DOCX/TXT/MD upload & extraction, `paraphrase-multilingual-MiniLM-L12-v2` (384-dim pgvector), EN/HI/Hinglish normalization, `0.28` cosine abstention threshold, document/section citations, separate attribution for Internal Knowledge vs Tavily Web vs Connected Systems | Automated `tests/test_knowledge_api.py`, `tests/test_flagship_journey.py`, `evaluation_lab` |
| **PS2 — Workflow Automation (Primary)** | Natural-language to DAG generation (`POST /v1/workflows/generate`), visual DAG canvas & node inspector, immutable versioning, separation-of-duties approval gate, idempotent execution (`POST /v1/workflows/{id}/executions`), credential redaction & audit trail | Automated `tests/test_workflow_generation.py`, `tests/test_api.py`, `tests/test_flagship_journey.py` |
| **PS3 — Frontline & Customer Agent** | Workspace-isolated frontline cases (`GET/POST /v1/cases`), separate case memory via `WorkspaceTask` + `AuditEvent`, supervisor escalation (`POST /v1/cases/{id}/escalate`) with optional Slack delivery | Automated `tests/test_flagship_journey.py`, UI in **Workspace Tasks** |

---

## Integration Status Matrix

| Integration | Status | Notes |
|---|---|---|
| **Workspace Tasks (`workspace.task.create`)** | **Verified** | First-party PostgreSQL task persistence |
| **Slack Incoming Webhook (`slack.webhook`)** | **Connected** | Configured via `GEVAX_SLACK_WEBHOOK_URL` |
| **Tavily Web Search (`web_search`)** | **Connected** | Configured via `GEVAX_TAVILY_API_KEY` + `GEVAX_SEARCH_ENABLED=true` |
| **Open-Meteo Weather (`get_weather`)** | **Verified** | Free live weather & forecast lookup (no key required) |
| **GitHub Issues (`github.issues`)** | **Configurable** | Real adapter implemented; requires `GEVAX_GITHUB_TOKEN` + repo |
| **Google Sheets (`google.sheets`)** | **Configurable** | Real adapter implemented; requires service account JSON + spreadsheet ID |
| **Other Marketplace Entries** | **Catalogue-only** | Clearly labeled in Integration Marketplace |

---

## Flagship Demonstration Script (PS1 + PS2 + PS3)

1. Open `http://127.0.0.1:8000/`, go to **Voice Assistant**, and click **Start Voice**.
2. Speak naturally:
   > *"Machine three is overheating again. Check the maintenance procedure, tell me what I should do, create a maintenance task, and inform the supervisor. This happened last week too."*
3. Observe:
   - Gemini Live calls `search_knowledge` (cites **SOP-MNT-305**) and `search_workspace_history` (checks prior workspace tasks/executions).
   - Explain the procedure in English, Hindi, or Hinglish; interrupt mid-speech to verify barge-in.
4. Go to **Workflow Studio** → click **Use latest voice conversation** → **Validate** → **Request Approval** → approve in **Approval Centre** → **Run Approved Version** and inspect step execution & Slack delivery.
5. Go to **Workspace Tasks** → log/escalate a **Frontline Case (PS3)** if needed.

---

## Deployment Notes (Vercel vs WebSocket Backend)

- **Why the full backend cannot run on Vercel Serverless:** Vercel Python serverless functions are short-lived and do not support persistent stateful WebSocket connections required by `/v1/voice-sessions/{id}/live` (continuous bidirectional PCM16 streaming to Gemini Live).
- **Recommended Production Split:**
  - **Frontend:** Static assets (`src/gevax/static/`) can be hosted on Vercel or served directly by FastAPI.
  - **Backend:** Deploy FastAPI + Uvicorn (`gevax.main:app`) on a WebSocket-capable container host (**Cloud Run**, **Railway**, **Render**, or **Fly.io**).
  - **Database:** Keep **Supabase PostgreSQL + pgvector** (`alembic` revision `0009_secure_connections`).

### Environment Variable Inventory (Names Only)

- `GEVAX_ENV`, `GEVAX_DATABASE_URL`, `GEVAX_AUTH_SECRET`, `GEVAX_SINGLE_USER_MODE`, `GEVAX_ALLOWED_ORIGINS`
- `GEVAX_GEMINI_API_KEY`, `GEVAX_GEMINI_LIVE_MODEL`, `GEVAX_GEMINI_WORKFLOW_MODEL`, `GEVAX_GEMINI_WORKFLOW_FALLBACK_MODEL`
- `GEVAX_SEARCH_ENABLED`, `GEVAX_TAVILY_API_KEY`, `GEVAX_SLACK_WEBHOOK_URL`
- Optional: `GEVAX_GITHUB_TOKEN`, `GEVAX_GITHUB_REPOSITORY`, `GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON`, `GEVAX_GOOGLE_SHEETS_SPREADSHEET_ID`

---

## Local Commands

```powershell
# 1. Start the GEVAX server
.\.venv\Scripts\python.exe -m uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000

# 2. Run the full automated test suite (no paid Gemini calls)
.\.venv\Scripts\pytest.exe -q --tb=short

# 3. Run the standalone local evaluation engine (PS1-PS3 scorecard)
.\.venv\Scripts\python.exe -c "from gevax.config import Settings; from gevax.evaluation_lab import run_evaluation_milestone; r = run_evaluation_milestone(Settings.from_env()); print(r['run_id'], r['readiness'])"
```
