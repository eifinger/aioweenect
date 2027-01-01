"""Tests for `aioweenect.aioweenect`."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from aioweenect import AioWeenect, WeenectAuthError, WeenectConnectionError, WeenectError

API_HOST = "api.weenect.com"
TRACKER = "/v5/user/tracker/100000"


def load_json_fixture(filename: str) -> Any:
    """Load a fixture."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", filename)
    with open(path, encoding="utf-8") as fptr:
        return json.load(fptr)


def recorder(requests: list[dict[str, Any]], status: int = 204, body: Any = None) -> Callable[..., Awaitable[Any]]:
    """Build a handler that records the request and answers with status and body."""

    async def handler(request: web.Request) -> web.Response:
        requests.append(
            {
                "authorization": request.headers.get("Authorization"),
                "json": await request.json() if request.can_read_body else None,
            }
        )
        if body is None:
            return web.Response(status=status)
        return web.json_response(body, status=status)

    return handler


def add_login(aresponses: Any, requests: list[dict[str, Any]] | None = None) -> None:
    """Answer one login with the login fixture."""
    aresponses.add(
        API_HOST,
        "/v5/auth/login",
        "POST",
        recorder([] if requests is None else requests, 200, load_json_fixture("login_response.json")),
    )


@pytest.mark.asyncio
async def test_get_trackers(aresponses: Any) -> None:
    """Log in with e-mail and password, then return the tracker list as the API sends it."""
    logins: list[dict[str, Any]] = []
    reads: list[dict[str, Any]] = []
    add_login(aresponses, logins)
    aresponses.add(
        API_HOST, "/v5/user/trackers", "GET", recorder(reads, 200, load_json_fixture("get_trackers_response.json"))
    )
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user@example.invalid", password="password", session=session)
        trackers = await client.get_trackers()

    assert trackers == load_json_fixture("get_trackers_response.json")
    assert logins[0]["json"] == {"email": "user@example.invalid", "password": "password"}
    assert logins[0]["authorization"] is None
    assert reads[0]["authorization"] == "Bearer synthetic-access-token"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get_mode", "/mode", {"name": "smart"}),
        ("get_super_live", "/superlive", {"active": True, "duration": 60, "ttl": 34}),
    ],
)
async def test_tracker_reads(aresponses: Any, method: str, path: str, body: dict[str, Any]) -> None:
    """Return the status objects of a tracker."""
    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + path, "GET", response=body)
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        assert await getattr(client, method)("100000") == body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "kwargs", "path", "payload"),
    [
        ("refresh_location", {}, "/refresh", None),
        ("ring", {}, "/ring", {"duration": 1}),
        ("ring", {"duration": 10}, "/ring", {"duration": 10}),
        ("vibrate", {}, "/vibrate", {"vibration_duration": 1, "vibration_count": 1}),
        ("vibrate", {"count": 5}, "/vibrate", {"vibration_duration": 1, "vibration_count": 5}),
        ("blink_light", {}, "/light", {"duration": 1, "mode": "wink"}),
        ("activate_super_live", {}, "/superlive", {"duration": 60}),
        ("stop_super_live", {}, "/superlive/stop", None),
    ],
)
async def test_commands(
    aresponses: Any, command: str, kwargs: dict[str, Any], path: str, payload: dict[str, Any] | None
) -> None:
    """Send each command to its endpoint with the observed payload."""
    requests: list[dict[str, Any]] = []
    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + path, "POST", recorder(requests))
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        assert await getattr(client, command)("100000", **kwargs) is None

    assert requests == [{"authorization": "Bearer synthetic-access-token", "json": payload}]
    aresponses.assert_plan_strictly_followed()


@pytest.mark.asyncio
async def test_rejected_token_logs_in_again(aresponses: Any) -> None:
    """Log in again and repeat the request once when the API rejects the token."""
    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + "/ring", "POST", aresponses.Response(status=401))
    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + "/ring", "POST", aresponses.Response(status=204))
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        await client.ring("100000")

    aresponses.assert_plan_strictly_followed()


@pytest.mark.asyncio
async def test_rejected_fresh_token(aresponses: Any) -> None:
    """Raise WeenectAuthError when the API also rejects a fresh token."""
    for _ in range(2):
        add_login(aresponses)
        aresponses.add(API_HOST, "/v5/user/trackers", "GET", aresponses.Response(status=401))
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        with pytest.raises(WeenectAuthError):
            await client.get_trackers()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, WeenectAuthError),
        (401, WeenectAuthError),
        (403, WeenectAuthError),
        (429, WeenectConnectionError),
        (503, WeenectConnectionError),
    ],
)
async def test_login_errors(aresponses: Any, status: int, error: type[Exception]) -> None:
    """Tell rejected credentials apart from an unavailable API."""
    aresponses.add(API_HOST, "/v5/auth/login", "POST", aresponses.Response(status=status))
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="wrong", session=session)
        with pytest.raises(error):
            await client.login()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"),
    [(404, WeenectError), (500, WeenectConnectionError), (429, WeenectConnectionError)],
)
async def test_request_errors(aresponses: Any, status: int, error: type[Exception]) -> None:
    """Raise WeenectConnectionError only for errors that can go away when retried."""
    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + "/ring", "POST", aresponses.Response(status=status))
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        with pytest.raises(error) as raised:
            await client.ring("100000")
    assert isinstance(raised.value, WeenectConnectionError) == (error is WeenectConnectionError)


@pytest.mark.asyncio
async def test_timeout(aresponses: Any) -> None:
    """Raise WeenectConnectionError when the API does not answer in time."""

    async def slow(_request: web.Request) -> web.Response:
        await asyncio.sleep(1)
        return web.Response(status=204)

    add_login(aresponses)
    aresponses.add(API_HOST, TRACKER + "/ring", "POST", slow)
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session, request_timeout=0.1)
        with pytest.raises(WeenectConnectionError):
            await client.ring("100000")


@pytest.mark.asyncio
async def test_unexpected_tracker_response(aresponses: Any) -> None:
    """Reject a tracker response that is not a list, such as the v4 {"items": [...]}."""
    add_login(aresponses)
    aresponses.add(API_HOST, "/v5/user/trackers", "GET", response={"items": []})
    async with aiohttp.ClientSession() as session:
        client = AioWeenect(username="user", password="password", session=session)
        with pytest.raises(WeenectError):
            await client.get_trackers()
