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
from gevax.embeddings import EmbeddingError
from gevax.knowledge_map import build_knowledge_map
from gevax.knowledge_service import retrieve_knowledge
from gevax.models import Execution, VoiceSession, Workflow, WorkspaceTask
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


def _search_workspace_knowledge(factory, workspace_id: str, query: str, embedder) -> list[dict]:
    with factory() as db:
        hits = retrieve_knowledge(db, workspace_id, query, limit=5, embedder=embedder)
        return [
            {
                "document_id": hit.document_id,
                "title": hit.title,
                "source_uri": hit.source_uri,
                "source_filename": hit.source_filename,
                "page_number": hit.page_number,
                "chunk_index": hit.chunk_index,
                "reference": hit.reference,
                "score": round(hit.score, 4),
                "content": hit.content,
            }
            for hit in hits
        ]


def _search_workspace_history(factory, workspace_id: str, query: str) -> dict:
    """Read-only lookup of recent tasks and workflow executions in the current workspace."""
    terms = [t.strip().lower() for t in query.split() if len(t.strip()) >= 2][:6]
    with factory() as db:
        task_rows = db.scalars(
            select(WorkspaceTask)
            .where(WorkspaceTask.workspace_id == workspace_id)
            .order_by(WorkspaceTask.created_at.desc())
            .limit(20)
        ).all()
        matched_tasks = [
            {
                "id": row.id,
                "title": row.title,
                "description": row.description[:400],
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in task_rows
            if not terms
            or any(
                term in f"{row.title} {row.description}".lower()
                for term in terms
            )
        ][:5]
        exec_rows = db.execute(
            select(Execution, Workflow.name)
            .join(Workflow, Workflow.id == Execution.workflow_id)
            .where(Execution.workspace_id == workspace_id)
            .order_by(Execution.created_at.desc())
            .limit(15)
        ).all()
        matched_executions = [
            {
                "id": ex.id,
                "workflow_name": wf_name,
                "status": ex.status,
                "created_at": ex.created_at.isoformat() if ex.created_at else None,
                "error_message": ex.error_message,
            }
            for ex, wf_name in exec_rows
            if not terms
            or any(
                term in f"{wf_name} {ex.status} {ex.error_message or ''}".lower()
                for term in terms
            )
        ][:5]
        return {
            "tasks": matched_tasks,
            "executions": matched_executions,
            "message": ""
            if (matched_tasks or matched_executions)
            else "No matching previous tasks or workflow executions were found in this workspace.",
        }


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
            await websocket.send_json({
                "type": "session", "status": "active", "model": settings.gemini_live_model,
                "search_enabled": bool(settings.gemini_search_enabled),
                "search_provider": (
                    "tavily" if settings.gemini_search_enabled and settings.tavily_api_key
                    else "google" if settings.gemini_search_enabled
                    else None
                ),
                "weather_enabled": bool(settings.weather_enabled),
            })
            pending_transcripts = {"user": "", "assistant": ""}
            tool_tasks: dict[str, asyncio.Task] = {}
            tools_used: set[str] = set()
            lookup_counts = {"web_search": 0, "get_weather": 0, "search_knowledge": 0, "search_workspace_history": 0}
            lookup_epoch = 0

            async def answer_tool(call: dict, event_epoch: int) -> None:
                function_id = str(call.get("id") or "")
                name = str(call.get("name") or "")
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                if not function_id or name not in {"web_search", "get_weather", "search_knowledge", "search_workspace_history"}:
                    return
                if name in tools_used:
                    result = {"error": "Only one lookup of this type is allowed in each user turn."}
                    await websocket.send_json({"type": "lookup_status", "lookup": name, "status": "unavailable", "message": result["error"], "epoch": event_epoch})
                    await live.send_function_response(function_id, name, result)
                    return
                if lookup_counts[name] >= 5:
                    result = {"error": "This voice session has reached its five-lookup safety limit for this tool."}
                    await websocket.send_json({"type": "lookup_status", "lookup": name, "status": "unavailable", "message": result["error"], "epoch": event_epoch})
                    await live.send_function_response(function_id, name, result)
                    return
                tools_used.add(name)
                lookup_counts[name] += 1
                if name == "web_search" and not (settings.gemini_search_enabled and settings.tavily_api_key):
                    result = {"error": "Live web search is not configured."}
                    await websocket.send_json({"type": "lookup_status", "lookup": name, "status": "unavailable", "epoch": event_epoch})
                    await live.send_function_response(function_id, name, result)
                    return
                if name == "get_weather" and not settings.weather_enabled:
                    result = {"error": "Weather lookup is disabled."}
                    await websocket.send_json({"type": "lookup_status", "lookup": name, "status": "unavailable", "epoch": event_epoch})
                    await live.send_function_response(function_id, name, result)
                    return
                await websocket.send_json({
                    "type": "lookup_status",
                    "lookup": name,
                    "status": "searching" if name in {"web_search", "search_knowledge", "search_workspace_history"} else "loading",
                    "epoch": event_epoch,
                })
                ui_message = None
                try:
                    from gevax.web_services import LookupError, get_weather, web_search

                    if name == "web_search":
                        query = args.get("query")
                        result = await web_search(query, settings.tavily_api_key)
                        ui_message = {"type": "web_sources", **result, "epoch": event_epoch}
                    elif name == "get_weather":
                        location = args.get("location")
                        forecast = args.get("forecast", False)
                        result = await get_weather(location, forecast)
                        ui_message = {"type": "weather_result", "data": result, "epoch": event_epoch}
                    elif name == "search_workspace_history":
                        query = str(args.get("query") or "").strip()
                        if len(query) < 2 or len(query) > 300:
                            result = {"error": "Provide a workspace history query between 2 and 300 characters."}
                            ui_message = {
                                "type": "lookup_status", "lookup": name, "status": "unavailable",
                                "message": result["error"], "epoch": event_epoch,
                            }
                        else:
                            result = await asyncio.to_thread(
                                _search_workspace_history,
                                websocket.app.state.SessionLocal,
                                principal.workspace_id,
                                query,
                            )
                            ui_message = {
                                "type": "workspace_history", "query": query,
                                "tasks": result["tasks"], "executions": result["executions"],
                                "epoch": event_epoch,
                            }
                    else:
                        query = args.get("query")
                        if not isinstance(query, str) or len(query.strip()) < 2 or len(query) > 500:
                            result = {"error": "Ask a document question between 2 and 500 characters."}
                            ui_message = {
                                "type": "lookup_status", "lookup": name, "status": "unavailable",
                                "message": result["error"], "epoch": event_epoch,
                            }
                        else:
                            results = await asyncio.to_thread(
                                _search_workspace_knowledge,
                                websocket.app.state.SessionLocal,
                                principal.workspace_id,
                                query,
                                websocket.app.state.knowledge_embedder,
                            )
                            result = {
                                "results": results,
                                "message": "" if results else "No relevant workspace document passages were found.",
                            }
                            ui_message = {
                                "type": "knowledge_sources", "query": query,
                                "results": results, "epoch": event_epoch,
                            }
                except LookupError as exc:
                    result = {"error": str(exc)}
                    ui_message = {"type": "lookup_status", "lookup": name, "status": "unavailable", "message": str(exc), "epoch": event_epoch}
                except asyncio.CancelledError:
                    raise
                except EmbeddingError as exc:
                    result = {"error": str(exc)}
                    ui_message = {
                        "type": "lookup_status", "lookup": name, "status": "unavailable",
                        "message": str(exc), "epoch": event_epoch,
                    }
                except Exception as exc:  # noqa: BLE001 - provider failures are surfaced without details
                    logger.warning("voice_lookup_failed lookup=%s error_type=%s", name, type(exc).__name__)
                    result = {"error": "The lookup service is temporarily unavailable."}
                await live.send_function_response(function_id, name, result)
                if ui_message is None:
                    ui_message = {"type": "lookup_status", "lookup": name, "status": "unavailable", "message": result["error"], "epoch": event_epoch}
                await websocket.send_json(ui_message)
                if name == "search_knowledge" and isinstance(result, dict) and result.get("results"):
                    try:
                        kmap = build_knowledge_map(str(args.get("query") or ""), result["results"])
                        await websocket.send_json(
                            {"type": "knowledge_map", "map": kmap.model_dump(mode="json"), "epoch": event_epoch}
                        )
                    except Exception:  # noqa: BLE001 - map generation must never break voice
                        logger.debug("voice_knowledge_map_skipped")

            async def relay_provider_events() -> None:
                nonlocal lookup_epoch
                async for event in live.receive():
                    for function_id in event.cancelled_function_ids:
                        task = tool_tasks.pop(str(function_id), None)
                        if task:
                            task.cancel()
                    for call in event.function_calls:
                        function_id = str(call.get("id") or "")
                        if function_id:
                            task = asyncio.create_task(answer_tool(call, lookup_epoch))
                            tool_tasks[function_id] = task
                            task.add_done_callback(lambda done, key=function_id: tool_tasks.pop(key, None))
                    if event.resumption_handle:
                        _save_session_state(
                            websocket.app.state.SessionLocal,
                            voice_session_id,
                            principal,
                            resumption_handle=event.resumption_handle,
                        )
                    if event.web_sources:
                        await websocket.send_json({
                            "type": "web_sources",
                            "provider": "google_search_grounding",
                            "query": event.web_search_queries[0] if event.web_search_queries else "Google Search",
                            "queries": list(event.web_search_queries),
                            "sources": list(event.web_sources),
                            "epoch": lookup_epoch,
                        })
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
                        lookup_epoch += 1
                        for task in list(tool_tasks.values()):
                            task.cancel()
                        tool_tasks.clear()
                        await websocket.send_json({"type": "interrupted", "epoch": lookup_epoch})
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
                        elif control.get("type") == "speech_start":
                            lookup_epoch += 1
                            tools_used.clear()
                            for task in list(tool_tasks.values()):
                                task.cancel()
                            tool_tasks.clear()
                            await websocket.send_json({"type": "lookup_status", "lookup": "all", "status": "cleared", "epoch": lookup_epoch})
                        elif control.get("type") == "stop":
                            explicit_stop = True
                            break
                if receiver.done():
                    await receiver
            finally:
                for task in list(tool_tasks.values()):
                    task.cancel()
                if tool_tasks:
                    await asyncio.gather(*tool_tasks.values(), return_exceptions=True)
                tool_tasks.clear()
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
