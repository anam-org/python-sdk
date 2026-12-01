"""SDP over HTTP: the first offer goes as an HTTP POST while the WebSocket opens (ENGINE-39)."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from aiohttp import web
from aiortc import RTCPeerConnection
from websockets.exceptions import InvalidStatus

from anam._api import CLIENT_METADATA
from anam._signalling import SignallingClient
from anam._streaming import StreamingClient
from anam.errors import SessionError
from anam.types import SessionInfo

from .fake_engine import FakeEngine, session_info_for, stays


class FakeHttpOfferEndpoint:
    """The engine's POST on the signalling URL, answered by aiortc like FakeEngine answers WebSocket offers."""

    def __init__(self, engine: FakeEngine) -> None:
        self.engine = engine
        # answer | refuse | slow (wait, then answer) | late (answer, then wait: a lost response) | bad_type | no_sdp
        # | not_json
        self.mode = "answer"
        self.offers: list[dict[str, Any]] = []
        self.url = ""
        self._runner: web.AppRunner | None = None

    async def __aenter__(self) -> "FakeHttpOfferEndpoint":
        app = web.Application()
        app.router.add_post("/ws", self._handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        self.url = f"http://127.0.0.1:{port}/ws"
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self._runner is not None
        await self._runner.cleanup()

    async def _handle(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.offers.append(body)
        if self.mode == "refuse":
            return web.json_response({"error": "sdp_over_http_disabled"}, status=409)
        if self.mode == "slow":
            await asyncio.sleep(1.0)
        if self.mode == "late":
            sdp = await self.engine._answer_with_aiortc(body["connectionDescription"])
            await asyncio.sleep(1.0)
            return web.json_response({"type": "answer", "sdp": sdp}, status=201)
        if self.mode == "bad_type":
            return web.json_response({"type": "offer", "sdp": "v=0"}, status=201)
        if self.mode == "no_sdp":
            return web.json_response({"type": "answer"}, status=201)
        if self.mode == "not_json":
            return web.Response(text="not json", status=201)
        sdp = await self.engine._answer_with_aiortc(body["connectionDescription"])
        return web.json_response({"type": "answer", "sdp": sdp}, status=201)


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[FakeEngine]:
    async with FakeEngine() as fake:
        fake.answer_offers = "aiortc"
        yield fake


@pytest_asyncio.fixture
async def http_offer(
    engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FakeHttpOfferEndpoint]:
    async with FakeHttpOfferEndpoint(engine) as endpoint:
        monkeypatch.setattr(SignallingClient, "http_url", lambda self: endpoint.url)
        yield endpoint


def ice_ufrag(sdp: str) -> str:
    return next(
        line.split(":", 1)[1] for line in sdp.splitlines() if line.startswith("a=ice-ufrag:")
    )


def test_client_metadata_declares_the_capability() -> None:
    assert "sdp_over_http" in CLIENT_METADATA["capabilities"]


def test_session_info_reads_sdp_over_http() -> None:
    base = {
        "sessionId": "s",
        "engineHost": "connect.example/t/x/v1/webrtc/engines/e",
        "engineProtocol": "https",
        "signallingEndpoint": "/t/x/v1/webrtc/engines/e/ws",
    }
    assert SessionInfo.from_api_response(
        {**base, "clientConfig": {"sdpOverHttp": True}}
    ).sdp_over_http
    assert not SessionInfo.from_api_response({**base, "clientConfig": {}}).sdp_over_http
    assert not SessionInfo.from_api_response(
        {**base, "clientConfig": {"sdpOverHttp": "yes"}}
    ).sdp_over_http


def test_http_url_keeps_a_plain_ws_url_on_http() -> None:
    info = SessionInfo(
        session_id="s2",
        engine_host="127.0.0.1:8080",
        engine_protocol="http",
        signalling_endpoint="/ws",
        heartbeat_interval_seconds=5,
        max_reconnection_attempts=5,
    )
    client = SignallingClient(session_info=info)
    assert client._construct_websocket_url() == "ws://127.0.0.1:8080/ws?session_id=s2"
    assert client.http_url() == "http://127.0.0.1:8080/ws?session_id=s2"


def test_http_url_is_the_signalling_url_with_an_http_scheme() -> None:
    info = SessionInfo(
        session_id="s1",
        engine_host="connect.example/t/x/v1/webrtc/engines/e",
        engine_protocol="https",
        signalling_endpoint="/t/x/v1/webrtc/engines/e/ws",
        heartbeat_interval_seconds=5,
        max_reconnection_attempts=5,
    )
    assert (
        SignallingClient(session_info=info).http_url()
        == "https://connect.example/t/x/v1/webrtc/engines/e/ws?session_id=s1"
    )


@pytest.mark.asyncio
async def test_accepted_offer_connects_without_a_websocket_offer(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint
) -> None:
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)

        assert len(http_offer.offers) == 1
        assert engine.received_actions("offer") == []
        assert sc.signalling_path == "http"
        posted = http_offer.offers[0]["connectionDescription"]["sdp"]
        # Posted from createOffer, before gathering: no candidates, but the final ICE credentials, so a resent
        # offer is recognised by the engine.
        assert "a=candidate:" not in posted
        assert pc.localDescription is not None
        assert ice_ufrag(posted) == ice_ufrag(pc.localDescription.sdp)
        # The WebSocket still opens, for control messages.
        await engine.wait_for(lambda: len(engine.connections) == 1)
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_refused_offer_goes_over_the_websocket(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint
) -> None:
    http_offer.mode = "refuse"
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)

        assert len(http_offer.offers) == 1
        offers = engine.received_actions("offer")
        assert len(offers) == 1
        sent = offers[0][1]["payload"]["connectionDescription"]["sdp"]
        assert ice_ufrag(sent) == ice_ufrag(http_offer.offers[0]["connectionDescription"]["sdp"])
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["bad_type", "no_sdp", "not_json"])
async def test_invalid_created_answer_falls_back_to_the_websocket(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint, mode: str
) -> None:
    http_offer.mode = mode
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)
        assert len(http_offer.offers) == 1, "the offer was POSTed first"
        assert len(engine.received_actions("offer")) == 1
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_unanswered_offer_falls_back_after_the_timeout(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    http_offer.mode = "slow"
    monkeypatch.setattr(StreamingClient, "HTTP_OFFER_TIMEOUT_SECONDS", 0.2)
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)
        assert len(engine.received_actions("offer")) == 1
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_lost_response_gets_the_same_answer_over_the_websocket(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The engine answered the POST, but the answer reaches the client only after its timeout.
    http_offer.mode = "late"
    monkeypatch.setattr(StreamingClient, "HTTP_OFFER_TIMEOUT_SECONDS", 0.2)
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)
        offers = engine.received_actions("offer")
        assert len(offers) == 1
        resent = offers[0][1]["payload"]["connectionDescription"]["sdp"]
        assert ice_ufrag(resent) == ice_ufrag(http_offer.offers[0]["connectionDescription"]["sdp"])
        assert len(engine.peers) == 1, "the resent offer is answered by the same engine peer"
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_failed_upgrade_while_gathering_releases_the_gathering(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    # aiortc leaks the gathering sockets when the peer connection closes mid-gathering, so teardown must let the
    # gathering finish first (review on #84).
    engine.refuse_new = True
    http_offer.mode = "slow"
    gathering_at_close: list[str] = []
    original_close = RTCPeerConnection.close

    async def recording_close(self: RTCPeerConnection) -> None:
        gathering_at_close.append(self.iceGatheringState)
        await original_close(self)

    original_set_local = RTCPeerConnection.setLocalDescription

    async def slow_gathering(self: RTCPeerConnection, description: Any) -> None:
        # Gathering that is still running when the upgrade fails, as with a slow TURN allocation.
        await asyncio.sleep(0.3)
        await original_set_local(self, description)

    monkeypatch.setattr(RTCPeerConnection, "close", recording_close)
    monkeypatch.setattr(RTCPeerConnection, "setLocalDescription", slow_gathering)
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True, max_reconnection_attempts=1))
    with pytest.raises(InvalidStatus):
        await sc.connect(timeout=5.0)
    await sc.close()

    assert sc._http_offer_task is not None and sc._http_offer_task.done()
    assert gathering_at_close == ["complete"]


