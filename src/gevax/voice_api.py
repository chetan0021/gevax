"""Voice WebSocket route: browser PCM and Gemini Live events, with transcript-only persistence."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from gevax.db import get_session
from gevax.models import VoiceSession
from gevax.security import Principal, current_principal
from gevax.services import add_message

router = APIRouter()
logger = logging.getLogger("gevax.voice")
MAX_AUDIO_FRAME_BYTES = 64 * 1024


def _same_origin(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    parsed = urlparse(origin)
    request_host = websocket.headers.get("host", "").lower()
    return parsed.scheme in {"http", "https"} and parsed.netloc.lower() == request_host


def _save_session_state(
    factory,
    voice_session_id: str,
    principal: Principal,
    *,
    status: str | None = None,
    resumption_handle: str | None = None,
) -> None:
    with factory() as db:
        row = db.scalar(
            select(VoiceSession).where(
                VoiceSession.id == voice_session_id,
                VoiceSession.workspace_id == principal.workspace_id,
                VoiceSession.user_id == principal.user_id,
            )
        )
        if row is None:
            return
        if status is not None:
            row.status = status
        if resumption_handle is not None:
            row.session_resumption_handle = resumption_handle
        db.commit()


def _persist_transcript(
    factory,
    principal: Principal,
    voice_session_id: str,
    role: str,
    text: str,
) -> None:
    if not text.strip():
        return
    with factory() as db:
        add_message(
            db,
            principal,
            voice_session_id,
            role,
            text.strip()[:12000],
            {"source": "gemini_live_transcription"},
        )


def _merge_transcript_text(current: str, fragment: str) -> str:
    """Join incremental transcription fragments without duplicating cumulative updates."""
    fragment = fragment.strip()
    if not fragment:
        return current
    if not current:
        return fragment
    if fragment.startswith(current):
        return fragment
    if current.startswith(fragment) or current.endswith(fragment):
        return current
    return f"{current} {fragment}"


@asynccontextmanager
async def _connect_live(gateway, resume_handle: str | None, history: list[dict[str, str]]):
    if resume_handle:
        manager = gateway.connect(resumption_handle=resume_handle)
        try:
            live = await manager.__aenter__()
        except Exception as exc:  # noqa: BLE001 - Provider rejection types vary by SDK release.
            logger.warning("voice_resume_rejected error_type=%s", type(exc).__name__)
        else:
            try:
                yield live
            except BaseException as exc:
                await manager.__aexit__(type(exc), exc, exc.__traceback__)
                raise
            else:
                await manager.__aexit__(None, None, None)
            return

    async with gateway.connect(resumption_handle=None) as live:
        if history:
            await live.send_history(history)
        yield live


@router.websocket("/v1/voice-sessions/{voice_session_id}/live")
async def live_voice(
    websocket: WebSocket,
    voice_session_id: str,
    principal: Principal = Depends(current_principal),
    db: Session = Depends(get_session),
) -> None:
    if not _same_origin(websocket):
        await websocket.close(code=1008, reason="Voice WebSocket must use the app origin")
        return

    row = db.scalar(
        select(VoiceSession).where(
            VoiceSession.id == voice_session_id,
            VoiceSession.workspace_id == principal.workspace_id,
            VoiceSession.user_id == principal.user_id,
        )
    )
    if row is None:
        await websocket.close(code=4404, reason="Voice session not found")
        return
    if row.status == "ended":
        await websocket.close(code=4409, reason="Voice session has ended")
        return

    settings = websocket.app.state.settings
    await websocket.accept()
    if not settings.gemini_api_key:
        _save_session_state(websocket.app.state.SessionLocal, voice_session_id, principal, status="failed")
        await websocket.send_json(
            {
                "type": "error",
                "code": "gemini_not_configured",
                "message": "Gemini Live is not configured. Set GEVAX_GEMINI_API_KEY in the local .env file and restart the server.",
            }
        )
        await websocket.close(code=1013, reason="Gemini Live is not configured")
        return

    gateway_factory = websocket.app.state.voice_gateway_factory
    gateway = gateway_factory(settings)
    resume_handle = row.session_resumption_handle
    from gevax.models import ConversationMessage

    history_rows = db.scalars(
        select(ConversationMessage)
        .where(
            ConversationMessage.voice_session_id == voice_session_id,
            ConversationMessage.workspace_id == principal.workspace_id,
        )
        .order_by(ConversationMessage.sequence.desc())
        .limit(20)
    ).all()
    history = [
        {"role": message.role, "text": message.text[:4000]}
        for message in reversed(history_rows)
        if message.role in {"user", "assistant"}
    ]

    try:
        async with _connect_live(gateway, resume_handle, history) as live:
            _save_session_state(
                websocket.app.state.SessionLocal,
                voice_session_id,
                principal,
                status="active",
            )
            await websocket.send_json({"type": "session", "status": "active", "model": settings.gemini_live_model})
            pending_transcripts = {"user": "", "assistant": ""}

            async def relay_provider_events() -> None:
                async for event in live.receive():
                    if event.resumption_handle:
                        _save_session_state(
                            websocket.app.state.SessionLocal,
                            voice_session_id,
                            principal,
                            resumption_handle=event.resumption_handle,
                        )
                    if event.input_transcript is not None:
                        pending_transcripts["user"] = _merge_transcript_text(
                            pending_transcripts["user"], event.input_transcript
                        )
                        await websocket.send_json(
                            {"type": "transcript", "role": "user", "text": event.input_transcript, "final": event.input_final}
                        )
                        if event.input_final:
                            _persist_transcript(
                                websocket.app.state.SessionLocal,
                                principal,
                                voice_session_id,
                                "user",
                                pending_transcripts["user"],
                            )
                            pending_transcripts["user"] = ""
                    if event.output_transcript is not None:
                        pending_transcripts["assistant"] = _merge_transcript_text(
                            pending_transcripts["assistant"], event.output_transcript
                        )
                        await websocket.send_json(
                            {"type": "transcript", "role": "assistant", "text": event.output_transcript, "final": event.output_final}
                        )
                        if event.output_final:
                            _persist_transcript(
                                websocket.app.state.SessionLocal,
                                principal,
                                voice_session_id,
                                "assistant",
                                pending_transcripts["assistant"],
                            )
                            pending_transcripts["assistant"] = ""
                    for chunk in event.audio_chunks:
                        await websocket.send_bytes(chunk)
                    if event.interrupted:
                        await websocket.send_json({"type": "interrupted"})
                    if event.turn_complete:
                        # Some Live model updates omit the final-transcription flag. Flush
                        # the last text at turn completion so history remains usable.
                        for role, transcript in pending_transcripts.items():
                            if transcript:
                                _persist_transcript(
                                    websocket.app.state.SessionLocal,
                                    principal,
                                    voice_session_id,
                                    role,
                                    transcript,
                                )
                                pending_transcripts[role] = ""
                        await websocket.send_json({"type": "turn_complete"})

            receiver = asyncio.create_task(relay_provider_events())
            explicit_stop = False
            try:
                while not receiver.done():
                    try:
                        message = await asyncio.wait_for(websocket.receive(), timeout=0.2)
                    except TimeoutError:
                        continue
                    if message["type"] == "websocket.disconnect":
                        break
                    pcm = message.get("bytes")
                    if pcm is not None:
                        if not pcm or len(pcm) > MAX_AUDIO_FRAME_BYTES or len(pcm) % 2:
                            await websocket.send_json(
                                {"type": "error", "code": "invalid_audio_frame", "message": "Audio frames must be non-empty 16-bit PCM chunks no larger than 64 KiB."}
                            )
                            continue
                        await live.send_audio(pcm)
                        continue
                    text_message = message.get("text")
                    if text_message:
                        try:
                            control = json.loads(text_message)
                        except json.JSONDecodeError:
                            await websocket.send_json(
                                {"type": "error", "code": "invalid_control_message", "message": "Control messages must be JSON."}
                            )
                            continue
                        if control.get("type") == "audio_stream_end":
                            await live.finish_audio_segment()
                        elif control.get("type") == "stop":
                            explicit_stop = True
                            break
                if receiver.done():
                    await receiver
            finally:
                if not receiver.done():
                    receiver.cancel()
                    await asyncio.gather(receiver, return_exceptions=True)
            if explicit_stop:
                _save_session_state(
                    websocket.app.state.SessionLocal,
                    voice_session_id,
                    principal,
                    status="ended",
                )
    except WebSocketDisconnect:
        # Keep the DB session resumable; the browser reconnects with the same voice session id.
        return
    except Exception as exc:  # noqa: BLE001 - Provider/SDK failures have varied concrete types.
        logger.error("voice_connection_failed error_type=%s", type(exc).__name__)
        _save_session_state(
            websocket.app.state.SessionLocal,
            voice_session_id,
            principal,
            status="failed",
        )
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "code": "gemini_live_unavailable",
                    "message": "The voice connection ended unexpectedly. Reconnect or start a new session.",
                }
            )
            await websocket.close(code=1011, reason="Gemini Live connection failed")
        except (WebSocketDisconnect, RuntimeError):
            logger.debug("voice_error_notice_skipped client_already_disconnected")
