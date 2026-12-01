# GEVAX PS1, PS2 & PS3 Judging Scorecard (Evidence-Based)

**Audit Date:** 2026-12-01 | **Commit:** `26a07ea` | **Offline Eval Run:** `eval_20261201T182308Z_61ed48c2` (exit `0`)  
> Note: All evaluations are internal evidence assessments. Mocked or offline checks never count as live `PASS`.

---

## PS1: Voice-Powered Enterprise Knowledge & Decision Agent

| Criterion | Status | Evidence |
|---|---|---|
| Real voice conversation | `MANUAL VERIFICATION REQUIRED` | Live WebSocket handshake succeeded (`2055.4 ms`); physical mic conversation requires manual browser run. |
| English & Indic/code-switched queries | `PASS` (retrieval) / `MANUAL VERIFICATION REQUIRED` (mic) | 7-case retrieval suite passed (`0.3654` Hindi, `0.6728`–`0.7141` Hinglish). |
| Cross-language document retrieval | `PASS` | `KB-002` (Hindi->English) and `KB-004` (Hinglish->English) passed in `eval_20261201T182308Z_61ed48c2`. |
| Grounded answer & citations | `PASS` | `retrieve_knowledge` returns `KnowledgeHit.reference` (`filename, section N`). |
| Safe abstention | `PASS` | `KB-005` (`0.189 < 0.28`), Mars rover (`0.0356`), Wi-Fi (`0.1587`) all abstained safely. |
| Visible response latency | `MANUAL VERIFICATION REQUIRED` | Live mic turn latency not yet recorded. |
| Real downstream action | `PASS` | Flagship PS1→PS2→PS3 test (`test_ps1_ps2_ps3_flagship_hinglish_equipment_scenario`) persisted task in DB. |

## PS2: Voice-Driven Agentic Workflow Automation (Primary)

| Criterion | Status | Evidence |
|---|---|---|
| Voice-driven multi-step workflow | `PASS` (backend/UI) / `MANUAL VERIFICATION REQUIRED` (mic) | `WF-002` 2-step DAG passed; `Use latest voice conversation` wired in UI. |
| Spoken correction & interruption | `MOCKED` / `MANUAL VERIFICATION REQUIRED` | Verified in `tests/test_voice_engine.py`; live mic barge-in requires manual test. |
| Tool/API invocation | `PASS` | `search_knowledge`, `get_weather` wired in `voice_api.py`; `workspace.task.create` + `slack.message.send` wired in `services.py`. |
| Intelligent next-step selection | `PASS` | `POST /v1/workflows/generate` + `POST /v1/workspaces/plan` (truthful capability check). |
| Exception detection | `PASS` | `WF-004` (cycle rejected) and `WF-007` (unconfigured Slack blocked with `422`). |
| Human approval & separation of duties | `PASS` | `WF-003` (unapproved blocked), `WF-006` (denied blocked), `403 separation_of_duties` verified. |
| Duplicate prevention | `PASS` | `WF-005` blocked replay of already-executed `approval_id`. |
| Actual completed & verified action | `PASS` | Live PostgreSQL run (`Execution: succeeded` in `508.7 ms`, task persisted in `/v1/tasks`). |
| Workflow execution visibility | `PASS` | `WorkflowCanvas` renders DAG nodes/edges + `ExecutionStep` statuses + `Node Inspector`. |

## PS3: Customer & Frontline Voice Agents

| Criterion | Status | Evidence |
|---|---|---|
| Natural frontline interaction | `MANUAL VERIFICATION REQUIRED` | Requires live browser mic conversation. |
| Operational/customer intent understanding | `PASS` (text/KB) / `MANUAL VERIFICATION REQUIRED` (mic) | `FL-001`, `FL-002` passed; `FL-003` ambiguous clarification pending manual run. |
| Grounded knowledge & language adaptation | `PASS` | English SOP retrieved from Hinglish query (`score=0.6728`–`0.7141`). |
| Real task/ticket escalation | `PASS` | `FL-002` escalated P1 fault to persisted workspace task. |
| Human handoff / approval | `PASS` | Enforced via `ApprovalRequest` + `decide_approval`. |
| Verified action outcome | `PASS` | Confirmed via `GET /v1/tasks` and `GET /v1/executions`. |

## Top 5 Priorities for Shortlisting Readiness
1. Execute the 9-step manual microphone verification in Chrome/Edge (`docs/GEVAX_LIVE_VOICE_VERIFICATION_GUIDE.md`) and record real `speech_end -> first_audio` latency.
2. Upload 1–2 real domain SOPs in the active workspace and record a short end-to-end demo video (Hinglish voice -> SOP citation -> workflow -> approval -> task/Slack execution).
3. Test live voice barge-in and spoken correction (Tests C & D) with real audio.
4. Keep `Slack` test destination strictly pointed at `#gevax-test` during demo.
5. Keep `GEVAX_ENV=development` locally (or configure proper auth before any public deployment).
