import asyncio

import pytest
from aiortc import RTCConfiguration, RTCPeerConnection

from anam._user_audio_input_track import UserAudioInputTrack


@pytest.mark.asyncio
async def test_listeners_can_be_added_and_removed() -> None:
    track = UserAudioInputTrack(16000, 1)
    ended: list[str] = []
    track.on("ended", lambda: ended.append("on"))
    track.once("ended", lambda: ended.append("once"))
    removed = track.on("ended", lambda: ended.append("removed"))
    track.remove_listener("ended", removed)

    track.stop()

    assert ended == ["on", "once"]


@pytest.mark.asyncio
async def test_peer_connection_closes_while_the_track_is_sending() -> None:
    # No ICE servers: the default STUN server only adds a wait.
    config = RTCConfiguration(iceServers=[])
    sender, receiver = RTCPeerConnection(config), RTCPeerConnection(config)
    track = UserAudioInputTrack(16000, 1)
    try:
        sender.addTrack(track)
        await sender.setLocalDescription(await sender.createOffer())
        await receiver.setRemoteDescription(sender.localDescription)
        await receiver.setLocalDescription(await receiver.createAnswer())
        await sender.setRemoteDescription(receiver.localDescription)
        async with asyncio.timeout(5):
            while sender.connectionState != "connected":
                await asyncio.sleep(0.01)
        track.add_audio_samples(bytes(track._bytes_per_chunk * 5), 16000, 1)
        await asyncio.sleep(0.1)
    finally:
        # The order StreamingClient tears down in: the track first, then the peer connection.
        track.close()
        try:
            await asyncio.wait_for(sender.close(), 5.0)
        finally:
            await receiver.close()


@pytest.mark.asyncio
async def test_recv_returns_the_samples_in_order() -> None:
    track = UserAudioInputTrack(16000, 1)
    first, second = b"\x01\x00" * 320, b"\x02\x00" * 320
    track.add_audio_samples(first + second, 16000, 1)

    frames = [await track.recv(), await track.recv()]

    assert [bytes(frame.planes[0])[:640] for frame in frames] == [first, second]
    assert [frame.pts for frame in frames] == [0, 320]
