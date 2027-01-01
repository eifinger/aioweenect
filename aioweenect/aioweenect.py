"""A module to query the weenect web api v5."""

from __future__ import annotations

import asyncio
import socket
from importlib import metadata
from typing import Any

import aiohttp

from .exceptions import WeenectAuthError, WeenectConnectionError, WeenectError

API_URL = "https://api.weenect.com/v5/"
LIB_VERSION = metadata.version(__package__)


class AioWeenect:
    """Main class for handling connections with weenect."""

    def __init__(
        self,
        *,
        username: str,
        password: str,
        session: aiohttp.ClientSession | None = None,
        request_timeout: float = 10,
        user_agent: str | None = None,
    ) -> None:
        """Initialize connection with weenect.

        Args:
            username: E-mail address of the weenect account.
            password: Password of the weenect account.
            session: Optional, shared, aiohttp client session.
            request_timeout: Max seconds to wait for a response from the API.
            user_agent: Defaults to AioWeenect/<version>.

        """
        self.username = username
        self.password = password
        self.request_timeout = request_timeout
        self.user_agent = user_agent or f"AioWeenect/{LIB_VERSION}"
        self._session = session
        self._close_session = False
        self._auth_token: str | None = None

    async def login(self) -> None:
        """Log into the weenect API and keep the bearer token.

        Raises:
            WeenectAuthError: The API rejected the credentials.
            WeenectConnectionError: The API could not be reached or failed.
            WeenectError: The API returned an unexpected response.

        """
        self._auth_token = None
        status, response = await self._send(
            "POST", "auth/login", {"email": self.username, "password": self.password}, token=None
        )
        if status in (400, 401, 403):
            raise WeenectAuthError(f"The weenect API rejected the login (HTTP {status}).")
        self._raise_for_status(status)
        if not isinstance(response, dict) or not isinstance(response.get("access_token"), str):
            raise WeenectError("The weenect API returned no access token.")
        self._auth_token = f"Bearer {response['access_token']}"

    async def request(self, method: str, path: str, json_data: dict[str, Any] | None = None) -> Any:
        """Make an authenticated request to the weenect API.

        Logs in when there is no token. When the API rejects the token, logs in
        again and repeats the request once: a 401 response means the API did
        not run the request.

        Args:
            method: HTTP method, such as GET or POST.
            path: Path relative to the API root, such as "user/trackers".
            json_data: Optional JSON body.

        Returns:
            The decoded JSON response, or None for an empty response.

        Raises:
            WeenectAuthError: The API rejected the credentials or a fresh token.
            WeenectConnectionError: The API could not be reached or failed.
            WeenectError: The API rejected the request.

        """
        if self._auth_token is None:
            await self.login()
        status, response = await self._send(method, path, json_data, self._auth_token)
        if status == 401:
            await self.login()
            status, response = await self._send(method, path, json_data, self._auth_token)
            if status == 401:
                raise WeenectAuthError("The weenect API rejected a fresh token.")
        self._raise_for_status(status)
        return response

    async def _send(
        self, method: str, path: str, json_data: dict[str, Any] | None, token: str | None
    ) -> tuple[int, Any]:
        """Send one request and return its status and decoded body."""
        if self._session is None:
            self._session = aiohttp.ClientSession()
            self._close_session = True
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if token is not None:
            headers["Authorization"] = token
        try:
            async with self._session.request(
                method,
                API_URL + path,
                json=json_data,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=self.request_timeout),
            ) as response:
                if response.status == 204 or "application/json" not in response.headers.get("Content-Type", ""):
                    return response.status, None
                return response.status, await response.json()
        # Python 3.9 and 3.10 raise asyncio.TimeoutError, which is not the builtin TimeoutError there.
        except asyncio.TimeoutError as exception:  # noqa: UP041
            raise WeenectConnectionError("Timeout occurred while connecting to the weenect API.") from exception
        except (aiohttp.ClientError, socket.gaierror, ValueError) as exception:
            raise WeenectConnectionError("Error occurred while communicating with the weenect API.") from exception

    @staticmethod
    def _raise_for_status(status: int) -> None:
        """Raise for a status that is not a success."""
        if status == 429 or status >= 500:
            raise WeenectConnectionError(f"The weenect API is unavailable (HTTP {status}).")
        if status >= 300:
            raise WeenectError(f"The weenect API rejected the request (HTTP {status}).")

    async def get_trackers(self) -> list[dict[str, Any]]:
        """Get all trackers of the account, as the API returns them.

        Each tracker holds, among others, "id", "name", "type", "features" and a
        "position" object or None.

        Returns:
            The list of trackers.

        """
        trackers = await self.request("GET", "user/trackers")
        if not isinstance(trackers, list):
            raise WeenectError("The weenect API returned no tracker list.")
        return trackers

    async def get_mode(self, tracker_id: str) -> dict[str, Any]:
        """Get the configured mode of a tracker, such as {"name": "smart"}."""
        return await self._get_object(f"user/tracker/{tracker_id}/mode")

    async def get_super_live(self, tracker_id: str) -> dict[str, Any]:
        """Get the super live status of a tracker: "active", "duration" and "ttl" in seconds."""
        return await self._get_object(f"user/tracker/{tracker_id}/superlive")

    async def _get_object(self, path: str) -> dict[str, Any]:
        """Get a JSON object."""
        response = await self.request("GET", path)
        if not isinstance(response, dict):
            raise WeenectError("The weenect API returned an unexpected response.")
        return response

    async def refresh_location(self, tracker_id: str) -> None:
        """Ask the tracker for a new position. Acceptance is not a new GPS fix."""
        await self.request("POST", f"user/tracker/{tracker_id}/refresh")

    async def ring(self, tracker_id: str, duration: int = 1) -> None:
        """Ring the tracker. The API does not document the unit of duration."""
        await self.request("POST", f"user/tracker/{tracker_id}/ring", {"duration": duration})

    async def vibrate(self, tracker_id: str, count: int = 1) -> None:
        """Make the tracker vibrate count times."""
        await self.request(
            "POST", f"user/tracker/{tracker_id}/vibrate", {"vibration_duration": 1, "vibration_count": count}
        )

    async def blink_light(self, tracker_id: str) -> None:
        """Make the light of the tracker blink for one minute."""
        await self.request("POST", f"user/tracker/{tracker_id}/light", {"duration": 1, "mode": "wink"})

    async def activate_super_live(self, tracker_id: str, duration: int = 60) -> None:
        """Start super live mode for duration seconds."""
        await self.request("POST", f"user/tracker/{tracker_id}/superlive", {"duration": duration})

    async def stop_super_live(self, tracker_id: str) -> None:
        """Stop super live mode."""
        await self.request("POST", f"user/tracker/{tracker_id}/superlive/stop")

    async def close(self) -> None:
        """Close the client session when this client created it."""
        if self._session and self._close_session:
            await self._session.close()

    async def __aenter__(self) -> AioWeenect:
        """Async enter."""
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        """Async exit."""
        await self.close()