@pytest.mark.asyncio
async def test_connection_established_waits_for_the_websocket(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint
) -> None:
    # The POST connects ICE while the upgrade is held; the upgrade then fails, so listeners must not hear
    # CONNECTION_ESTABLISHED (they would never hear CONNECTION_CLOSED).
    engine.hold_handshake = asyncio.Event()
    engine.refuse_new = True
    established: list[bool] = []

    async def on_established() -> None:
        established.append(True)

    sc = StreamingClient(
        session_info_for(engine, sdp_over_http=True, max_reconnection_attempts=1),
        on_connection_established=on_established,
    )
    connecting = asyncio.create_task(sc.connect(timeout=5.0))
    await engine.wait_for(lambda: sc._is_connected, timeout=5.0)
    await asyncio.sleep(0.05)
    assert established == []

    engine.hold_handshake.set()
    with pytest.raises(InvalidStatus):
        await asyncio.wait_for(connecting, 3.0)
    await sc.close()
    assert established == []


@pytest.mark.asyncio
async def test_session_without_sdp_over_http_never_posts(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint
) -> None:
    sc = StreamingClient(session_info_for(engine))
    try:
        await sc.connect(timeout=5.0)
        assert http_offer.offers == []
        assert len(engine.received_actions("offer")) == 1
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_close_while_the_offer_is_posted_stops_the_http_offer_task(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint
) -> None:
    http_offer.mode = "slow"
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    connecting = asyncio.create_task(sc.connect(timeout=5.0))
    await engine.wait_for(lambda: len(http_offer.offers) == 1)

    await sc.close()

    with pytest.raises(SessionError):
        await asyncio.wait_for(connecting, 3.0)
    assert sc._http_offer_task is not None
    await asyncio.wait_for(asyncio.gather(sc._http_offer_task, return_exceptions=True), 3.0)
    assert await stays(lambda: engine.received_actions("offer") == [], 0.3)


