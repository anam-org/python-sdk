import asyncio
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
import pytest_asyncio
from aiortc import MediaStreamTrack

from anam import AnamClient, Session
from anam._api import CoreApiClient
from anam._user_audio_input_track import UserAudioInputTrack

from .fake_engine import FakeEngine, session_info_for

SAMPLE_RATE = 48000
SAMPLES_PER_CHUNK = 960  # 20 ms
TONE = (
    (np.sin(2 * np.pi * 400 * np.arange(SAMPLES_PER_CHUNK) / SAMPLE_RATE) * 12000)
    .astype(np.int16)
    .tobytes()
)


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[FakeEngine]:
    async with FakeEngine() as fake:
        fake.answer_offers = "aiortc"
        yield fake


@pytest_asyncio.fixture
async def session(engine: FakeEngine, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Session]:
    info = session_info_for(engine)
    monkeypatch.setattr(CoreApiClient, "start_session", AsyncMock(return_value=info))
    client = AnamClient(api_key="test-key", persona_id="test-persona")
    session = await client.connect_async()
    pc = client._streaming_client and client._streaming_client._peer_connection
    assert pc
    await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)
    yield session
    await session.close()


async def loudest(session: Session, received: MediaStreamTrack, chunks: int) -> int:
    """Send `chunks` of a tone in real time and return the engine's peak in the second half."""
    peaks: list[int] = []

    async def listen() -> None:
        while True:
            peaks.append(int(np.abs((await received.recv()).to_ndarray()).max()))

    listener = asyncio.create_task(listen())
    for _ in range(chunks):
        session.send_user_audio(TONE, SAMPLE_RATE, 1)
        await asyncio.sleep(0.02)
    listener.cancel()
    assert len(peaks) > chunks // 2, "the audio stream must keep flowing"
    return max(peaks[len(peaks) // 2 :])


@pytest.mark.asyncio
async def test_engine_hears_silence_while_muted(engine: FakeEngine, session: Session) -> None:
    received = next(
        r.track for r in engine.peers[-1].getReceivers() if r.track and r.track.kind == "audio"
    )

    assert await loudest(session, received, 30) > 5000
    session.mute_input()
    assert await loudest(session, received, 30) < 100
    session.unmute_input()
    assert await loudest(session, received, 30) > 5000


@pytest.mark.asyncio
async def test_mute_before_the_first_audio(engine: FakeEngine, session: Session) -> None:
    received = next(
        r.track for r in engine.peers[-1].getReceivers() if r.track and r.track.kind == "audio"
    )
    session.mute_input()
    assert await loudest(session, received, 30) < 100


@pytest.mark.asyncio
async def test_audio_queued_before_the_mute_is_silenced() -> None:
    track = UserAudioInputTrack(SAMPLE_RATE, 1)
    track.add_audio_samples(TONE * 2, SAMPLE_RATE, 1)

    track.silence_buffer()

    frames = [await track.recv(), await track.recv()]
    assert not any(frame.to_ndarray().any() for frame in frames)
    assert [frame.pts for frame in frames] == [0, SAMPLES_PER_CHUNK]


@pytest.mark.asyncio
@pytest.mark.parametrize("wrap", [bytes, memoryview, lambda tone: np.frombuffer(tone, np.int16)])
async def test_muted_audio_keeps_its_length(session: Session, wrap: Any) -> None:
    streaming = session._streaming()
    session.mute_input()
    session.send_user_audio(b"", SAMPLE_RATE, 1)  # creates the track
    track = streaming._user_audio_input_track
    assert track is not None
    added = MagicMock()
    track.add_audio_samples = added  # type: ignore[method-assign]

    session.send_user_audio(wrap(TONE), SAMPLE_RATE, 1)

    added.assert_called_once_with(bytes(len(TONE)), SAMPLE_RATE, 1)
