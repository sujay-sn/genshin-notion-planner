"""Reading app settings (src/gplanner/web/settings.py). Loopback only, no external network."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp
import aiohttp.web
import pytest

from gplanner.config import Settings
from gplanner.models import CharacterSetting, MaterialCollection, TalentTargets, TeamSetting
from gplanner.web import (
    SettingsResult,
    WebIngestError,
    fetch_settings,
    fetch_ticks,
    parse_settings,
    resolve_settings_url,
    resolve_ticks_url,
)

BODY: dict[str, Any] = {
    "characters": [
        {
            "hoyo_id": 10000089,
            "manual_override": True,
            "building": True,
            "priority": 2,
            "target_level": 90,
            "target_normal": 6,
            "target_skill": 9,
            "target_burst": 9,
            "ascended_at_cap": False,
            "updated_at": "2026-12-09T10:00:00.000Z",
        },
        {
            "hoyo_id": 10000031,
            "manual_override": False,
            "building": False,
            "priority": None,
            "target_level": None,
            "target_normal": None,
            "target_skill": None,
            "target_burst": None,
            "ascended_at_cap": True,
            "updated_at": "2026-12-09T10:00:00.000Z",
        },
    ],
    "teams": [{"team_key": "aggravate-fischl", "manual_override": True, "active": False}],
    "collections": [{"item_key": "item:101238", "collected_at": "2026-12-08T12:00:00.000Z"}],
    "read_only": False,
}


async def no_sleep(seconds: float) -> None:
    return None


def serve(handler: Callable[[aiohttp.web.Request], Awaitable[aiohttp.web.StreamResponse]]):
    """Runs ``fetch_settings`` against a loopback app answering ``GET /api/settings``."""

    def run(cache_dir: Path, *, token: str | None = "read-secret") -> SettingsResult:
        async def exercise() -> SettingsResult:
            app = aiohttp.web.Application()
            app.router.add_get("/api/settings", handler)
            runner = aiohttp.web.AppRunner(app)
            await runner.setup()
            site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            assert site._server is not None
            port = site._server.sockets[0].getsockname()[1]
            env = {"WEB_INGEST_URL": f"http://127.0.0.1:{port}/api/ingest"}
            if token is not None:
                env["WEB_INGEST_TOKEN"] = token
            try:
                return await fetch_settings(Settings.load(env), cache_dir, sleep=no_sleep)
            finally:
                await runner.cleanup()

        return asyncio.run(exercise())

    return run


def test_resolve_settings_url_uses_the_ingest_host() -> None:
    assert resolve_settings_url("http://127.0.0.1:5173") == "http://127.0.0.1:5173/api/settings"
    assert (
        resolve_settings_url("https://genshin.example.invalid/api/ingest?x=1")
        == "https://genshin.example.invalid/api/settings"
    )
    with pytest.raises(WebIngestError):
        resolve_settings_url("ftp://example.invalid")


def test_parse_settings_reads_rows_and_skips_bad_ones() -> None:
    body = {
        **BODY,
        "characters": [
            *BODY["characters"],
            {"hoyo_id": "nope"},
            {"hoyo_id": 10000052, "manual_override": "yes", "priority": 500, "target_level": 2.5},
        ],
        "teams": [
            *BODY["teams"],
            {"team_key": "  "},
            {"team_key": "taser-neuv", "manual_override": True, "active": False, "satisfied": True},
        ],
        "collections": [*BODY["collections"], {"item_key": "item:1"}],
    }
    data, warnings = parse_settings(body)

    assert data.characters == (
        CharacterSetting(hoyo_id=10000031, ascended_at_cap=True),
        # A non-boolean flag reads as off and out-of-range numbers as blank.
        CharacterSetting(hoyo_id=10000052),
        CharacterSetting(
            hoyo_id=10000089,
            manual_override=True,
            building=True,
            priority=2,
            target_level=90,
            target_talents=TalentTargets(normal=6, skill=9, burst=9),
        ),
    )
    # A row without "satisfied" (an older app) reads as not satisfied.
    assert data.teams == (
        TeamSetting("aggravate-fischl", manual_override=True, active=False),
        TeamSetting("taser-neuv", manual_override=True, active=False, satisfied=True),
    )
    assert data.collections == (MaterialCollection("item:101238", "2026-12-08T12:00:00.000Z"),)
    assert len(warnings) == 3
    # No resin mode (an older app) plans balanced; a known one is kept; anything else warns.
    assert data.resin_mode == "balanced"
    assert parse_settings({**BODY, "resin_mode": "finish_first"})[0].resin_mode == "finish_first"
    odd, odd_warnings = parse_settings({**BODY, "resin_mode": "hoard"})
    assert odd.resin_mode == "balanced"
    assert any("resin mode" in w for w in odd_warnings)

    with pytest.raises(WebIngestError):
        parse_settings([])


def test_fetch_settings_sends_the_token_and_saves_a_copy(tmp_path: Path) -> None:
    seen: list[str | None] = []

    async def handler(request: aiohttp.web.Request) -> aiohttp.web.Response:
        seen.append(request.headers.get("Authorization"))
        return aiohttp.web.json_response(BODY)

    result = serve(handler)(tmp_path)
    assert seen == ["Bearer read-secret"]
    assert result.source == "fetched"
    assert result.warnings == ()
    assert [c.hoyo_id for c in result.data.characters] == [10000031, 10000089]

    saved = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert saved["settings"]["teams"] == BODY["teams"]
    assert "read-secret" not in (tmp_path / "latest.json").read_text(encoding="utf-8")


def test_fetch_settings_falls_back_to_the_saved_copy_then_to_auto_pilot(tmp_path: Path) -> None:
    calls = 0

    async def failing(request: aiohttp.web.Request) -> aiohttp.web.Response:
        nonlocal calls
        calls += 1
        return aiohttp.web.json_response({"error": "asleep"}, status=503)

    result = serve(failing)(tmp_path)
    assert calls == 3  # first try plus two retries
    assert result.source == "none"
    assert result.data.characters == ()
    assert "auto-pilot only" in result.warnings[0]

    async def good(request: aiohttp.web.Request) -> aiohttp.web.Response:
        return aiohttp.web.json_response(BODY)

    serve(good)(tmp_path)
    result = serve(failing)(tmp_path)
    assert result.source == "cached"
    assert "last saved copy" in result.warnings[0]
    assert len(result.data.characters) == 2


def test_fetch_settings_ignores_the_read_only_demo(tmp_path: Path) -> None:
    async def demo(request: aiohttp.web.Request) -> aiohttp.web.Response:
        return aiohttp.web.json_response({**BODY, "read_only": True})

    result = serve(demo)(tmp_path)
    assert result.source == "none"
    assert "read-only demo" in result.warnings[0]
    assert not (tmp_path / "latest.json").exists()


def test_fetch_settings_without_a_web_app_is_a_note_not_a_warning(tmp_path: Path) -> None:
    result = asyncio.run(fetch_settings(Settings.load({}), tmp_path))
    assert result.source == "none"
    assert result.warnings == ()
    assert result.notes


def test_fetch_settings_keeps_the_token_out_of_transport_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise aiohttp.ClientConnectionError("refused with token tok-123")

    monkeypatch.setattr(aiohttp.ClientSession, "get", boom)
    settings = Settings.load(
        {"WEB_INGEST_URL": "http://127.0.0.1:9", "WEB_INGEST_TOKEN": "tok-123"}
    )
    result = asyncio.run(fetch_settings(settings, tmp_path, sleep=no_sleep))
    assert result.source == "none"
    assert "tok-123" not in result.warnings[0]
    assert "<redacted>" in result.warnings[0]


def ticks_from(
    handler: Callable[[aiohttp.web.Request], Awaitable[aiohttp.web.StreamResponse]],
) -> tuple[frozenset[str] | None, tuple[str, ...]]:
    """Runs ``fetch_ticks`` against a loopback app answering ``GET /api/ticks``."""

    async def exercise() -> tuple[frozenset[str] | None, tuple[str, ...]]:
        app = aiohttp.web.Application()
        app.router.add_get("/api/ticks", handler)
        runner = aiohttp.web.AppRunner(app)
        await runner.setup()
        site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None
        port = site._server.sockets[0].getsockname()[1]
        env = {
            "WEB_INGEST_URL": f"http://127.0.0.1:{port}/api/ingest",
            "WEB_INGEST_TOKEN": "read-secret",
        }
        try:
            return await fetch_ticks(Settings.load(env), "2026-12-09", sleep=no_sleep)
        finally:
            await runner.cleanup()

    return asyncio.run(exercise())


def test_resolve_ticks_url_asks_for_one_day() -> None:
    assert (
        resolve_ticks_url("https://genshin.example.invalid/api/ingest", "2026-12-09")
        == "https://genshin.example.invalid/api/ticks?day=2026-12-09"
    )


def test_fetch_ticks_reads_the_days_ticks() -> None:
    seen: list[tuple[str | None, str | None]] = []

    async def handler(request: aiohttp.web.Request) -> aiohttp.web.Response:
        seen.append((request.query.get("day"), request.headers.get("Authorization")))
        done = ["pickup:item:100030", "run:Forsaken Rift — Freedom", 7]
        return aiohttp.web.json_response({"day": "2026-12-09", "done": done, "read_only": False})

    done, warnings = ticks_from(handler)
    assert seen == [("2026-12-09", "Bearer read-secret")]
    assert done == frozenset({"pickup:item:100030", "run:Forsaken Rift — Freedom"})
    assert warnings == ()


def test_fetch_ticks_that_cant_be_read_are_unknown_not_empty() -> None:
    async def demo(request: aiohttp.web.Request) -> aiohttp.web.Response:
        return aiohttp.web.json_response({"day": "2026-12-09", "done": [], "read_only": True})

    async def down(request: aiohttp.web.Request) -> aiohttp.web.Response:
        return aiohttp.web.json_response({"error": "asleep"}, status=503)

    for handler in (demo, down):
        done, (warning,) = ticks_from(handler)
        assert done is None
        assert "Left them as they are." in warning

    assert asyncio.run(fetch_ticks(Settings.load({}), "2026-12-09")) == (None, ())
