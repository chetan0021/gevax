# GEVAX Phase 4 — Gemini Live Real-Time Voice

**Status:** Backend Live connection and generated speech verified against Google; browser microphone permission and end-to-end microphone conversation still need a manual check in the user's browser.  
**Date:** 2026-11-29  
**Model:** `gemini-3.8-live`  
**API version:** `v1beta`  
**Authentication:** Development single-user context; no login screen.

## 1. Beginner overview

- **An API key** is a private credential that tells Google which project is making a request and lets Google apply that project's access and quota. GEVAX reads it on the backend. It is not placed in the page or browser JavaScript.
- **Speech recognition** turns what you say into text. GEVAX asks Live for input transcription and saves only finalized text.
- **Speech generation** turns the assistant response into sound. Gemini Live returns audio chunks that the page plays as they arrive.
- A normal **request and response** waits for the whole request and then returns one answer. Voice needs a continuous **stream** so short pieces of audio can go up and short pieces of the answer can come back before the conversation ends.
- A **WebSocket** is a two-way connection kept open between the browser and server. It carries small audio chunks in both directions, as well as session and transcript events. GEVAX opens one browser-to-backend WebSocket; the backend SDK opens a separate secure WebSocket to Gemini.
- **Latency** is the delay between speaking and hearing the first answer. Smaller audio chunks and a persistent connection help reduce it. The server proxy adds one extra network hop compared with connecting from a browser, while keeping the long-lived API key off the browser.

## 2. What is implemented

The reusable voice demo and backend adapter were built in Phase 3. Phase 4 installed and verified the Google SDK, configured the local key, validated the provider against the current Live model, and added an opt-in real-provider test.

```mermaid
sequenceDiagram
  participant U as User
  participant B as Browser audio demo
  participant F as GEVAX FastAPI
  participant DB as SQLite or PostgreSQL
  participant G as Gemini Live API
  U->>B: Speak into microphone
  B->>B: Capture and encode mono PCM16 at 16 kHz
  B->>F: Binary audio chunks over same-origin WebSocket
  F->>G: Forward audio through Google GenAI Live SDK
  G-->>F: Output audio, transcripts, turn and interruption events
  F-->>B: PCM16 24 kHz chunks and transcript/status messages
  B-->>U: Play speech and show transcript
  F->>DB: Persist final transcript text and session state
```

The browser asks for microphone access and captures 16 kHz signed 16-bit little-endian mono PCM. Audio is transient: GEVAX does not write raw microphone or response audio to the database. Gemini returns 24 kHz PCM audio plus transcription events. Final user and assistant text is stored in the existing conversation-message table, and the voice session keeps its provider resumption handle. The UI has stop controls, interruption playback clearing, reconnect attempts, and visible connection states.

