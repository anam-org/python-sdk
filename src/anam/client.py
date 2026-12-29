"""Main Anam client for streaming AI avatar interactions."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import uuid
from collections.abc import AsyncIterator
from typing import Any, Awaitable, Callable, TypeVar

from av.audio.frame import AudioFrame
from av.video.frame import VideoFrame

from ._agent_audio_input_stream import AgentAudioInputStream
from ._api import CoreApiClient, is_rest_only
from ._streaming import StreamingClient
from ._talk_message_stream import TalkMessageStream
from .errors import ConfigurationError, SessionEndedError, SessionError
from .types import (
    AgentAudioInputConfig,
    AnamEvent,
    ClientOptions,
    Message,
    MessageDeliveryFailure,
    MessageRole,
    MessageStreamEvent,
    MessageUtterance,
    PersonaConfig,
    SessionInfo,
    SessionOptions,
)

logger = logging.getLogger(__name__)

# Type variable for event callbacks
T = TypeVar("T")
EventCallback = Callable[..., Awaitable[None]] | Callable[..., None]


class AnamClient:
    """Client for streaming interactions with Anam AI avatars.

    The AnamClient provides a simple interface for connecting to Anam's
    AI avatar streaming service. It handles session management, WebRTC
    connections (with callbacks), and provides async iterators for video/audio frames.

    Example:
        ```python
        from anam import AnamClient

        client = AnamClient(
            api_key="your-api-key",
            persona_id="your-persona-id",
        )

        async with client.connect() as session:
            # Consume video frames
            async for frame in session.video_frames():
                # Process video frame
                image = frame.to_ndarray(format="rgb24")

            # Consume audio frames
            async for frame in session.audio_frames():
                # Process audio frame
                samples = frame.to_ndarray()
        ```
    """

    def __init__(
        self,
        api_key: str | None = None,
        persona_id: str | None = None,
        persona_config: PersonaConfig | None = None,
        options: ClientOptions | None = None,
        *,
        session_token: str | None = None,
    ):
        """Initialize the Anam client.

        API-key authentication requires either `persona_id` for a simple setup
        or `persona_config` for full configuration control.

        Args:
            api_key: Your Anam API key.
            persona_id: ID of the persona to use (simple setup).
            persona_config: Full persona configuration (advanced setup).
            options: Additional client options.

        Raises:
            ConfigurationError: If configuration is invalid.

        Example:
            Simple setup:
            ```python
            client = AnamClient(
                api_key="your-api-key",
                persona_id="your-persona-id",
            )
            ```

            Advanced setup:
            ```python
            client = AnamClient(
                api_key="your-api-key",
                persona=PersonaConfig(
                    persona_id="your-persona-id",
                    system_prompt="You are a helpful assistant...",
                    voice_id="emma",
                ),
            )
            ```
        """
        if (
            api_key
            and "." in api_key
            and not session_token
            and not persona_id
            and not persona_config
        ):
            session_token = api_key
            api_key = None

        has_api_key = bool(api_key)
        has_session_token = bool(session_token)
        if has_api_key == has_session_token:
            raise ConfigurationError("Provide exactly one of api_key or session_token")

        if has_session_token:
            if persona_id or persona_config:
                raise ConfigurationError(
                    "session_token cannot be combined with persona_id or persona_config"
                )
        else:
            if not persona_id and not persona_config:
                raise ConfigurationError(
                    "Either persona_id or persona config must be provided with api_key"
                )
            if persona_id and persona_config:
                raise ConfigurationError("Provide either persona_id or persona config, not both")

        self._api_key = api_key
        self._session_token = session_token
        self._options = options or ClientOptions()

        # Create persona config
        self._persona_config: PersonaConfig | None
        if persona_config:
            self._persona_config = persona_config
        elif persona_id:
            self._persona_config = PersonaConfig(persona_id=persona_id)
        else:
            self._persona_config = None

        # Event callbacks
        self._event_callbacks: dict[AnamEvent, list[EventCallback]] = {
            event: [] for event in AnamEvent
        }

        # Internal state
        self._api_client: CoreApiClient | None = None
        self._session_info: SessionInfo | None = None
        self._streaming_client: StreamingClient | None = None
        self._is_streaming = False
        self._message_history: list[Message] = []

        self._session: Session | None = None
        self._session_generation = 0
        self._session_ready_emitted = False

    def on(self, event: AnamEvent) -> Callable[[T], T]:
        """Decorator to register an event handler.

        Args:
            event: The event type to listen for.

        Returns:
            Decorator function.

        Example:
            ```python
            @client.on(AnamEvent.CONNECTION_ESTABLISHED)
            async def handle_connection():
                print("Connected!")
            ```
        """

        def decorator(func: T) -> T:
            self._event_callbacks[event].append(func)  # type: ignore
            return func

        return decorator

    def add_listener(self, event: AnamEvent, callback: EventCallback) -> None:
        """Add an event listener.

        Args:
            event: The event type to listen for.
            callback: The callback function.
        """
        self._event_callbacks[event].append(callback)

    def remove_listener(self, event: AnamEvent, callback: EventCallback) -> None:
        """Remove an event listener.

        Args:
            event: The event type.
            callback: The callback to remove.
        """
        if callback in self._event_callbacks[event]:
            self._event_callbacks[event].remove(callback)

    async def _emit(self, event: AnamEvent, *args: Any, **kwargs: Any) -> None:
        """Emit an event to all registered callbacks."""
        for callback in list(self._event_callbacks[event]):
            try:
                result = callback(*args, **kwargs)
                if asyncio.iscoroutine(result):
                    await result
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise
                logger.error("Event callback for %s raised CancelledError", event.value)
            except Exception as e:
                logger.error("Error in event callback for %s: %s", event.value, e)

    async def start_session(
        self, session_options: SessionOptions = SessionOptions()
    ) -> SessionInfo:
        """Start a session over REST without opening signalling or WebRTC.

        Use this when there is a dedicated channel between the application and Anam.
        For example, with ``EgressDailyOptions(protocol="daily_app_message")``.
        Call :meth:`stop_session` with the returned ``session_id`` to end it.

        Returns:
            SessionInfo for the started session.

        Raises:
            ConfigurationError: If the client uses a session token, or the session does not
                use the Daily app-message protocol.
            SessionError: If session creation fails.
            AuthenticationError: If API key is invalid.
        """
        if self._session_token:
            # A session token carries the session options it was minted with, so the
            # options passed here could not be checked against what the session runs.
            raise ConfigurationError("start_session() requires an api_key, not a session_token.")
        if not is_rest_only(session_options):
            raise ConfigurationError(
                'start_session() requires EgressDailyOptions(protocol="daily_app_message"). '
                "Use connect() for a session this SDK streams."
            )
        api = CoreApiClient(
            api_key=self._api_key,
            session_token=self._session_token,
            options=self._options,
        )
        return await api.start_session(
            persona_config=self._persona_config,
            session_options=session_options,
        )

    async def stop_session(self, session_id: str) -> None:
        """Stop a session over REST.

        Use this to end a session started with :meth:`start_session`.

        Args:
            session_id: ID of the session to stop.

        Raises:
            SessionError: If the request is rejected.
            AuthenticationError: If API key is invalid.
        """
        api = CoreApiClient(
            api_key=self._api_key,
            session_token=self._session_token,
            options=self._options,
        )
        await api.stop_session(session_id)

    def connect(
        self, session_options: SessionOptions = SessionOptions()
    ) -> "_SessionContextManager":
        """Connect to Anam and start streaming.

        Returns:
            An async context manager that yields a Session. When the block exits, it calls
            Session.close(), which waits for the CONNECTION_CLOSED listeners. Thus a
            CONNECTION_CLOSED listener must not await a task that runs this block unless it
            cancels that task first.

        Raises:
            SessionError: If connection fails.
            AuthenticationError: If API key is invalid.

        Example:
            ```python
            async with client.connect() as session:
                await session.talk("Hello!")
                await asyncio.sleep(30)
            ```

            Or without context manager:
            ```python
            session = await client.connect_async()
            try:
                await session.talk("Hello!")
            finally:
                await session.close()
            ```
        """
        return _SessionContextManager(self, session_options)

    async def connect_async(self, session_options: SessionOptions = SessionOptions()) -> "Session":
        """Connect to Anam and start streaming (without context manager).

        Args:
            session_options: Session options (default: SessionOptions(enable_session_replay=True, video_quality="high")).

        Returns:
            A Session object for interacting with the avatar.

        Raises:
            ConfigurationError: If the session uses the Daily app-message protocol, which has
                no Anam connection. Use :meth:`start_session` for that session.

        Note:
            You must call session.close() when done.
        """
        if self.is_streaming:
            raise SessionError("Already connected. Call close() first.")
        if is_rest_only(session_options):
            raise ConfigurationError(
                "A Daily app-message session has no Anam connection. "
                "Use start_session() and stop_session() instead of connect()."
            )

        logger.info("Connecting to Anam...")
        self._session_generation += 1
        generation = self._session_generation
        self._session = None
        self._session_ready_emitted = False
        self._message_history = []

        # Create API client and start session
        self._api_client = CoreApiClient(
            api_key=self._api_key,
            session_token=self._session_token,
            options=self._options,
        )

        self._session_info = await self._api_client.start_session(
            persona_config=self._persona_config,
            session_options=session_options,
        )

        def for_this_session(
            handler: Callable[..., Awaitable[None]],
        ) -> Callable[..., Awaitable[None]]:
            async def call(*args: Any) -> None:
                if generation == self._session_generation:
                    await handler(*args)

            return call

        session: Session | None = None

        def torn_down() -> None:
            if generation == self._session_generation:
                self._is_streaming = False
            if session is not None:
                session._mark_closed()

        # The app holds an established session, so it gets that session's failure and
        # terminal events even after a newer session started. The client state belongs to
        # the newer session, so only the current generation changes it.
        async def delivery_failed(correlation_id: str) -> None:
            if generation == self._session_generation or session is not None:
                await self._handle_talk_stream_delivery_failed(correlation_id)

        closed_emitted = False

        async def connection_closed(code: str, reason: str | None) -> None:
            nonlocal closed_emitted
            if closed_emitted:
                return
            closed_emitted = True
            if generation == self._session_generation:
                await self._handle_connection_closed(code, reason)
            elif session is not None:
                await self._emit(AnamEvent.CONNECTION_CLOSED, code, reason)

        streaming_client = StreamingClient(
            session_info=self._session_info,
            on_message=for_this_session(self._handle_data_message),
            on_connection_established=for_this_session(self._handle_connection_established),
            on_connection_closed=connection_closed,
            on_session_ready=for_this_session(self._handle_session_ready),
            on_server_warning=for_this_session(self._handle_server_warning),
            on_talk_stream_interrupted=for_this_session(self._handle_talk_stream_interrupted),
            custom_ice_servers=self._options.ice_servers,
            on_talk_stream_delivery_failed=delivery_failed,
            on_torn_down=torn_down,
        )
        self._streaming_client = streaming_client

        try:
            await streaming_client.connect()
            if generation != self._session_generation:
                raise SessionError("Session was replaced during startup")
        except BaseException:
            if self._streaming_client is streaming_client:
                self._streaming_client = None
            await streaming_client.close()
            if generation == self._session_generation:
                self._session_info = None
            raise
        self._is_streaming = True

        session = Session(self, generation)
        self._session = session
        return session

    async def _handle_data_message(self, data: dict[str, Any]) -> None:
        """Handle data channel message."""
        generation = self._session_generation
        message_type = data.get("messageType", "")
        msg_data = data.get("data", {})

        if not isinstance(msg_data, dict):
            logger.debug("Ignoring data channel message with invalid payload: %s", message_type)
            return

        correlation_id = self._extract_correlation_id(msg_data)

        if message_type == "speechText":
            # Convert to MessageStreamEvent for incremental updates
            message_id = msg_data.get("message_id", "")
            role_str = msg_data.get("role", "assistant")
            content = msg_data.get("content", "")
            content_index = msg_data.get("content_index", 0)
            end_of_speech = msg_data.get("end_of_speech", False)
            interrupted = msg_data.get("interrupted", False)
            timestamp = msg_data.get("timestamp", "")
            utterance_id = self._extract_utterance_id(msg_data)

            # Create message ID similar to JS SDK: "{role}::{message_id}"
            stream_event_id = f"{role_str}::{message_id}"

            # Determine role
            if role_str.lower() == "user":
                role = MessageRole.USER
            elif role_str.lower() == "persona":
                role = MessageRole.ASSISTANT
            else:
                role = MessageRole.ASSISTANT

            # Emit incremental stream event
            stream_event = MessageStreamEvent(
                id=stream_event_id,
                content=content,
                role=role,
                content_index=content_index,
                end_of_speech=end_of_speech,
                interrupted=interrupted,
                correlation_id=correlation_id,
                utterance_id=utterance_id,
            )
            await self._emit(AnamEvent.MESSAGE_STREAM_EVENT_RECEIVED, stream_event)
            if generation != self._session_generation:
                return

            # Update message history
            self._process_message_stream_event(stream_event, timestamp)

            # Emit final message when speech ends (for backward compatibility)
            if end_of_speech:
                # Find the complete message in history
                complete_message = next(
                    (msg for msg in self._message_history if msg.id == stream_event_id),
                    None,
                )
                if complete_message:
                    await self._emit(AnamEvent.MESSAGE_RECEIVED, complete_message)
                    if generation != self._session_generation:
                        return
                    await self._emit(
                        AnamEvent.MESSAGE_HISTORY_UPDATED, self._message_history.copy()
                    )
        elif message_type == "userSpeechStarted":
            await self._emit(AnamEvent.USER_SPEECH_STARTED, correlation_id)
        elif message_type == "userSpeechEnded":
            await self._emit(AnamEvent.USER_SPEECH_ENDED, correlation_id)

    @staticmethod
    def _extract_correlation_id(data: dict[str, Any]) -> str | None:
        """Extract a turn correlation ID from backend event payloads."""
        correlation_id = data.get("user_action_correlation_id") or data.get("correlationId")
        return correlation_id if isinstance(correlation_id, str) else None

    @staticmethod
    def _extract_utterance_id(data: dict[str, Any]) -> str | None:
        """Extract a persona utterance id from backend event payloads."""
        utterance_id = data.get("utterance_id")
        return utterance_id if isinstance(utterance_id, str) and utterance_id else None

    @staticmethod
    def _append_utterance(
        utterances: list[MessageUtterance] | None, event: MessageStreamEvent
    ) -> list[MessageUtterance] | None:
        """Fold a persona chunk into the message's per-utterance breakdown.

        A joining space is prepended to each subsequent utterance so the turn-level content
        concatenates correctly; remove only that separator while preserving all other leading
        whitespace (including on the first utterance of a turn).
        """
        if not event.utterance_id:
            return utterances
        previous = utterances or []
        if previous and previous[-1].id == event.utterance_id:
            merged_last = MessageUtterance(
                id=previous[-1].id, content=previous[-1].content + event.content
            )
            return previous[:-1] + [merged_last]
        content = event.content[1:] if previous and event.content.startswith(" ") else event.content
        return previous + [MessageUtterance(id=event.utterance_id, content=content)]

    def _process_message_stream_event(self, event: MessageStreamEvent, timestamp: str) -> None:
        """Process a message stream event and update message history."""
        # Find existing message with same ID (for both user and persona messages)
        existing_index = next(
            (i for i, msg in enumerate(self._message_history) if msg.id == event.id),
            None,
        )

        if existing_index is not None:
            # Update existing message by appending new content
            existing = self._message_history[existing_index]
            utterances = (
                self._append_utterance(existing.utterances, event)
                if event.role == MessageRole.ASSISTANT
                else existing.utterances
            )
            self._message_history[existing_index] = Message(
                id=existing.id,
                role=existing.role,
                content=existing.content + event.content,
                timestamp=existing.timestamp or timestamp,
                interrupted=existing.interrupted or event.interrupted,
                utterances=utterances,
            )
        else:
            # Add new message (first chunk)
            utterances = (
                self._append_utterance(None, event) if event.role == MessageRole.ASSISTANT else None
            )
            new_message = Message(
                id=event.id,
                role=event.role,
                content=event.content,
                timestamp=timestamp,
                interrupted=event.interrupted,
                utterances=utterances,
            )
            self._message_history.append(new_message)

    async def _handle_connection_established(self) -> None:
        """Handle connection established."""
        logger.info("Connection established")
        await self._emit(AnamEvent.CONNECTION_ESTABLISHED)

    async def _handle_session_ready(self) -> None:
        """Handle session ready (signalling: ready to receive user audio or TTS)."""
        if self._session_ready_emitted:
            return
        self._session_ready_emitted = True
        await self._emit(AnamEvent.SESSION_READY)

    async def _handle_server_warning(self, payload: str) -> None:
        """Handle a signalling warning from the server."""
        await self._emit(AnamEvent.SERVER_WARNING, payload)

    async def _handle_talk_stream_interrupted(self, correlation_id: str) -> None:
        """Handle talk stream interrupted signal from server."""
        await self._emit(AnamEvent.TALK_STREAM_INTERRUPTED, correlation_id)

    async def _handle_talk_stream_delivery_failed(self, correlation_id: str) -> None:
        await self._emit(
            AnamEvent.MESSAGE_DELIVERY_FAILED,
            MessageDeliveryFailure("talk_stream", correlation_id),
        )

    async def _handle_connection_closed(self, code: str, reason: str | None) -> None:
        logger.debug("Connection closed: %s", code)
        self._is_streaming = False
        if self._session is not None:
            self._session._mark_closed()
        await self._emit(AnamEvent.CONNECTION_CLOSED, code, reason)

    def create_agent_audio_input_stream(
        self, config: AgentAudioInputConfig
    ) -> AgentAudioInputStream:
        """Create an agent audio input stream for sending PCM audio data.

        Args:
            config: Audio format configuration.

        Returns:
            AgentAudioInputStream instance.

        Raises:
            SessionError: If session is not started.
        """
        if not self._streaming_client:
            raise SessionError("Failed to create agent audio input stream: session is not started")
        return self._streaming_client.create_agent_audio_input_stream(config)

    async def close(self) -> None:
        """Close the connection and clean up resources.

        Waits for the teardown, then for the CONNECTION_CLOSED listeners. It does not wait
        for the listeners when it is called from a MESSAGE_DELIVERY_FAILED or
        CONNECTION_CLOSED listener, from a task that such a listener started, or from a
        task that is being cancelled. Thus a CONNECTION_CLOSED listener must not await
        another task that calls close() unless it cancels that task first:

            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        """
        streaming_client = self._streaming_client
        if streaming_client is None:
            return
        generation = self._session_generation
        try:
            await streaming_client.close()
        finally:
            if streaming_client.teardown_finished:
                if self._streaming_client is streaming_client:
                    self._streaming_client = None
                    self._is_streaming = False
                if generation == self._session_generation:
                    self._session_info = None
                    self._message_history.clear()
        logger.info("Client closed")

    @property
    def is_streaming(self) -> bool:
        """Check if currently streaming."""
        return self._is_streaming

    @property
    def session_id(self) -> str | None:
        """Get the current session ID."""
        return self._session_info.session_id if self._session_info else None

    @property
    def region(self) -> str | None:
        """Get the current session region.

        See https://docs.anam.ai for available regions; additional regions may be
        introduced over time. Treat unrecognized values as informational.
        """
        return self._session_info.region if self._session_info else None

    def get_message_history(self) -> list[Message]:
        """Get the current message history.

        Returns:
            A list of messages in the conversation history.
        """
        return self._message_history.copy()

    def set_persona_config(self, persona_config: PersonaConfig) -> None:
        """Set the persona configuration.

        Args:
            persona_config: The persona configuration to set.
        """
        self._persona_config = persona_config

    def get_persona_config(self) -> PersonaConfig | None:
        """Get the current persona configuration.

        Returns:
            The current persona configuration, or None if not set.
        """
        return self._persona_config


class _SessionContextManager:
    """Async context manager for AnamClient.connect()."""

    def __init__(self, client: AnamClient, session_options: SessionOptions):
        self._client = client
        self._session: Session | None = None
        self._session_options = session_options

    async def __aenter__(self) -> "Session":
        """Enter the context and connect."""
        self._session = await self._client.connect_async(self._session_options)
        return self._session

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Exit the context and close the session."""
        if self._session:
            await self._session.close()


