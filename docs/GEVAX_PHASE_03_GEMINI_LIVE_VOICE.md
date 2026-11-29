# GEVAX Phase 3 — Gemini Live Voice Engine

**Status:** Voice engine implemented and mocked end-to-end; authenticated Google service validation is waiting for local key setup and explicit user confirmation.  
**Date:** 2026-11-29  
**Current database revision:** `0003_live_voice_foundation`  
**Frontend:** A small same-origin HTML/JavaScript demo served by FastAPI. No Node build or login screen is required.

## 1. Existing voice implementation audit

Before Phase 3, the repository had no frontend, no Google GenAI SDK dependency, and no Gemini requests. `GeminiLiveGateway` only checked whether a key string existed. `POST /v1/voice-sessions` inserted local session metadata and returned `provider: not_connected`. The existing database already had `voice_sessions` and `conversation_messages`; text persistence was opt-in through an API endpoint. The microphone, audio playback, streaming, transcription, barge-in, and network recovery paths did not exist.

The environment loader uses `python-dotenv` in `src/gevax/config.py`. It reads a local `.env` with process environment values taking precedence. `.env` is gitignored; `.env.example` contains only an empty key placeholder. No Gemini key was included in this work or written to a file by the agent. No authenticated Gemini service call has been attempted.

The key-load check in this environment reports `Gemini key configured: False`; `.env` is currently absent and ignored by `.gitignore`. The existing seed command was run against local SQLite after confirming the database was at revision 0003 with no workspace/user rows. SQLite now has the `Local Demo` workspace and owner/member development identities, so the no-login development context can resolve its configured owner. Supabase was not seeded.

## 2. Current Google Live API compatibility

The implementation uses model `gemini-3.8-live`, which Google currently documents as the stable, low-latency audio-to-audio Live model. The Live API itself is documented as preview. The Python integration uses `google-genai` with API version `v1beta`. See Google's [Gemini 3.8 Live model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live), [Live API overview](https://ai.google.dev/gemini-api/docs/live), and [Python SDK Live tutorial](https://ai.google.dev/gemini-api/docs/live-api/get-started-sdk).

