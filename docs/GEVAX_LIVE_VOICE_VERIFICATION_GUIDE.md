# GEVAX Live Voice Manual Verification Procedure

> **Cost & Quota Notice:** This procedure uses the live Gemini Live API (`gemini-3.8-live`) and consumes Gemini API quota. Normal offline evaluation (`python -m gevax_eval`) never invokes Gemini.

## Prerequisites
1. Start GEVAX locally:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000
   ```
2. Open `http://127.0.0.1:8000/` in Chrome or Edge (`Ctrl+Shift+R` hard refresh).
3. Ensure a sample SOP document is uploaded in **Knowledge Base** (e.g., an Equipment Maintenance & Escalation SOP).

## Manual Verification Checklist

| # | Test Area | Action | Expected Observation |
|---|---|---|---|
| 1 | **Mic & Playback** | Click **Start speaking** and allow microphone permission. | Status pill changes to `Listening · speak naturally`; 3D blob enters `listening` state. |
| 2 | **Natural Turn-Taking** | Speak a short greeting in English and pause ~1.4s. | User transcript appears; GEVAX replies with audio and the 3D blob deforms smoothly to audio frequencies. |
| 3 | **Interruption & Barge-In** | Speak while GEVAX is talking. | Playback stops immediately (`interrupted`), status returns to `Listening`, and GEVAX processes the new input. |
| 4 | **Spoken Correction** | Say: *"Create a task for pump check — wait, make it Urgent Valve Inspection."* | Assistant acknowledges the corrected title without executing before approval. |
| 5 | **English & Hinglish** | Ask in Hinglish: *"Agar machine kharab ho jaye toh SOP kya kehta hai?"* | GEVAX calls `search_knowledge`, retrieves the English SOP, displays sources under Knowledge Context, and answers in Hindi/Hinglish. |
| 6 | **Response Latency** | Observe time from end of speech to first audible response. | Record actual observed ms (do not fabricate). |
| 7 | **Tool Invocation from Voice** | Ask an unsupported question (e.g., *"Mars rover policy kya hai?"*). | GEVAX states the knowledge base did not provide an answer rather than inventing policy. |
| 8 | **Reconnection & Errors** | Stop/restart or briefly toggle network, or click **Stop session** and **Start speaking** again. | Auto-reconnect attempts up to 5 times; explicit Stop closes cleanly (`code 1000`). |
| 9 | **Workflow & Spoken Confirmation** | Click **Use latest voice conversation** in **Workflow Graph**, validate, save, approve in **Approval Centre**, and run. | Task persists in **Workspace tasks** and appears in **Execution History**. |

## Optional: Record Real Measured Voice Telemetry (Dev Mode Only)
Only after running real live turns above, you may record genuine measured timings via `POST /v1/evaluation/voice-telemetry` (disabled in `production` mode) so `python -m gevax_eval` reflects actual measured voice latency and acoustic resilience.
