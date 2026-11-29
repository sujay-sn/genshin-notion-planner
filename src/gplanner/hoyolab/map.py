"""Interactive map static data, cached by map version (DESIGN.md sections 4.2 and 8).

Four small public calls, no login. ``map/info`` gives ``map_version``, a hash
that changes when the map data does. The label tree, ``game_item`` and the
area names are fetched only when that hash is new, and kept as the raw
responses in ``.cache/map/<map_version>/``.

When the map can't be reached, or a response no longer has the expected
shape, the newest cached version is used instead, with a warning. With no
cache at all there's no map data, and materials just get no map links.

The shapes are in docs/endpoints.md.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp

from gplanner.config import project_root
from gplanner.models import MapData, MapLabel

BASE_URL = "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc/"
PARAMS = {"app_sn": "ys_obc", "lang": "en-us", "map_id": "2"}
HEADERS = {"origin": "https://act.hoyolab.com", "referer": "https://act.hoyolab.com/"}

ENDPOINTS = {
    "info": "v3/map/info",
    "label_tree": "v2/map/label/tree",
    "game_item": "v1/map/game_item",
    "areas": "v1/map/get_area_pageLabel",
}
# Everything except map/info, which is fetched on every run.
CACHED = ("label_tree", "game_item", "areas")

LOCAL_SPECIALTIES = "Local Specialties"
ENEMIES = "Enemies"

# map_version becomes a folder name, so it must be a plain hash.
_VERSION = re.compile(r"[0-9a-fA-F]{8,64}")

Fetch = Callable[[str], Awaitable[Mapping[str, Any]]]


class MapError(Exception):
    """A map call failed or returned something unexpected. Names the endpoint."""


@dataclass(frozen=True)
class MapResult:
    data: MapData | None
    # "fetched", "cached", "old cache", or None when there's no map data.
    source: str | None
    warnings: tuple[str, ...] = ()


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "map"


class MapApi:
    """Fetches one endpoint's ``data`` payload. Use as an async context manager."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> MapApi:
        self._session = aiohttp.ClientSession(timeout=self._timeout, headers=HEADERS)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._session is not None:
            await self._session.close()

    async def __call__(self, name: str) -> Mapping[str, Any]:
        assert self._session is not None, "use MapApi as an async context manager"
        endpoint = ENDPOINTS[name]
        try:
            async with self._session.get(BASE_URL + endpoint, params=PARAMS) as response:
                if response.status != 200:
                    raise MapError(f"{endpoint}: HTTP {response.status}")
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise MapError(f"{endpoint}: {type(exc).__name__}: {exc}") from None
        if not isinstance(body, dict) or body.get("retcode") != 0:
            retcode = body.get("retcode") if isinstance(body, dict) else None
            raise MapError(f"{endpoint}: retcode {retcode}")
        data = body.get("data")
        if not isinstance(data, dict):
            raise MapError(f"{endpoint}: response has no data")
        return data


# Parsing


def parse_version(info: Mapping[str, Any]) -> str:
    try:
        version = info["info"]["detail_v2"]["map_version"]
    except (KeyError, TypeError):
        raise MapError(f"{ENDPOINTS['info']}: no detail_v2.map_version in the response") from None
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise MapError(f"{ENDPOINTS['info']}: unexpected map_version {version!r}")
    return version.lower()


def _area_names(areas: Mapping[str, Any]) -> dict[int, str]:
    return {int(area["id"]): str(area["name"]) for area in areas["list"]}


