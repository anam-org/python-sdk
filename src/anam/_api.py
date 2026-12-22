"""Internal API client for Anam services."""

import asyncio
import json
import logging
from typing import Any, NoReturn

import aiohttp

from ._version import __version__
from .errors import AnamError, AuthenticationError, ConfigurationError, ErrorCode, SessionError
from .types import ClientOptions, PersonaConfig, SessionInfo, SessionOptions

logger = logging.getLogger(__name__)

# Listed in clientMetadata.capabilities when this client can POST its first offer to the signalling URL
# (SDP over HTTP). The engine offers it only to clients that declare it.
SDP_OVER_HTTP_CAPABILITY = "sdp_over_http"

# Bounds each REST call. aiohttp's default is 300 s, and callers such as Pipecat await stop_session()
# before they leave the Daily room.
REST_TIMEOUT_SECONDS = 30.0

CLIENT_METADATA = {
    "client": "python-sdk",
    "version": __version__,
    "capabilities": [SDP_OVER_HTTP_CAPABILITY],
}


def is_rest_only(session_options: SessionOptions) -> bool:
    """Whether the session talks to Anam over another channel, so this SDK only starts and stops it."""
    egress = session_options.egress
    return (
        egress is not None
        and egress.mode == "daily"
        and egress.daily is not None
        and egress.daily.protocol == "daily_app_message"
    )


class CoreApiClient:
    """Internal client for Anam REST API."""

    def __init__(
        self,
        api_key: str | None = None,
        options: ClientOptions | None = None,
        *,
        session_token: str | None = None,
    ):
        self._api_key = api_key
        self._session_token = session_token
        self._options = options or ClientOptions()
        self._base_url = self._options.api_base_url
        self._api_version = self._options.api_version

    @property
    def _api_url(self) -> str:
        """Get the full API URL."""
        return f"{self._base_url}/{self._api_version}"

    async def start_session(
        self,
        persona_config: PersonaConfig | None,
        session_options: SessionOptions,
    ) -> SessionInfo:
        """Start a new streaming session.

        Args:
            persona_config: The persona configuration for API-key auth.
            session_options: Additional session options.

        Returns:
            SessionInfo with connection details.

        Raises:
            ConfigurationError: If Zero Data Retention is combined with session replay.
            AuthenticationError: If the API key is rejected (HTTP 401).
            SessionError: If session creation fails (HTTP 400-429).
            AnamError: For any other unexpected server response.
        """
        url = f"{self._api_url}/engine/session"
        headers = self._headers()
        body: dict[str, Any] = {"clientMetadata": CLIENT_METADATA}
        auth_mode = "session-token" if self._session_token else "direct API-key"

        if not self._session_token:
            if persona_config is None:
                raise SessionError("Persona configuration not found")
            if persona_config.zero_data_retention and session_options.enable_session_replay:
                # The API rejects this pair, and session replay is on by default.
                raise ConfigurationError(
                    "zero_data_retention=True needs session replay off. "
                    "Pass SessionOptions(enable_session_replay=False)."
                )
            client_label = self._options.client_label or "python-sdk"
            body.update(
                {
                    "clientLabel": client_label,
                    "personaConfig": persona_config.to_dict(),
                    "sessionOptions": session_options.to_dict(),
                }
            )
            # Engine routing overrides (e.g. pin to a specific pod / devspace /
            # preview). Only sent when set; omitted entirely for production.
            if self._options.environment:
                body["environment"] = self._options.environment

        logger.debug("Starting session at %s (%s auth)", url, auth_mode)

        status, text = await _post(url, headers, body, "Failed to start session")
        if status not in (200, 201):
            _raise_for_error(status, _parse_error_body(text), "Failed to start session")

        data = _parse_json_object(text)
        if data is None:
            raise AnamError(
                "Failed to start session: the response is not a JSON object",
                ErrorCode.SERVER_ERROR,
                status,
                details={"response": text},
            )
        logger.info("Session started: %s", data.get("sessionId"))
        logger.debug("Session response: %s", data)
        return SessionInfo.from_api_response(data)

    async def stop_session(self, session_id: str) -> None:
        """Stop a running session.

        Args:
            session_id: ID of the session to stop.

        Raises:
            AuthenticationError: If the API key is rejected (HTTP 401).
            SessionError: If the request is rejected (HTTP 400-429).
            AnamError: For any other unexpected server response.
        """
        url = f"{self._api_url}/sessions/{session_id}/stop"
        logger.debug("Stopping session %s", session_id)

        # A successful stop may return an empty or stalled body; only read it on errors.
        status, text = await _post(
            url,
            self._headers(),
            None,
            "Failed to stop session",
            read_body_on_success=False,
        )
        if not _is_success(status):
            _raise_for_error(status, _parse_error_body(text), "Failed to stop session")
        logger.info("Session stopped: %s", session_id)

    def _headers(self) -> dict[str, str]:
        authorization = self._session_token or self._api_key
        return {
            **(self._options.request_headers or {}),
            "Content-Type": "application/json",
            "Authorization": f"Bearer {authorization}",
        }


