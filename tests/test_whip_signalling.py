"""WHIP-style signalling: the first offer goes as an HTTP POST while the WebSocket opens (ENGINE-39)."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from aiohttp import web

from anam._api import CLIENT_METADATA
from anam._signalling import SignallingClient
from anam._streaming import StreamingClient
from anam.errors import SessionError
from anam.types import SessionInfo

from .fake_engine import FakeEngine, session_info_for, stays


class FakeWhipEndpoint:
    """The engine's POST on the signalling URL, answered by aiortc like FakeEngine answers WebSocket offers."""

    def __init__(self, engine: FakeEngine) -> None:
        self.engine = engine
        self.mode = "answer"  # answer | refuse | slow
        self.offers: list[dict[str, Any]] = []
        self.url = ""
        self._runner: web.AppRunner | None = None

    async def __aenter__(self) -> "FakeWhipEndpoint":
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
            return web.json_response({"error": "whip_signalling_disabled"}, status=409)
        if self.mode == "slow":
            await asyncio.sleep(1.0)
        sdp = await self.engine._answer_with_aiortc(body["connectionDescription"])
        return web.json_response({"type": "answer", "sdp": sdp}, status=201)


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[FakeEngine]:
    async with FakeEngine() as fake:
        fake.answer_offers = "aiortc"
        yield fake


@pytest_asyncio.fixture
async def whip(
    engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FakeWhipEndpoint]:
    async with FakeWhipEndpoint(engine) as endpoint:
        monkeypatch.setattr(SignallingClient, "http_url", lambda self: endpoint.url)
        yield endpoint


def ice_ufrag(sdp: str) -> str:
    return next(
        line.split(":", 1)[1] for line in sdp.splitlines() if line.startswith("a=ice-ufrag:")
    )


def test_client_metadata_declares_the_capability() -> None:
    assert "whip_signalling" in CLIENT_METADATA["capabilities"]


def test_session_info_reads_whip_signalling() -> None:
    base = {
        "sessionId": "s",
        "engineHost": "connect.example/t/x/v1/webrtc/engines/e",
        "engineProtocol": "https",
        "signallingEndpoint": "/t/x/v1/webrtc/engines/e/ws",
    }
    assert SessionInfo.from_api_response(
        {**base, "clientConfig": {"whipSignalling": True}}
    ).whip_signalling
    assert not SessionInfo.from_api_response({**base, "clientConfig": {}}).whip_signalling
    assert not SessionInfo.from_api_response(
        {**base, "clientConfig": {"whipSignalling": "yes"}}
    ).whip_signalling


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
    engine: FakeEngine, whip: FakeWhipEndpoint
) -> None:
    sc = StreamingClient(session_info_for(engine, whip_signalling=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)

        assert len(whip.offers) == 1
        assert engine.received_actions("offer") == []
        assert sc.signalling_path == "whip"
        posted = whip.offers[0]["connectionDescription"]["sdp"]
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
    engine: FakeEngine, whip: FakeWhipEndpoint
) -> None:
    whip.mode = "refuse"
    sc = StreamingClient(session_info_for(engine, whip_signalling=True))
    try:
        await sc.connect(timeout=5.0)
        pc = sc._peer_connection
        assert pc is not None
        await engine.wait_for(lambda: pc.connectionState == "connected", timeout=5.0)

        assert len(whip.offers) == 1
        offers = engine.received_actions("offer")
        assert len(offers) == 1
        sent = offers[0][1]["payload"]["connectionDescription"]["sdp"]
        assert ice_ufrag(sent) == ice_ufrag(whip.offers[0]["connectionDescription"]["sdp"])
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_unanswered_offer_falls_back_after_the_timeout(
    engine: FakeEngine, whip: FakeWhipEndpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    whip.mode = "slow"
    monkeypatch.setattr(StreamingClient, "WHIP_OFFER_TIMEOUT_SECONDS", 0.2)
    sc = StreamingClient(session_info_for(engine, whip_signalling=True))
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
async def test_session_without_whip_signalling_never_posts(
    engine: FakeEngine, whip: FakeWhipEndpoint
) -> None:
    sc = StreamingClient(session_info_for(engine))
    try:
        await sc.connect(timeout=5.0)
        assert whip.offers == []
        assert len(engine.received_actions("offer")) == 1
        assert sc.signalling_path == "ws"
    finally:
        await sc.close()


@pytest.mark.asyncio
async def test_close_while_the_offer_is_posted_stops_the_whip_task(
    engine: FakeEngine, whip: FakeWhipEndpoint
) -> None:
    whip.mode = "slow"
    sc = StreamingClient(session_info_for(engine, whip_signalling=True))
    connecting = asyncio.create_task(sc.connect(timeout=5.0))
    await engine.wait_for(lambda: len(whip.offers) == 1)

    await sc.close()

    with pytest.raises(SessionError):
        await asyncio.wait_for(connecting, 3.0)
    assert sc._whip_task is not None
    await asyncio.wait_for(asyncio.gather(sc._whip_task, return_exceptions=True), 3.0)
    assert await stays(lambda: engine.received_actions("offer") == [], 0.3)
