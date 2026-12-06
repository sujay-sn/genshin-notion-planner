"""Web ingest sink client tests (src/gplanner/web/). Loopback only, no external network."""

from __future__ import annotations

import ast
import asyncio
import json
import re
import socket
from pathlib import Path
from typing import Any

import aiohttp
import aiohttp.web
import pytest

from gplanner.config import Settings
from gplanner.web import (
    IngestResult,
    WebIngestApi,
    WebIngestError,
    load_snapshot_file,
    push_snapshot,
    resolve_ingest_url,
    validate_snapshot_payload,
)


def _valid_snapshot() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": "2026-12-06T04:00:00+00:00",
        "server_day": "2026-12-06",
        "title": "Sun 6 Dec",
        "is_server_monday": False,
        "next_reset_utc": "2026-12-06T20:00:00+00:00",
        "local_tz": "America/New_York",
        "notes": None,
        "resin_plan": {"budget": {"total_available": 180}, "steps": [], "overworld_tasks": []},
        "meta": None,
        "teams": [],
        "characters": [],
        "materials": [],
        "warnings": [],
    }


def test_resolve_ingest_url_normalizes_origin_and_preserves_explicit_path() -> None:
    assert resolve_ingest_url("http://127.0.0.1:8787") == "http://127.0.0.1:8787/api/ingest"
    assert resolve_ingest_url(" http://127.0.0.1:8787/ ") == "http://127.0.0.1:8787/api/ingest"
    assert (
        resolve_ingest_url("https://genshin.example.invalid?source=cli")
        == "https://genshin.example.invalid/api/ingest?source=cli"
    )
    assert (
        resolve_ingest_url("https://genshin.example.invalid/api/ingest")
        == "https://genshin.example.invalid/api/ingest"
    )
    assert (
        resolve_ingest_url("https://genshin.example.invalid/custom/ingest")
        == "https://genshin.example.invalid/custom/ingest"
    )


@pytest.mark.parametrize(
    "bad_url",
    ["", "   ", "ftp://example.invalid/api/ingest", "https://", "not-a-url", "/api/ingest"],
)
def test_resolve_ingest_url_rejects_invalid_urls(bad_url: str) -> None:
    with pytest.raises(WebIngestError):
        resolve_ingest_url(bad_url)


def test_validate_snapshot_payload_checks_top_level_contract() -> None:
    payload = _valid_snapshot()
    assert validate_snapshot_payload(payload) is payload

    with pytest.raises(WebIngestError, match="JSON object"):
        validate_snapshot_payload([])

    for bad_version in (2, "1", True, None):
        mutated = _valid_snapshot()
        mutated["schema_version"] = bad_version
        with pytest.raises(WebIngestError, match="schema_version"):
            validate_snapshot_payload(mutated)

    for key in ("generated_at", "server_day", "title"):
        missing = _valid_snapshot()
        del missing[key]
        with pytest.raises(WebIngestError, match=key):
            validate_snapshot_payload(missing)

        blank = _valid_snapshot()
        blank[key] = "   "
        with pytest.raises(WebIngestError, match=key):
            validate_snapshot_payload(blank)

    no_plan = _valid_snapshot()
    del no_plan["resin_plan"]
    with pytest.raises(WebIngestError, match="resin_plan"):
        validate_snapshot_payload(no_plan)

    bad_plan = _valid_snapshot()
    bad_plan["resin_plan"] = []
    with pytest.raises(WebIngestError, match="resin_plan"):
        validate_snapshot_payload(bad_plan)

    for key in ("teams", "characters", "materials", "warnings"):
        bad_seq = _valid_snapshot()
        bad_seq[key] = "not-a-list"
        with pytest.raises(WebIngestError, match=key):
            validate_snapshot_payload(bad_seq)