@pytest.mark.asyncio
async def test_relay_candidates_are_sent_after_an_accepted_answer() -> None:
    # The engine labels a TURN session only by matching a relay candidate; the POSTed offer had none and aiortc
    # does not trickle, so the relay candidates follow over the WebSocket (review on #84).
    sent: list[tuple[str, str | None, int | None]] = []

    class RecordingSignalling:
        async def send_ice_candidate(
            self, candidate: str, sdp_mid: str | None, sdp_mline_index: int | None
        ) -> None:
            sent.append((candidate, sdp_mid, sdp_mline_index))

    sdp = (
        "v=0\r\n"
        "m=video 9 UDP/TLS/RTP/SAVPF 96\r\n"
        "a=mid:0\r\n"
        "a=candidate:1 1 udp 2130706431 192.0.2.9 50000 typ host\r\n"
        "a=candidate:2 1 udp 16777215 198.51.100.7 60000 typ relay raddr 192.0.2.9 rport 50000\r\n"
        "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"
        "a=mid:1\r\n"
        "a=candidate:3 1 udp 16777215 198.51.100.7 60001 typ relay raddr 192.0.2.9 rport 50001\r\n"
    )
    info = SessionInfo(
        session_id="s",
        engine_host="engine.test",
        engine_protocol="https",
        signalling_endpoint="/ws",
        heartbeat_interval_seconds=5,
        max_reconnection_attempts=5,
    )
    await StreamingClient(info)._send_relay_candidates(RecordingSignalling(), sdp)  # type: ignore[arg-type]

    assert sent == [
        (
            "candidate:2 1 udp 16777215 198.51.100.7 60000 typ relay raddr 192.0.2.9 rport 50000",
            "0",
            0,
        ),
        (
            "candidate:3 1 udp 16777215 198.51.100.7 60001 typ relay raddr 192.0.2.9 rport 50001",
            "1",
            1,
        ),
    ]


@pytest.mark.asyncio
async def test_accepted_answer_sends_the_relay_candidates(
    engine: FakeEngine, http_offer: FakeHttpOfferEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent_from: list[str] = []

    async def record(self: StreamingClient, signalling: SignallingClient, sdp: str) -> None:
        sent_from.append(sdp)

    monkeypatch.setattr(StreamingClient, "_send_relay_candidates", record)
    sc = StreamingClient(session_info_for(engine, sdp_over_http=True))
    try:
        await sc.connect(timeout=5.0)
        assert sc.signalling_path == "http"
        assert len(sent_from) == 1 and "a=candidate:" in sent_from[0], (
            "sent from the gathered offer"
        )
    finally:
        await sc.close()
