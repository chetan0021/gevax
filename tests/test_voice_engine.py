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
                    grounding_metadata=SimpleNamespace(
                        web_search_queries=["current policy update"],
                        grounding_chunks=[
                            SimpleNamespace(
                                web=SimpleNamespace(
                                    uri="https://example.org/policy", title="Policy source"
                                )
                            ),
                            SimpleNamespace(
                                web=SimpleNamespace(
                                    uri="javascript:alert(1)", title="Unsafe source"
                                )
                            ),
                        ],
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
        assert event.web_search_queries == ("current policy update",)
        assert event.web_sources == ({"title": "Policy source", "url": "https://example.org/policy"},)

    asyncio.run(verify())


def test_gateway_rejects_missing_key_without_importing_or_connecting():
    gateway = GeminiLiveGateway("  ", "gemini-3.8-live")

    async def verify():
        with pytest.raises(RuntimeError, match="credentials are not configured"):
            async with gateway.connect():
                raise AssertionError("No provider session should be opened")

    asyncio.run(verify())


def test_live_tool_calls_are_normalized_and_function_response_is_sent():
    class Session:
        async def receive(self):
            yield SimpleNamespace(
                tool_call=SimpleNamespace(function_calls=[
                    SimpleNamespace(id="fc-1", name="web_search", args={"query": "today"})
                ]),
                tool_call_cancellation=None,
                server_content=None,
                session_resumption_update=None,
            )

        async def send_tool_response(self, **kwargs):
            self.response = kwargs["function_responses"][0]

    session = Session()
    types = SimpleNamespace(
        FunctionResponse=lambda **kwargs: SimpleNamespace(**kwargs),
    )
    connection = GeminiLiveConnection(session, types)

    async def verify():
        event = await anext(connection.receive())
        assert event.function_calls == ({"id": "fc-1", "name": "web_search", "args": {"query": "today"}},)
        await connection.send_function_response("fc-1", "web_search", {"sources": []})
        assert session.response.scheduling == "INTERRUPT"
        assert session.response.response == {"sources": []}

    asyncio.run(verify())


def test_gateway_declares_only_enabled_optional_tools(monkeypatch):
    from contextlib import asynccontextmanager

    from google import genai

    seen = {}

    class FakeClient:
        def __init__(self, **kwargs):
            self.aio = SimpleNamespace(live=SimpleNamespace(connect=self.connect))

        @asynccontextmanager
        async def connect(self, model, config):
            seen["model"] = model
            seen["config"] = config
            yield SimpleNamespace()

        def close(self):
            pass

    monkeypatch.setattr(genai, "Client", FakeClient)

    async def verify():
        gateway = GeminiLiveGateway("test-key", "gemini-3.8-live", search_enabled=True,
                                    tavily_api_key="test-tavily", weather_enabled=True)
        async with gateway.connect():
            pass
        assert seen["model"] == "gemini-3.8-live"
        names = [item["name"] for item in seen["config"]["tools"][0]["function_declarations"]]
        assert names == ["web_search", "get_weather", "search_knowledge", "search_workspace_history"]
        assert all(item["behavior"] == "NON_BLOCKING"
                   for item in seen["config"]["tools"][0]["function_declarations"])

        disabled = GeminiLiveGateway("test-key", "gemini-3.8-live", search_enabled=True,
                                     tavily_api_key="", weather_enabled=False)
        async with disabled.connect():
            pass
        assert seen["config"]["tools"][0] == {"google_search": {}}
        grounded_declarations = seen["config"]["tools"][1]["function_declarations"]
        assert [item["name"] for item in grounded_declarations] == ["search_knowledge", "search_workspace_history"]

        disabled_search = GeminiLiveGateway("test-key", "gemini-3.8-live", search_enabled=False,
                                            tavily_api_key="", weather_enabled=False)
        async with disabled_search.connect():
            pass
        disabled_tools = seen["config"]["tools"]
        assert len(disabled_tools) == 1
        assert [item["name"] for item in disabled_tools[0]["function_declarations"]] == ["search_knowledge", "search_workspace_history"]

    asyncio.run(verify())
