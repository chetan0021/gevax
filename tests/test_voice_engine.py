import asyncio
from types import SimpleNamespace

import pytest

from gevax.voice_api import _merge_transcript_text
from gevax.voice_engine import GeminiLiveConnection, GeminiLiveGateway


def test_transcript_fragments_merge_incremental_and_cumulative_updates():
    assert _merge_transcript_text("Create a cube", "Create a cube with six sides") == (
        "Create a cube with six sides"
    )
    assert _merge_transcript_text("Create a", "cube") == "Create a cube"
    assert _merge_transcript_text("Create a cube", "cube") == "Create a cube"


def test_live_connection_sends_pcm_blob_and_normalizes_provider_events():
    class Session:
        async def send_realtime_input(self, **kwargs):
            self.audio = kwargs["audio"]

        async def receive(self):
            yield SimpleNamespace(
                server_content=SimpleNamespace(
                    input_transcription=SimpleNamespace(text="heard words", finished=True),
                    output_transcription=SimpleNamespace(text="spoken words", finished=True),
                    model_turn=SimpleNamespace(
                        parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"\x00\x00"))]
                    ),
                    interrupted=True,
                    turn_complete=True,
                ),
                session_resumption_update=SimpleNamespace(
                    resumable=True, new_handle="resume-handle"
                ),
            )

    session = Session()
    connection = GeminiLiveConnection(
        session,
        SimpleNamespace(Blob=lambda **kwargs: SimpleNamespace(**kwargs)),
    )

    async def verify():
        await connection.send_audio(b"\x01\x00" * 320)
        event = await anext(connection.receive())
        assert session.audio.mime_type == "audio/pcm;rate=16000"
        assert session.audio.data == b"\x01\x00" * 320
        assert event.input_transcript == "heard words" and event.input_final
        assert event.output_transcript == "spoken words" and event.output_final
        assert event.audio_chunks == (b"\x00\x00",)
        assert event.interrupted and event.turn_complete
        assert event.resumption_handle == "resume-handle"

    asyncio.run(verify())


def test_gateway_rejects_missing_key_without_importing_or_connecting():
    gateway = GeminiLiveGateway("  ", "gemini-3.8-live")

    async def verify():
        with pytest.raises(RuntimeError, match="credentials are not configured"):
            async with gateway.connect():
                raise AssertionError("No provider session should be opened")

    asyncio.run(verify())
