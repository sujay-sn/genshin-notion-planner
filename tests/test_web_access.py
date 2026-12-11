"""Cloudflare Access service-token headers on calls to the app. Loopback only."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
import aiohttp.web
import pytest

from gplanner.config import ConfigError, Settings
from gplanner.meta.client import MetaApi, MetaError
from gplanner.web import WebIngestError, fetch_settings, fetch_ticks, push_snapshot
from gplanner.web.access import ACCESS_REFUSED, access_headers

CLIENT_ID = "test-client.access"
CLIENT_SECRET = "test-client-secret-value"

SNAPSHOT: dict[str, Any] = {
    "schema_version": 1,
    "generated_at": "2026-12-11T00:00:00Z",
    "server_day": "2026-12-11",
    "title": "Test",
    "resin_plan": {},
    "teams": [],
    "characters": [],
    "materials": [],
    "warnings": [],
}


async def no_sleep(seconds: float) -> None:
    return None


class FakeApp:
    """A loopback app that records headers and answers as ok, an Access redirect, or a 403."""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.seen: list[dict[str, str]] = []
        self.login_hits = 0
        self.port = 0

    async def handle(self, request: aiohttp.web.Request) -> aiohttp.web.StreamResponse:
        self.seen.append(dict(request.headers))
        if self.mode == "redirect":
            raise aiohttp.web.HTTPFound(f"http://127.0.0.1:{self.port}/cdn-cgi/access/login")
        if self.mode == "forbidden":
            return aiohttp.web.Response(text="<html>Forbidden</html>", status=403)
        if request.path == "/api/ingest":
            return aiohttp.web.json_response(
                {"ok": True, "snapshot_id": "s1", "server_day": "2026-12-11", "schema_version": 1},
                status=201,
            )
        if request.path == "/api/ticks":
            return aiohttp.web.json_response({"day": "2026-12-11", "done": [], "read_only": False})
        if request.path == "/meta.json":
            return aiohttp.web.json_response({"version": "x"})
        return aiohttp.web.json_response(
            {"characters": [], "teams": [], "collections": [], "read_only": False}
        )

    async def login(self, request: aiohttp.web.Request) -> aiohttp.web.Response:
        self.login_hits += 1
        return aiohttp.web.Response(text="<html>Sign in</html>", content_type="text/html")


def run_against(mode: str, call: Callable[[Settings, FakeApp], Awaitable[Any]], **env: str) -> Any:
    async def exercise() -> Any:
        fake = FakeApp(mode)
        app = aiohttp.web.Application()
        app.router.add_get("/cdn-cgi/access/login", fake.login)
        app.router.add_route("*", "/{tail:.*}", fake.handle)
        runner = aiohttp.web.AppRunner(app)
        await runner.setup()
        site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None
        fake.port = site._server.sockets[0].getsockname()[1]
        settings = Settings.load(
            {
                "WEB_INGEST_URL": f"http://127.0.0.1:{fake.port}",
                "WEB_INGEST_TOKEN": "ingest-secret",
                "CF_ACCESS_CLIENT_ID": CLIENT_ID,
                "CF_ACCESS_CLIENT_SECRET": CLIENT_SECRET,
                **env,
            }
        )
        try:
            return fake, await call(settings, fake)
        finally:
            await runner.cleanup()

    return asyncio.run(exercise())


def sent_access(headers: dict[str, str]) -> tuple[str | None, str | None]:
    lower = {k.lower(): v for k, v in headers.items()}
    return lower.get("cf-access-client-id"), lower.get("cf-access-client-secret")


# Config


def test_the_service_token_needs_both_halves() -> None:
    with pytest.raises(ConfigError, match="set both or neither"):
        Settings.load({"CF_ACCESS_CLIENT_ID": CLIENT_ID})
    with pytest.raises(ConfigError, match="set both or neither"):
        Settings.load({"CF_ACCESS_CLIENT_SECRET": CLIENT_SECRET})
    settings = Settings.load(
        {"CF_ACCESS_CLIENT_ID": CLIENT_ID, "CF_ACCESS_CLIENT_SECRET": CLIENT_SECRET}
    )
    assert CLIENT_SECRET not in repr(settings)
    assert CLIENT_ID not in repr(settings)


def test_headers_go_only_to_the_app_host() -> None:
    settings = Settings.load(
        {
            "WEB_INGEST_URL": "https://genshin.example.com",
            "CF_ACCESS_CLIENT_ID": CLIENT_ID,
            "CF_ACCESS_CLIENT_SECRET": CLIENT_SECRET,
        }
    )
    expected = {"CF-Access-Client-Id": CLIENT_ID, "CF-Access-Client-Secret": CLIENT_SECRET}
    assert access_headers(settings) == expected
    assert access_headers(settings, "https://GENSHIN.example.com/api/meta.json") == expected
    assert access_headers(settings, "https://meta.example.org/meta.json") == {}
    assert access_headers(Settings.load({"WEB_INGEST_URL": "https://genshin.example.com"})) == {}
    no_app = Settings.load(
        {"CF_ACCESS_CLIENT_ID": CLIENT_ID, "CF_ACCESS_CLIENT_SECRET": CLIENT_SECRET}
    )
    assert access_headers(no_app, "https://genshin.example.com/api/meta.json") == {}


# Ingest


def test_ingest_sends_the_service_token() -> None:
    fake, result = run_against("ok", lambda s, f: push_snapshot(s, SNAPSHOT))
    assert result.snapshot_id == "s1"
    assert sent_access(fake.seen[0]) == (CLIENT_ID, CLIENT_SECRET)


def test_ingest_without_a_service_token_sends_no_access_headers() -> None:
    async def call(settings: Settings, fake: FakeApp) -> Any:
        plain = Settings.load({"WEB_INGEST_URL": settings.web_ingest_url, "WEB_INGEST_TOKEN": "t"})
        return await push_snapshot(plain, SNAPSHOT)

    fake, _ = run_against("ok", call)
    assert sent_access(fake.seen[0]) == (None, None)


@pytest.mark.parametrize("mode", ["redirect", "forbidden"])
def test_ingest_names_access_when_the_token_is_refused(mode: str) -> None:
    async def call(settings: Settings, fake: FakeApp) -> str:
        with pytest.raises(WebIngestError) as caught:
            await push_snapshot(settings, SNAPSHOT)
        return str(caught.value)

    fake, message = run_against(mode, call)
    assert ACCESS_REFUSED in message
    assert CLIENT_SECRET not in message
    assert len(fake.seen) == 1  # no retries
    assert fake.login_hits == 0  # the redirect was not followed


# Settings and ticks


@pytest.mark.parametrize("mode", ["redirect", "forbidden"])
def test_settings_and_ticks_name_access_when_refused(mode: str, tmp_path: Any) -> None:
    async def call(settings: Settings, fake: FakeApp) -> tuple[Any, Any]:
        result = await fetch_settings(settings, tmp_path, sleep=no_sleep)
        ticks = await fetch_ticks(settings, "2026-12-11", sleep=no_sleep)
        return result, ticks

    fake, (result, (done, warnings)) = run_against(mode, call)
    assert result.source == "none"
    assert ACCESS_REFUSED in result.warnings[0]
    assert done is None
    assert ACCESS_REFUSED in warnings[0]
    assert fake.login_hits == 0
    assert all(CLIENT_SECRET not in w for w in (*result.warnings, *warnings))


def test_settings_and_ticks_send_the_service_token(tmp_path: Any) -> None:
    async def call(settings: Settings, fake: FakeApp) -> Any:
        await fetch_settings(settings, tmp_path, sleep=no_sleep)
        return await fetch_ticks(settings, "2026-12-11", sleep=no_sleep)

    fake, (done, warnings) = run_against("ok", call)
    assert done == frozenset() and warnings == ()
    assert [sent_access(h) for h in fake.seen] == [(CLIENT_ID, CLIENT_SECRET)] * 2


# Meta


def test_meta_from_the_app_sends_the_token_and_names_access_when_refused() -> None:
    async def fetch(settings: Settings, fake: FakeApp) -> Any:
        url = f"http://127.0.0.1:{fake.port}/meta.json"
        async with MetaApi(url, access=access_headers(settings, url)) as api:
            return await api()

    fake, body = run_against("ok", fetch)
    assert body == {"version": "x"}
    assert sent_access(fake.seen[0]) == (CLIENT_ID, CLIENT_SECRET)

    async def refused(settings: Settings, fake: FakeApp) -> str:
        with pytest.raises(MetaError) as caught:
            await fetch(settings, fake)
        return str(caught.value)

    fake, message = run_against("redirect", refused)
    assert ACCESS_REFUSED in message
    assert fake.login_hits == 0