The browser sends mono signed 16-bit little-endian PCM at 16 kHz; the model returns mono signed 16-bit little-endian PCM at 24 kHz. The session enables input and output transcription, server-side voice activity detection, session resumption, and sliding-window context compression. Google documents barge-in as cancellation of current generation when VAD detects user speech; the frontend stops any already queued playback when it receives the interruption event. Google documents session resumption tokens for reconnecting Live sessions and audio-only session limits without compression. See the [Live API technical specifications](https://ai.google.dev/gemini-api/docs/live), [capabilities and interruption guide](https://ai.google.dev/gemini-api/docs/live-guide), and [session management](https://ai.google.dev/gemini-api/docs/live-api/session-management).

## 3. Architecture and data flow

This phase uses a **server-to-server** stream. The long-lived Gemini key stays in the backend. The browser sends audio to the local GEVAX backend over a same-origin WebSocket; the backend forwards it to Gemini and streams the response back. This adds a network hop versus direct browser-to-Gemini. Google documents direct client-to-server as lower latency and recommends short-lived ephemeral tokens for that design; GEVAX does not expose a long-lived key in a browser. Since user-facing authentication is deferred, direct browser tokens are not introduced in this development phase. See Google's [Live API implementation approaches](https://ai.google.dev/gemini-api/docs/live#implementation-approach) and [ephemeral token guidance](https://ai.google.dev/gemini-api/docs/live-api/ephemeral-tokens).

```mermaid
sequenceDiagram
  participant U as User
  participant B as Browser demo
  participant A as FastAPI / voice session manager
  participant D as PostgreSQL or SQLite
  participant G as Gemini Live
  U->>B: Grant microphone and speak
  B->>A: POST /v1/voice-sessions
  A->>D: Create session in current workspace
  B->>A: WebSocket /v1/voice-sessions/{id}/live
  B->>A: 16 kHz PCM audio frames (transient)
  A->>G: Live audio stream via google-genai
  G-->>A: Audio chunks, transcripts, interruption/resumption events
  A->>D: Save final text transcript and session resume handle
  A-->>B: 24 kHz PCM audio + text/status events
  B-->>U: Play spoken response and show transcript
  U->>B: Interrupt or stop
```

The WebSocket contract accepts binary PCM frames and JSON controls `audio_stream_end` and `stop`. It returns binary response audio and JSON `session`, `transcript`, `interrupted`, `turn_complete`, or `error` events. Audio frames are bounded and are not written to SQLite/PostgreSQL. Only final transcriptions are persisted. Transcript sequence numbers preserve order across turns. The resumption handle is stored in the voice-session row so a reconnect can resume the Live session; if the provider rejects a saved handle, the backend starts a new connection and replays a bounded transcript context.

The UI handles microphone-denied errors, active/listening/speaking/reconnecting states, playback queue cancellation on barge-in, retry with capped exponential backoff, session stop, transcript restoration, and session resumption from a saved browser session ID. Browser audio APIs require localhost or HTTPS. Noise cancellation, noise suppression, and automatic gain control are requested from the browser.

## 4. Local Gemini setup (do not send the key in chat)

The account, project, API access, billing tier, and key were not assumed to exist. Complete these steps locally when ready:

1. Open [Google AI Studio API keys](https://aistudio.google.com/apikey) and sign in to the Google account you want to use.
2. If this is your first AI Studio project, accept its terms; AI Studio may create a default Google Cloud project. If you already have a Google Cloud project, open AI Studio **Dashboard → Projects → Import projects**, choose the project, then go to **API Keys**. These steps match Google's [API key guide](https://ai.google.dev/gemini-api/docs/api-key).
3. Select **Create API key** and choose the project. If AI Studio says you lack permission, use a project where you have key-creation access or ask that project's administrator to grant the documented API key permissions. Do not paste the key into chat.
4. From the repository folder, copy the example configuration if `.env` does not already exist:

   ```powershell
   Copy-Item .env.example .env
   ```

5. Open `.env` locally in an editor and set `GEVAX_GEMINI_API_KEY` to the key. Keep it only in this ignored local file or a private secret store. Do not put it in `.env.example`, frontend code, screenshots, or Git. `.env` is loaded by the backend's existing `python-dotenv` setup. Restart Uvicorn after changing it.
6. Check that configuration loaded without printing the value:

   ```powershell
   .\.venv\Scripts\python.exe -c "from gevax.config import Settings; print('Gemini key configured:', bool(Settings.from_env().gemini_api_key))"
   ```

   Expected output is `Gemini key configured: True`. This check reads local configuration only and does not contact Google.

Google documents that new AI Studio keys default to authorization keys and that unrestricted standard keys are rejected; use the official [key setup and type guidance](https://ai.google.dev/gemini-api/docs/api-key) if a key or project is not accepted. Check current [pricing and quota](https://ai.google.dev/gemini-api/docs/pricing) before extended voice testing. **After setting the key locally, tell me “Gemini key is configured.” Do not send the key. I will wait for that confirmation before making any authenticated Gemini API call.**

### SDK install status

The project now declares `google-genai>=1.55,<2`. I attempted `.venv\Scripts\python.exe -m pip install "google-genai>=1.55,<2"`; the execution environment's package index returned `No matching distribution found` (no versions were available). Therefore, the SDK is not installed in this sandbox and real provider sessions cannot run here yet. When package access is available, run that install command in the existing `.venv`, then restart the server. The code lazy-loads the SDK, so the application and mock tests work without it installed.

## 5. Start the local voice demo

The project's `.env.example` enables development-only single-user context and leaves the Gemini key empty. Ensure the configured demo owner/workspace rows exist by running the existing safe seed command against the intended local database. Then start the API from PowerShell:

```powershell
cd C:\Users\Chetan\Documents\GEVAX
.\.venv\Scripts\Activate.ps1
alembic upgrade head
python -m gevax.seed
uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000), allow microphone access, and select **Start speaking**. `localhost`/loopback is a secure context for browser microphone APIs. No login screen is part of this flow. With no key, the session WebSocket returns a clear `gemini_not_configured` message; after configuring a key and restarting the server, the voice stream can connect. If the key is not configured, no Gemini request is made.

## 6. Persistence, privacy, and recovery

Alembic revision `0003_live_voice_foundation` adds a nullable text resumption handle to `voice_sessions` and a per-session ordered message sequence with a unique constraint. Before applying it to Supabase, the database was at revision 0002 and had zero voice-session and conversation-message rows. The migration was applied additively to both Supabase and the existing SQLite database. It does not delete, reset, or replace tables or rows. Downgrade refuses to discard transcript-order or provider-resumption data; use a backup and a forward migration for production recovery.

Final input/output text transcripts and timestamps are persisted. Raw microphone and speaker PCM remain in memory only. The saved resumption handle is operational state and should be treated as private session data. This phase does not add audio recording or use the microphone stream for training.

The browser reconnects up to five times with capped exponential delay. The backend first offers the last provider resumption handle; if that cannot be used, it opens a new Live connection and seeds at most 20 recent persisted turns. A user may also stop the session and start a fresh one. Session resumption and context compression are configured according to Google's current [session management guide](https://ai.google.dev/gemini-api/docs/live-api/session-management).

## 7. Tests and what remains unverified

Tests run before any credentialed provider request:

| Test/check | Result |
|---|---|
| Default SQLite suite: `.venv\Scripts\python.exe -m pytest -q` | **32 passed, 2 skipped**; skips are opt-in PostgreSQL tests |
| Supabase-enabled suite, including schema and transaction constraints | **34 passed** |
| Mocked Live WebSocket flow | **Passed:** 16 kHz PCM forwarding, transcript events, 24 kHz output bytes, interruption event, session handle save, ordered transcript persistence, explicit stop |
| Missing key path | **Passed:** returns `gemini_not_configured`; fake provider is not called |
| Session migration on SQLite and Supabase | **Passed:** revision `0003_live_voice_foundation` |
| Ruff | **All checks passed** |
| `node --check` for app.js and pcm-capture.js | **Passed** |
| Live Uvicorn on loopback with local SQLite and an empty Gemini key | **Passed:** `/healthz`, `/readyz`, `/`, and `/assets/app.js` returned HTTP 200 |
| Actual browser microphone permission, audio playback, long session and recovery | **Not run** |
| Authenticated Gemini Live request and measured speech quality/latency | **Not run; waiting for local key setup and explicit confirmation** |

The mocked tests validate application transport logic only. They do not demonstrate Google credentials, project access, model availability, actual audio recognition, spoken response quality, latency, background noise behavior, or real network recovery. Do not treat the voice demo as acceptance-complete until those manual and credentialed tests have been run.

## Phase 3 acceptance

- [x] Existing implementation and database voice tables inspected.
- [x] Current official Live model, formats, interruptions, and session-management capabilities verified.
- [x] Backend-to-Gemini adapter and browser microphone/playback UI implemented without a login screen.
- [x] Transcript persistence, message ordering, reconnect handle, and migration implemented.
- [x] Mocked streaming, transcript, interruption, missing-key, persistence, and session-stop paths tested.
- [ ] Google API key installed locally and confirmed by user; no authenticated call has been made.
- [ ] Real spoken conversation, microphone permission, long-session stability, measured latency/quality, and recovery against Google/browser verified.

**Current result:** The code path and local UI are implemented, but Phase 3 is not fully accepted until the user configures the Google credential locally and confirms that configuration so real service/browser tests can be run. No Phase 4 work has started.