def english_link(url: str) -> str:
    """A map share link with ``lang=en-us`` and no ``utm_*`` tracking parameters.

    Route links mostly come with ``lang=zh-cn`` (DESIGN.md question 5). Only the
    query is changed. The fragment, which holds the route's share ID, stays as it is.
    """
    parts = urlsplit(url)
    query = [
        ("lang", "en-us") if key == "lang" else (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.startswith("utm_")
    ]
    if not any(key == "lang" for key, _ in query):
        query.append(("lang", "en-us"))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _route_url(node: Mapping[str, Any]) -> str | None:
    for route in node.get("recommend_route_list") or ():
        url = route.get("url")
        if url:
            return english_link(str(url))
    return None


def _region(node: Mapping[str, Any], areas: Mapping[int, str]) -> str | None:
    # area_label_list holds nation IDs for the older regions and is empty for
    # newer ones. Only a single nation counts; several means "unknown".
    ids = {int(i) for i in node.get("area_label_list") or ()}
    if len(ids) == 1:
        return areas.get(ids.pop())
    return None


def parse_map_data(version: str, raw: Mapping[str, Mapping[str, Any]]) -> MapData:
    """Turn the cached raw responses into ``MapData``. Raises ``MapError`` on a shape change."""
    step = "areas"
    try:
        areas = _area_names(raw["areas"])

        step = "label_tree"
        labels: dict[int, MapLabel] = {}

        def walk(node: Mapping[str, Any], group: str) -> None:
            label_id = int(node["id"])
            labels[label_id] = MapLabel(
                id=label_id,
                name=str(node["name"]),
                group=group,
                item_id=int(node.get("item_id") or 0),
                point_count=int(node.get("point_count") or 0),
                route_url=_route_url(node),
                region=_region(node, areas),
            )
            for child in node.get("children") or ():
                walk(child, group)

        for top in raw["label_tree"]["tree"]:
            walk(top, str(top["name"]))

        step = "game_item"
        character_labels = {
            int(avatar["item_id"]): tuple(int(i) for i in avatar.get("labels") or ())
            for avatar in raw["game_item"]["avatar"]["list"]
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise MapError(
            f"{ENDPOINTS[step]}: response shape changed ({type(exc).__name__}: {exc})"
        ) from None
    if not labels:
        raise MapError(f"{ENDPOINTS['label_tree']}: the label tree is empty")
    return MapData(version=version, labels=labels, character_labels=character_labels)


# Cache


def _read_cached(folder: Path) -> MapData:
    raw = {}
    for name in CACHED:
        try:
            raw[name] = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MapError(f"cache {folder.name}/{name}.json unreadable: {exc}") from None
    return parse_map_data(folder.name, raw)


def _write_cache(cache_dir: Path, version: str, raw: Mapping[str, Any]) -> None:
    """Write the version's folder in one step, so a half-written cache never exists."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".partial-", dir=cache_dir))
    try:
        for name in CACHED:
            (staging / f"{name}.json").write_text(
                json.dumps(raw[name], ensure_ascii=False), encoding="utf-8"
            )
        target = cache_dir / version
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def cached_versions(cache_dir: Path) -> list[Path]:
    """Complete cached versions, newest first."""
    if not cache_dir.is_dir():
        return []
    folders = [
        folder
        for folder in cache_dir.iterdir()
        if folder.is_dir()
        and _VERSION.fullmatch(folder.name)
        and all((folder / f"{name}.json").is_file() for name in CACHED)
    ]
    return sorted(folders, key=lambda folder: folder.stat().st_mtime, reverse=True)


def _fallback(cache_dir: Path, problem: str, *, skip: str | None = None) -> MapResult:
    warnings = [problem]
    for folder in cached_versions(cache_dir):
        if folder.name == skip:
            continue
        try:
            data = _read_cached(folder)
        except MapError as exc:
            warnings.append(str(exc))
            continue
        warnings.append(f"Using map data from an older cache (version {folder.name}).")
        return MapResult(data, "old cache", tuple(warnings))
    warnings.append("No cached map data either, so materials get no map links this run.")
    return MapResult(None, None, tuple(warnings))


async def load_map(fetch: Fetch, cache_dir: Path) -> MapResult:
    """Map data for the current map version, fetched only when the version is new."""
    try:
        version = parse_version(await fetch("info"))
    except MapError as exc:
        return _fallback(cache_dir, f"Map: {exc}")

    folder = cache_dir / version
    if folder.is_dir():
        try:
            return MapResult(_read_cached(folder), "cached")
        except MapError:
            pass  # damaged or from an older parser: fetch it again

    try:
        raw = {name: await fetch(name) for name in CACHED}
        data = parse_map_data(version, raw)
    except MapError as exc:
        return _fallback(cache_dir, f"Map: {exc}", skip=version)
    _write_cache(cache_dir, version, raw)
    return MapResult(data, "fetched")


async def current_version(fetch: Fetch) -> str:
    """Just the live map version, for refresh-map --dry-run."""
    return parse_version(await fetch("info"))