def test_load_snapshot_file_reads_valid_and_rejects_invalid(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    with pytest.raises(WebIngestError, match="cannot read snapshot file"):
        load_snapshot_file(missing)

    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    with pytest.raises(WebIngestError, match="invalid JSON"):
        load_snapshot_file(broken)

    bad_shape = tmp_path / "list.json"
    bad_shape.write_text("[]", encoding="utf-8")
    with pytest.raises(WebIngestError, match="JSON object"):
        load_snapshot_file(bad_shape)

    valid = tmp_path / "snapshot.json"
    snap = _valid_snapshot()
    valid.write_text(json.dumps(snap), encoding="utf-8")
    assert load_snapshot_file(valid) == snap


def test_web_ingest_api_init_validation_and_repr_redaction() -> None:
    secret = "super-secret-ingest-token"
    api = WebIngestApi("http://127.0.0.1:8787", token=f" {secret} ")
    assert secret not in repr(api)
    assert "http://127.0.0.1:8787/api/ingest" in repr(api)

    with pytest.raises(WebIngestError, match="WEB_INGEST_TOKEN"):
        WebIngestApi("http://127.0.0.1:8787", token="   ")
    with pytest.raises(WebIngestError, match="max_retries"):
        WebIngestApi("http://127.0.0.1:8787", token=secret, max_retries=-1)
    with pytest.raises(WebIngestError, match="timeout_seconds"):
        WebIngestApi("http://127.0.0.1:8787", token=secret, timeout_seconds=0)


def test_web_ingest_api_loopback_success_retries_and_redaction() -> None:
    secret = "secret-bearer-token-xyz"
    seen_requests: list[tuple[dict[str, str], dict[str, Any]]] = []
    responses: list[tuple[int, str]] = []
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def handler(request: aiohttp.web.Request) -> aiohttp.web.Response:
        body = await request.json()
        seen_requests.append((dict(request.headers), body))
        status, text = responses.pop(0)
        return aiohttp.web.Response(status=status, text=text, content_type="application/json")

    async def exercise() -> None:
        app = aiohttp.web.Application()
        app.router.add_post("/api/ingest", handler)
        runner = aiohttp.web.AppRunner(app)
        await runner.setup()
        site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None
        port = site._server.sockets[0].getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        payload = _valid_snapshot()

        try:
            # 1. Transient 429 + 503 then 201 succeeds with exponential backoff.
            responses[:] = [
                (429, json.dumps({"error": "rate limited"})),
                (503, json.dumps({"message": "temporarily unavailable"})),
                (
                    201,
                    json.dumps(
                        {
                            "ok": True,
                            "snapshot_id": "snap-201",
                            "server_day": "2026-12-06",
                            "schema_version": 1,
                            "ingested_at": "2026-12-06T04:01:00Z",
                            "warnings": ["minor note"],
                        }
                    ),
                ),
            ]
            async with WebIngestApi(base_url, token=secret, sleep=fake_sleep) as api:
                res = await api.ingest_snapshot(payload)
            assert res == IngestResult(
                snapshot_id="snap-201",
                server_day="2026-12-06",
                schema_version=1,
                ingested_at="2026-12-06T04:01:00Z",
                warnings=("minor note",),
            )
            assert sleeps == [0.5, 1.0]
            headers, posted = seen_requests[-1]
            assert headers["Authorization"] == f"Bearer {secret}"
            assert headers["User-Agent"] == "gplanner/0.1"
            assert headers["Accept"] == "application/json"
            assert headers["Content-Type"] == "application/json"
            assert posted == payload

            # 2. 200 OK with minimal fields falls back cleanly.
            sleeps.clear()
            responses[:] = [(200, json.dumps({"snapshot_id": 42}))]
            async with WebIngestApi(base_url, token=secret, sleep=fake_sleep) as api:
                res_200 = await api.ingest_snapshot(payload)
            assert res_200 == IngestResult(
                snapshot_id="42",
                server_day="2026-12-06",
                schema_version=1,
                ingested_at=None,
                warnings=(),
            )
            assert sleeps == []

            # 3. Exhausting retries on 5xx raises WebIngestError with redacted secret & <=200 chars.
            sleeps.clear()
            long_msg = f"upstream {secret} failed: " + ("x" * 260)
            responses[:] = [
                (500, json.dumps({"error": long_msg})),
                (502, json.dumps({"error": long_msg})),
                (504, json.dumps({"error": long_msg})),
            ]
            async with WebIngestApi(base_url, token=secret, max_retries=2, sleep=fake_sleep) as api:
                with pytest.raises(WebIngestError) as exc_504:
                    await api.ingest_snapshot(payload)
            assert sleeps == [0.5, 1.0]
            err_msg = str(exc_504.value)
            assert "HTTP 504:" in err_msg
            assert secret not in err_msg
            assert "<redacted>" in err_msg
            detail = err_msg.split("HTTP 504: ", 1)[1]
            assert len(detail) == 200
            assert detail.endswith("...")

            # 4. Non-retryable client errors fail immediately with no sleep.
            for status in (400, 401, 403, 404, 413, 422):
                sleeps.clear()
                responses[:] = [(status, f"bad token {secret}")]
                async with WebIngestApi(
                    base_url, token=secret, max_retries=2, sleep=fake_sleep
                ) as api:
                    with pytest.raises(WebIngestError) as exc_client:
                        await api.ingest_snapshot(payload)
                assert sleeps == []
                assert f"HTTP {status}" in str(exc_client.value)
                assert secret not in str(exc_client.value)

            # 5. Invalid JSON or non-object JSON on 200 raises WebIngestError without leaking token.
            responses[:] = [(200, f"{{not-json {secret}"), (200, "[]")]
            async with WebIngestApi(base_url, token=secret, sleep=fake_sleep) as api:
                with pytest.raises(WebIngestError) as exc_json:
                    await api.ingest_snapshot(payload)
                assert secret not in str(exc_json.value)
                with pytest.raises(WebIngestError, match="not a JSON object"):
                    await api.ingest_snapshot(payload)
        finally:
            await runner.cleanup()

    asyncio.run(exercise())


def test_web_ingest_api_retries_transport_errors() -> None:
    secret = "transport-secret"
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    # Bind an unused loopback port and close it immediately so connect fails locally.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    async def exercise() -> None:
        async with WebIngestApi(
            f"http://127.0.0.1:{unused_port}",
            token=secret,
            timeout_seconds=1.0,
            max_retries=2,
            sleep=fake_sleep,
        ) as api:
            with pytest.raises(WebIngestError, match="web ingest:"):
                await api.ingest_snapshot(_valid_snapshot())

    asyncio.run(exercise())
    assert sleeps == [0.5, 1.0]


def test_push_snapshot_requires_settings_and_pushes_via_loopback() -> None:
    payload = _valid_snapshot()
    with pytest.raises(WebIngestError, match="WEB_INGEST_URL"):
        asyncio.run(push_snapshot(Settings.load({}), payload))

    with pytest.raises(WebIngestError, match="WEB_INGEST_TOKEN"):
        asyncio.run(
            push_snapshot(Settings.load({"WEB_INGEST_URL": "http://127.0.0.1:8787"}), payload)
        )

    async def handler(request: aiohttp.web.Request) -> aiohttp.web.Response:
        assert request.headers["Authorization"] == "Bearer push-secret"
        return aiohttp.web.json_response(
            {"snapshot_id": "snap-settings", "server_day": "2026-12-06", "schema_version": 1},
            status=201,
        )

    async def exercise() -> IngestResult:
        app = aiohttp.web.Application()
        app.router.add_post("/api/ingest", handler)
        runner = aiohttp.web.AppRunner(app)
        await runner.setup()
        site = aiohttp.web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None
        port = site._server.sockets[0].getsockname()[1]
        try:
            settings = Settings.load(
                {
                    "WEB_INGEST_URL": f"http://127.0.0.1:{port}",
                    "WEB_INGEST_TOKEN": "push-secret",
                }
            )
            return await push_snapshot(settings, payload)
        finally:
            await runner.cleanup()

    result = asyncio.run(exercise())
    assert result.snapshot_id == "snap-settings"
    assert result.server_day == "2026-12-06"


def test_planner_and_clock_purity_ast_scan() -> None:
    root = Path(__file__).resolve().parent.parent
    forbidden_everywhere = {
        "aiohttp",
        "requests",
        "httpx",
        "urllib",
        "socket",
        "os",
        "sys",
        "gplanner.web",
    }
    # classify.py uses pathlib/config.project_root for YAML loading and clock.py types Settings;
    # all other planner modules must not import pathlib or gplanner.config either.
    extra_forbidden_pure = {"pathlib", "gplanner.config"}

    targets = sorted((root / "src" / "gplanner" / "planner").rglob("*.py"))
    targets.append(root / "src" / "gplanner" / "clock.py")

    for path in targets:
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)

        for mod in imported:
            assert not any(
                mod == bad or mod.startswith(f"{bad}.") for bad in forbidden_everywhere
            ), f"{rel} imports forbidden module {mod}"
            if rel not in ("src/gplanner/planner/classify.py", "src/gplanner/clock.py"):
                assert not any(
                    mod == bad or mod.startswith(f"{bad}.") for bad in extra_forbidden_pure
                ), f"{rel} imports {mod}"


