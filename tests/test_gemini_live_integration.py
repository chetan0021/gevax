"""Opt-in test against the configured Google Gemini Live service."""

import asyncio
import os

import pytest

from gevax.config import Settings
from gevax.voice_engine import GeminiLiveGateway

pytestmark = pytest.mark.skipif(
    os.getenv("GEVAX_RUN_GEMINI_LIVE_TEST") != "1",
    reason="set GEVAX_RUN_GEMINI_LIVE_TEST=1 to make a billable Gemini Live request",
)


def test_live_gateway_returns_spoken_audio():
    settings = Settings.from_env()
    if not settings.gemini_api_key:
        pytest.skip("GEVAX_GEMINI_API_KEY is not configured")

    async def exercise_live_session() -> int:
        audio_bytes = 0
        gateway = GeminiLiveGateway(settings.gemini_api_key, settings.gemini_live_model)
        async with gateway.connect() as live:
            # The current GEVAX browser flow sends PCM; text is used here to make
            # this provider smoke test independent of microphone hardware.
            await live._session.send_realtime_input(
                text="Reply with a short spoken greeting for the GEVAX Live integration test."
            )
            async with asyncio.timeout(30):
                async for event in live.receive():
                    audio_bytes += sum(len(chunk) for chunk in event.audio_chunks)
                    if event.turn_complete:
                        break
        return audio_bytes

    assert asyncio.run(exercise_live_session()) > 0
