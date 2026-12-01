"""Internal API client for Anam services."""

import logging
from typing import Any

import aiohttp

from ._version import __version__
from .errors import AnamError, AuthenticationError, ErrorCode, SessionError
from .types import ClientOptions, PersonaConfig, SessionInfo, SessionOptions

logger = logging.getLogger(__name__)

# Listed in clientMetadata.capabilities when this client can POST its first offer to the signalling URL
# (WHIP-style signalling). The engine offers it only to clients that declare it.
WHIP_SIGNALLING_CAPABILITY = "whip_signalling"

CLIENT_METADATA = {
    "client": "python-sdk",
    "version": __version__,
    "capabilities": [WHIP_SIGNALLING_CAPABILITY],
}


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
            AuthenticationError: If the API key is rejected (HTTP 401).
            SessionError: If session creation fails (HTTP 400-429).
            AnamError: For any other unexpected server response.
        """
        url = f"{self._api_url}/engine/session"
        authorization = self._session_token or self._api_key
        headers = {
            **(self._options.request_headers or {}),
            "Content-Type": "application/json",
            "Authorization": f"Bearer {authorization}",
        }
        body: dict[str, Any] = {"clientMetadata": CLIENT_METADATA}
        auth_mode = "session-token" if self._session_token else "direct API-key"

        if not self._session_token:
            if persona_config is None:
                raise SessionError("Persona configuration not found")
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

        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=headers, json=body) as response:
                data = await response.json()

                if response.status in (200, 201):
                    logger.info("Session started: %s", data.get("sessionId"))
                    logger.debug("Session response: %s", data)
                    return SessionInfo.from_api_response(data)

                error_cause = data.get("error", "")
                message = data.get("message", error_cause or "Unknown error")

                if response.status == 400:
                    raise SessionError(
                        f"Invalid request: {message}",
                        ErrorCode.VALIDATION_ERROR,
                        400,
                        details={"response": data},
                    )

                if response.status == 401:
                    raise AuthenticationError(
                        message or "Invalid API key",
                        details={"response": data},
                    )

                if response.status == 403:
                    raise SessionError(
                        f"Authentication failed: {message}",
                        ErrorCode.AUTHENTICATION_ERROR,
                        403,
                        details={"response": data},
                    )

                if response.status == 402:
                    raise SessionError(
                        "No active plan found. Please sign up at anam.ai",
                        ErrorCode.NO_PLAN_FOUND,
                        402,
                        details={"response": data},
                    )

                if response.status == 429:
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

                if response.status == 503:
                    raise SessionError(
                        "Service is busy, please try again later",
                        ErrorCode.SERVICE_BUSY,
                        503,
                        details={"response": data},
                    )

                raise AnamError(
                    f"Failed to start session: {message}",
                    ErrorCode.SERVER_ERROR,
                    response.status,
                    details={"response": data},
                )