def test_demo_snapshot_validates_in_python_and_has_no_uids_or_secrets() -> None:
    root = Path(__file__).resolve().parent.parent
    demo_path = root / "web" / "src" / "data" / "demo-snapshot.json"
    raw_text = demo_path.read_text(encoding="utf-8")
    payload = load_snapshot_file(demo_path)
    assert payload["schema_version"] == 1
    assert validate_snapshot_payload(payload) is payload

    assert re.findall(r"\b\d{9,10}\b", raw_text) == []
    assert (
        re.findall(
            r"(ltoken|ltuid|ltmid|cookie_token|secret_|ntn_|ghp_|sk-|Bearer )",
            raw_text,
            re.IGNORECASE,
        )
        == []
    )
    assert re.findall(r"([A-Za-z]:\\|/Users/|/home/)", raw_text) == []


def test_resolve_ingest_url_and_payload_boundary_edge_cases() -> None:
    assert (
        resolve_ingest_url("https://genshin.example.invalid/proxy/ingest/")
        == "https://genshin.example.invalid/proxy/ingest/"
    )
    for bad in ("file:///etc/passwd", "ftp://example.invalid", "http://", "https://"):
        with pytest.raises(WebIngestError):
            resolve_ingest_url(bad)

    for bad_version in (1.0, False, 0, "1", True, None):
        mutated = _valid_snapshot()
        mutated["schema_version"] = bad_version
        with pytest.raises(WebIngestError, match="schema_version"):
            validate_snapshot_payload(mutated)

    for bad_plan in (None, "plan", 123, []):
        mutated = _valid_snapshot()
        mutated["resin_plan"] = bad_plan
        with pytest.raises(WebIngestError, match="resin_plan"):
            validate_snapshot_payload(mutated)

    for key in ("teams", "characters", "materials", "warnings"):
        for bad_seq in ({}, None, 42, "str"):
            mutated = _valid_snapshot()
            mutated[key] = bad_seq
            with pytest.raises(WebIngestError, match=key):
                validate_snapshot_payload(mutated)


def test_web_ingest_api_redacts_token_from_aiohttp_client_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "client-error-secret-token-999"

    async def exercise() -> None:
        async with WebIngestApi("http://127.0.0.1:8787", token=secret, max_retries=0) as api:
            assert api._session is not None

            def boom(*_args: Any, **_kwargs: Any) -> Any:
                raise aiohttp.ClientError(f"failed sending Authorization: Bearer {secret}")

            monkeypatch.setattr(api._session, "post", boom)
            with pytest.raises(WebIngestError) as exc_info:
                await api.ingest_snapshot(_valid_snapshot())
            assert secret not in str(exc_info.value)
            assert "<redacted>" in str(exc_info.value)

    asyncio.run(exercise())
