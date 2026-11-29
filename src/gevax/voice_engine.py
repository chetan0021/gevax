"""Thin asynchronous adapter for Gemini Live; importing this module makes no network calls."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LiveEvent:
    audio_chunks: tuple[bytes, ...] = ()
    input_transcript: str | None = None
    input_final: bool = False
    output_transcript: str | None = None
    output_final: bool = False
    interrupted: bool = False
    turn_complete: bool = False
    resumption_handle: str | None = None


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


class GeminiLiveConnection:
    """Provider-specific session wrapper exposing only the operations GEVAX uses."""

    def __init__(self, session: Any, types_module: Any):
        self._session = session
        self._types = types_module

    async def send_audio(self, pcm_16khz_mono: bytes) -> None:
        await self._session.send_realtime_input(
            audio=self._types.Blob(data=pcm_16khz_mono, mime_type="audio/pcm;rate=16000")
        )

    async def finish_audio_segment(self) -> None:
        await self._session.send_realtime_input(audio_stream_end=True)

    async def send_history(self, turns: list[dict[str, str]]) -> None:
        if not turns:
            return
        content = [
            self._types.Content(
                role="user" if turn["role"] == "user" else "model",
                parts=[self._types.Part(text=turn["text"])],
            )
            for turn in turns
        ]
        await self._session.send_client_content(turns=content, turn_complete=False)

    async def receive(self) -> AsyncIterator[LiveEvent]:
        async for response in self._session.receive():
            server = _field(response, "server_content")
            update = _field(response, "session_resumption_update")
            chunks: list[bytes] = []
            input_text = output_text = None
            input_final = output_final = False
            interrupted = turn_complete = False

            if server:
                interrupted = bool(_field(server, "interrupted", False))
                turn_complete = bool(_field(server, "turn_complete", False))
                input_transcription = _field(server, "input_transcription")
                output_transcription = _field(server, "output_transcription")
                if input_transcription:
                    input_text = _field(input_transcription, "text")
                    input_final = bool(_field(input_transcription, "finished", True))
                if output_transcription:
                    output_text = _field(output_transcription, "text")
                    output_final = bool(_field(output_transcription, "finished", True))

                model_turn = _field(server, "model_turn")
                for part in _field(model_turn, "parts", ()) or ():
                    inline = _field(part, "inline_data")
                    data = _field(inline, "data") if inline else None
                    if isinstance(data, bytes):
                        chunks.append(data)
                    elif isinstance(data, str):
                        chunks.append(base64.b64decode(data))

            handle = None
            if update and _field(update, "resumable", False):
                handle = _field(update, "new_handle")

            yield LiveEvent(
                audio_chunks=tuple(chunks),
                input_transcript=input_text,
                input_final=input_final,
                output_transcript=output_text,
                output_final=output_final,
                interrupted=interrupted,
                turn_complete=turn_complete,
                resumption_handle=handle,
            )


class GeminiLiveGateway:
    def __init__(self, api_key: str, model: str):
        self._api_key = api_key.strip()
        self.model = model

    @asynccontextmanager
    async def connect(self, resumption_handle: str | None = None):
        if not self._api_key:
            raise RuntimeError("Gemini Live credentials are not configured")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError("Install the google-genai dependency to enable voice sessions") from exc

        client = genai.Client(
            api_key=self._api_key,
            http_options={"api_version": "v1beta"},
        )
        config = {
            "response_modalities": ["AUDIO"],
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "session_resumption": {"handle": resumption_handle} if resumption_handle else {},
            "context_window_compression": {"sliding_window": {}},
            "system_instruction": (
                "You are GEVAX, a voice interface for an enterprise workflow assistant. "
                "Answer clearly and briefly. Voice chat alone cannot create workspaces, tasks, "
                "workflows, or external changes. Never claim those actions were created or saved. "
                "Explain that the user can turn a saved voice conversation into a workflow draft "
                "using the app's 'Use latest voice conversation' control. Only say something was "
                "saved or executed when the app explicitly confirms it. Ask a clarifying question "
                "when the user's intent is unclear."
            ),
        }
        try:
            async with client.aio.live.connect(model=self.model, config=config) as session:
                yield GeminiLiveConnection(session, types)
        finally:
            close = getattr(client, "close", None)
            if close:
                close()