class Session:
    """An active streaming session with an Anam avatar.

    Use this class to interact with the avatar: make it speak,
    send messages, or control the session.

    This class is returned by `AnamClient.connect()` and supports
    use as an async context manager.

    A Session belongs to the connect call that created it. After the client starts a
    newer session, the operations of this object raise SessionError, and session_id and
    region return None. close() and wait_until_closed() still work.
    """

    def __init__(self, client: AnamClient, generation: int | None = None):
        """Initialize the session.

        Args:
            client: The parent AnamClient.
            generation: The connect_async() call that created this session. None means
                the current one.
        """
        self._client = client
        self._generation = client._session_generation if generation is None else generation
        self._closed = False
        self._close_event = asyncio.Event()

    def _get_persona_config(self) -> PersonaConfig:
        if not self._client:
            raise SessionError("Client not found")
        if not self._client._persona_config:
            raise SessionError("Persona configuration not found")
        return self._client._persona_config

    def _mark_closed(self) -> None:
        self._closed = True
        self._close_event.set()

    async def talk(self, content: str) -> None:
        """Make the avatar speak the given text directly.

        This sends text directly to TTS, bypassing the LLM.
        Unsuitable for streaming text.
        Simpler, but higher latency than send_talk_stream().

        Args:
            content: The text for the avatar to speak.

        Raises:
            SessionError: If not connected.
        """
        streaming = self._streaming()
        logger.debug("Talk: %s", content[:50] + "..." if len(content) > 50 else content)
        await streaming.send_talk(content)

    async def send_message(self, content: str) -> None:
        """Send a text message as the user.

        This simulates user speech input via text.

        Args:
            content: The message text.

        Raises:
            SessionEndedError: If the data channel wait detects that session shutdown has started.
            SessionError: If not connected, the session was replaced, the data channel timed out,
                or the persona configuration is missing.
        """
        persona_config = None if self._client._session_token else self._get_persona_config()
        if (
            persona_config
            and persona_config.persona_id is None
            and (persona_config.llm_id == "CUSTOMER_CLIENT_V1" or persona_config.llm_id is None)
        ):
            logger.warning(
                "Persona ID and LLM ID are not set, messages will not be processed by the backend."
            )

        streaming = await self._ensure_data_channel_open()
        streaming.send_user_message(content)

    async def interrupt(self) -> None:
        """Interrupt the avatar if it's speaking.

        Raises:
            SessionEndedError: If the data channel wait detects that session shutdown has started.
            SessionError: If not connected, the session was replaced, or the data channel timed out.
        """
        streaming = await self._ensure_data_channel_open()
        streaming.send_interrupt()

    async def send_director_note_cue(
        self,
        tag: str,
        *,
        at_seconds: float | None = None,
        in_seconds: float | None = None,
    ) -> None:
        """Send a director-note cue over the active session data channel.

        Args:
            tag: Director-note cue tag (for example ``"playful"``).
            at_seconds: Optional turn-relative cue time in seconds.
            in_seconds: Optional delay relative to receipt time in seconds.

        Raises:
            SessionEndedError: If the data channel wait detects that session shutdown has started.
            SessionError: If not connected, the session was replaced, the data channel is unavailable,
                or send fails.
            ValueError: If a provided timing value is not finite.
        """
        for field_name, value in (("at_seconds", at_seconds), ("in_seconds", in_seconds)):
            if value is not None and not math.isfinite(value):
                raise ValueError(f"{field_name} must be a finite number")

        payload: dict[str, Any] = {
            "message_type": "director_note_cue",
            "cue": {"tag": tag},
        }

        if at_seconds is not None:
            payload["at_seconds"] = at_seconds

        if in_seconds is not None:
            payload["in_seconds"] = in_seconds

        streaming = await self._ensure_data_channel_open()
        if not streaming.send_data_message(json.dumps(payload)):
            raise SessionError("Failed to send director note cue over data channel")

    async def _ensure_data_channel_open(self) -> StreamingClient:
        """Return the streaming client once the data channel is ready."""
        streaming = self._streaming()
        if not getattr(streaming, "_data_channel_open", False):
            logger.debug("Waiting for data channel to open...")
            if not await streaming.wait_for_data_channel(timeout=10.0):
                if streaming.is_ending:
                    raise SessionEndedError("Session has ended")
                raise SessionError("Data channel did not open in time")
            self._require_current()
        return streaming

    def _require_current(self) -> None:
        if not self._is_current():
            raise SessionError("Session has ended: the client started a newer session")

    def _streaming(self) -> StreamingClient:
        self._require_current()
        streaming = self._client._streaming_client
        if streaming is None:
            raise SessionError("Not connected")
        return streaming

    def create_talk_stream(self, correlation_id: str | None = None) -> TalkMessageStream:
        """Create a talk message stream for sending text chunks to TTS.

        The stream manages correlation_id internally so you don't need to track it
        across chunks. Use this for streaming LLM output or for speech before and
        after a short tool call. Set utterance_id on the first chunk of an utterance,
        then omit it on continuation chunks. A new utterance_id queues the next
        utterance after the current one while keeping both in the same speech sequence.
        The server closes the stream after 15 seconds without a chunk containing text;
        empty chunks do not reset that timeout, so use a new stream for longer tool
        calls. All chunks in a stream share one correlation_id for interruption handling.
        Cara-3 avatars silently ignore utterance IDs. Speech still plays, but the IDs do
        not create utterance boundaries or appear on persona message events.

        Args:
            correlation_id: Optional ID. If not provided, a UUID is generated.

        Returns:
            TalkMessageStream with send() and end() methods.

        Raises:
            SessionError: If not connected.

        Example:
            ```python
            stream = session.create_talk_stream()
            for i, chunk in enumerate(llm_chunks):
                await stream.send(chunk, end_of_speech=(i == len(llm_chunks) - 1))
            ```
        """
        signalling_client = self._streaming()._signalling_client
        if not signalling_client:
            raise SessionError("Signalling client not initialized")

        if correlation_id is None or correlation_id.strip() == "":
            correlation_id = str(uuid.uuid4())

        stream = TalkMessageStream(
            correlation_id=correlation_id,
            signalling_client=signalling_client,
            client=self._client,
        )
        return stream

    async def send_talk_stream(self, content: str, utterance_id: str | None = None) -> None:
        """Send a single text message directly to TTS via WebSocket signalling.

        Convenience method for one-off messages. Sends text directly to TTS,
        bypassing the LLM. For streaming multiple chunks, use create_talk_stream()
        instead to manage the stream.

        Args:
            content: The text for the avatar to speak.
            utterance_id: Optional canonical UUID v4 string identifying the utterance. It
                is returned on persona message stream events so callers can correlate spoken
                output. Omitted from the wire message when None. Cara-3 avatars silently
                ignore this value and do not return it.

        Raises:
            SessionError: If not connected.
            ValueError: If utterance_id is not a canonical UUID v4 string.
        """
        stream = self.create_talk_stream()
        await stream.send(content, end_of_speech=True, utterance_id=utterance_id)

    def create_agent_audio_input_stream(
        self, config: AgentAudioInputConfig
    ) -> AgentAudioInputStream:
        """Create an agent audio input stream for sending PCM audio data.

        Args:
            config: Audio format configuration.

        Returns:
            AgentAudioInputStream instance.

        Raises:
            SessionError: If not connected.
        """
        return self._streaming().create_agent_audio_input_stream(config)

    def send_user_audio(
        self,
        audio_bytes: bytes,
        sample_rate: int,
        num_channels: int,
    ) -> None:
        """Send raw user audio samples to Anam for processing.

        This method accepts 16-bit PCM samples and adds them to the audio buffer
        for transmission via WebRTC. The audio track is created lazily when first
        audio arrives. Audio is only added to the buffer after the connection is
        established, to avoid accumulating stale audio.

        Args:
            audio_bytes: Raw audio data (16-bit PCM).
            sample_rate: Sample rate of the input audio (Hz).
            num_channels: Number of channels in the input audio (1=mono, 2=stereo).

        Raises:
            SessionError: If not connected.
        """
        self._streaming().send_user_audio(
            audio_bytes=audio_bytes,
            sample_rate=sample_rate,
            num_channels=num_channels,
        )

    def video_frames(self) -> AsyncIterator[VideoFrame]:
        """Get video frames as an async iterator.

        Yields:
            VideoFrame: PyAV VideoFrame objects from the WebRTC stream.

        Raises:
            SessionError: If not connected.

        Example:
            ```python
            async for frame in session.video_frames():
                # Process video frame
                image = frame.to_ndarray(format="rgb24")
            ```
        """
        return self._streaming().video_frames()

    def audio_frames(self) -> AsyncIterator[AudioFrame]:
        """Get audio frames as an async iterator.

        Yields:
            AudioFrame: PyAV AudioFrame objects from the WebRTC stream.
            Audio frames are decoded PCM: 16-bit, 48kHz, stereo samples.

        Raises:
            SessionError: If not connected.

        Example:
            ```python
            async for frame in session.audio_frames():
                # Process audio frame
                samples = frame.to_ndarray()
            ```
        """
        return self._streaming().audio_frames()

    def mute_input(self) -> None:
        """Stop sending the user's audio to Anam.

        Until unmute_input(), each send_user_audio() call sends silence of the same length.
        Audio that is queued but not sent yet is silenced too. You can call this before the
        first send_user_audio(). A new session starts unmuted. It does not affect
        create_agent_audio_input_stream().

        Raises:
            SessionError: If not connected.
        """
        self._streaming().set_input_muted(True)
        logger.debug("Muted input audio")

    def unmute_input(self) -> None:
        """Send the user's audio to Anam again after mute_input().

        Audio that was passed to send_user_audio() while muted is not sent.

        Raises:
            SessionError: If not connected.
        """
        self._streaming().set_input_muted(False)
        logger.debug("Unmuted input audio")

    async def wait_until_closed(self) -> None:
        """Wait until the session is closed.

        This is useful for keeping the session alive until
        the server closes it or an error occurs. It returns when the session has ended.
        The MESSAGE_DELIVERY_FAILED and CONNECTION_CLOSED listeners of the session can
        still be running then.
        """
        await self._close_event.wait()

    async def close(self) -> None:
        """Close the session.

        Waits like AnamClient.close(), including for the CONNECTION_CLOSED listeners, so
        a CONNECTION_CLOSED listener must not await another task that calls this method
        unless it cancels that task first. When the client has started a newer session,
        only this session is marked closed.
        """
        self._mark_closed()
        if self._is_current():
            await self._client.close()

    def _is_current(self) -> bool:
        return self._generation == self._client._session_generation

    @property
    def is_active(self) -> bool:
        """Check if the session is still active."""
        return not self._closed and self._is_current() and self._client.is_streaming

    @property
    def session_id(self) -> str | None:
        """Get the session ID. None when the client has started a newer session."""
        return self._client.session_id if self._is_current() else None

    @property
    def region(self) -> str | None:
        """Get the session region.

        See https://docs.anam.ai for available regions; additional regions may be
        introduced over time. Treat unrecognized values as informational. None when the
        client has started a newer session.
        """
        return self._client.region if self._is_current() else None

    async def __aenter__(self) -> Session:
        """Enter async context."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Exit async context and close session."""
        await self.close()