async def _post(
    url: str,
    headers: dict[str, str],
    body: dict[str, Any] | None,
    failure: str,
    *,
    read_body_on_success: bool = True,
) -> tuple[int, str]:
    """POST to the Anam REST API and return the status and the raw body.

    When ``read_body_on_success`` is false, any 2xx response returns an empty body string
    without waiting for the response payload (used by ``stop_session``).

    Raises:
        AnamError: If the call does not finish within REST_TIMEOUT_SECONDS.
    """
    try:
        # asyncio.timeout, not aiohttp.ClientTimeout: aiohttp rounds deadlines of 5 s and more up to
        # the next whole second.
        async with asyncio.timeout(REST_TIMEOUT_SECONDS):
            async with aiohttp.ClientSession() as session:
                async with session.post(url, headers=headers, json=body) as response:
                    status = response.status
                    if _is_success(status) and not read_body_on_success:
                        return status, ""
                    return status, await response.text()
    except TimeoutError as exc:
        raise AnamError(
            f"{failure}: no response within {REST_TIMEOUT_SECONDS:g} s",
            ErrorCode.TIMEOUT_ERROR,
        ) from exc


def _is_success(status: int) -> bool:
    """Whether an HTTP status is a 2xx success."""
    return 200 <= status < 300


def _parse_json_object(text: str) -> dict[str, Any] | None:
    """Parse a JSON object, or return None when the body is not one."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _parse_error_body(text: str) -> dict[str, Any]:
    """Parse an error body, keeping a body that is not a JSON object (such as a gateway's HTML page)."""
    data = _parse_json_object(text)
    if data is not None:
        return data
    return {"body": text} if text else {}


def _raise_for_error(status: int, data: dict[str, Any], failure: str) -> NoReturn:
    """Map an error response from the Anam REST API to an SDK exception."""
    error_cause = data.get("error", "")
    message = data.get("message", error_cause or "Unknown error")

    if status == 400:
        raise SessionError(
            f"Invalid request: {message}",
            ErrorCode.VALIDATION_ERROR,
            400,
            details={"response": data},
        )

    if status == 401:
        raise AuthenticationError(
            message or "Invalid API key",
            details={"response": data},
        )

    if status == 402:
        raise SessionError(
            "No active plan found. Please sign up at anam.ai",
            ErrorCode.NO_PLAN_FOUND,
            402,
            details={"response": data},
        )

    if status == 403:
        raise SessionError(
            f"Authentication failed: {message}",
            ErrorCode.AUTHENTICATION_ERROR,
            403,
            details={"response": data},
        )

    if status == 429:
        if error_cause == "Concurrent session limit reached":
            raise SessionError(
                "Concurrent session limit reached",
                ErrorCode.CONCURRENT_SESSION_LIMIT,
                429,
                details={"response": data},
            )
        elif error_cause == "Spend cap reached":
            raise SessionError(
                "Spend cap reached",
                ErrorCode.SPEND_CAP_REACHED,
                429,
                details={"response": data},
            )
        else:
            raise SessionError(
                "Usage limit reached",
                ErrorCode.USAGE_LIMIT_REACHED,
                429,
                details={"response": data},
            )

    if status == 503:
        raise SessionError(
            "Service is busy, please try again later",
            ErrorCode.SERVICE_BUSY,
            503,
            details={"response": data},
        )

    raise AnamError(
        f"{failure}: {message}",
        ErrorCode.SERVER_ERROR,
        status,
        details={"response": data},
    )