This uses Google's currently documented `gemini-3.8-live` model and `google-genai` asynchronous Live SDK. Google describes Live as a stateful WebSocket API, accepts raw PCM16 little-endian audio at 16 kHz, and returns PCM16 little-endian audio at 24 kHz. It supports barge-in and transcripts. See Google's [Live API overview and technical specifications](https://ai.google.dev/gemini-api/docs/live), [Python SDK getting started guide](https://ai.google.dev/gemini-api/docs/live-api/get-started-sdk), and [Gemini 3.8 Live model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live).

## 3. Key and environment setup

The project uses its existing `python-dotenv` configuration. The local `.env` has `GEVAX_GEMINI_API_KEY` set and the backend reports it as configured; the value is deliberately not included in this report. `.env.example` stays blank. `.env` is listed in `.gitignore`. The current folder does not contain Git metadata, so there is no local Git status to verify whether files are tracked.

To create or replace a key yourself, use Google's [AI Studio API keys page](https://aistudio.google.com/apikey). Sign into the Google account, choose the intended project, and create a Gemini API key. Google's [API key guide](https://ai.google.dev/gemini-api/docs/api-key) explains project access and restrictions. Do not send a key through chat or put it into the frontend, a screenshot, `.env.example`, or source control.

From PowerShell in the repository folder, make a local configuration file if needed:

```powershell
Copy-Item .env.example .env
notepad .env
```

In Notepad, set `GEVAX_GEMINI_API_KEY` to the key and save. Check only whether it loaded (this does not print it or call Google):

```powershell
.\.venv\Scripts\python.exe -c "from gevax.config import Settings; print('Gemini key configured:', bool(Settings.from_env().gemini_api_key))"
```

Expected: `Gemini key configured: True`. Restart the backend after changing `.env`.

## 4. Run the local voice demo

Open PowerShell in `C:\Users\Chetan\Documents\GEVAX`:

```powershell
.\.venv\Scripts\Activate.ps1
python -m alembic upgrade head
python -m gevax.seed
python -m uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000
```

Expected server message: `Uvicorn running on http://127.0.0.1:8000`.

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in Chrome or another supported browser. Click **Start speaking** and allow microphone access for this local page. Speak a short sentence, then pause so the silence detector can finish the turn. The transcript should appear and the browser should play Gemini's spoken response. Speak again to test a second turn. Talk over a response to test interruption, then click **Stop session** to close it. Browser mic APIs work on `localhost`/loopback or HTTPS.

If the page says **Requesting microphone permission…** for more than a few seconds, check the browser's site-permission control for `127.0.0.1` and reload the page. The in-app test browser in this run stayed on that permission-pending state, so use the regular browser for this manual check. No password or login is required in development mode.

Check service health from another PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/healthz
Invoke-RestMethod http://127.0.0.1:8000/readyz
```

Stop the server with `Ctrl+C` in its PowerShell window.

## 5. Automated and real-service tests

The normal automated suite uses fake Gemini connections for deterministic tests. A separately gated integration test makes a real request to Google only when explicitly enabled:

```powershell
$env:GEVAX_RUN_GEMINI_LIVE_TEST = "1"
python -m pytest -q tests/test_gemini_live_integration.py
Remove-Item Env:GEVAX_RUN_GEMINI_LIVE_TEST
```

The integration test sends short text to the Live session and asserts that Gemini returns spoken audio. It deliberately does not require microphone hardware and is skipped by default to avoid surprise network calls or usage. Full browser microphone, denied-permission, interruption, long-session, and reconnect behavior still needs hands-on browser testing.

### Evidence collected for this phase

| Check | Result |
|---|---|
| Local configuration load | Passed; key present, value not printed |
| Real Live connection using GEVAX gateway and its full session configuration | Passed; handshake 1.69 s, first audio 2.19 s from test start (about 0.50 s after sending the test text), 136,320 audio bytes and output transcript received |
| Real Live request using official SDK with basic audio output configuration | Passed; audio and transcript received |
| Normal test suite before adding gated test | 32 passed, 2 skipped |
| Opt-in real-provider integration test: `GEVAX_RUN_GEMINI_LIVE_TEST=1 python -m pytest -q tests/test_gemini_live_integration.py` | **1 passed**; real Live response audio received |
| Normal suite after adding gated test: `python -m pytest -q` | **32 passed, 3 skipped**; live test is skipped unless explicitly enabled |
| Ruff | Passed |
| `node --check` for browser JavaScript | Passed |
| SDK | `google-genai` 1.75.0 installed in the existing `.venv` |
| Dependency lock | `requirements.lock` refreshed to include the installed Google GenAI SDK and compatible WebSocket dependency |
| Local browser microphone attempt | Inconclusive: the page displayed “Requesting microphone permission…”; local voice-session rows were created and ended with zero saved messages. No spoken user turn or microphone-to-response exchange was confirmed |

The latency figure is from one short **text-to-spoken-audio** Live test, not a measured microphone-to-response round trip. It depends on connection, network, provider load, and the prompt. It is not a quality or reliability benchmark.

## 6. Limitations and safety

- This verifies real Gemini Live connection and generated audio, but this run did not verify microphone capture through the browser or test audio interruptions on actual hardware. Complete the manual steps above to validate those paths.
- The front end uses a simple energy-based silence threshold, not a dedicated browser speech recognizer. Background noise and quiet speech can affect when a turn ends.
- The provider session is preview technology and Google may change API behavior. Review the linked docs before changing SDK or model versions.
- The server-to-server proxy keeps the API key in the backend but adds a network hop. Do not deploy this development key or single-user mode as a production credential arrangement. Production browser access should use a backend-approved ephemeral-token design and real authentication/authorization.
- Only finalized transcripts and session metadata are persisted; raw audio is not stored.
- This phase provides voice conversation only. Workflow tools are not invoked from speech here.

### Follow-up: transcript-to-workflow handoff (2026-11-29)

The user confirmed hearing a spoken Gemini response, but the associated recent voice sessions had no persisted messages. The app therefore had no voice transcript to pass to workflow generation; the task and workflow lists were both empty. The browser's “Use latest voice conversation” control correctly remained disabled for those empty sessions. The model's spoken claim that it had created something did not correspond to a saved workspace task or workflow.

The voice relay now retains incremental transcript fragments and flushes any unfinished text when Gemini completes a turn. The browser refreshes transcript availability and conversation text after each completed turn. The voice system instruction now explicitly says that conversation alone cannot create or save a workspace, task, workflow, or external change. Automated verification covers the turn-completion transcript flush; a fresh manual browser speech turn is still required to confirm the user's microphone path end to end.

## 7. Phase 4 completion checklist

- [x] Current Google Live model and audio formats checked against official docs.
- [x] Existing Phase 3 implementation retained and used.
- [x] Google SDK installed in the project environment.
- [x] Key loaded from ignored local `.env` without printing it.
- [x] Real Gemini Live session through GEVAX gateway returned audio and transcript.
- [x] Opt-in provider integration test added.
- [x] Existing unit/API tests, lint and JavaScript syntax checks run.
- [ ] Browser microphone permission and real spoken-input conversation manually verified.
- [ ] Actual hardware interruption and reconnect behavior manually verified.

Phase 4's backend integration is verified. The acceptance requirement for an end-to-end real spoken conversation remains pending the manual browser check. Phase 5 has not started.
