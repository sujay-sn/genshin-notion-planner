"""Project Amber (gi.yatta.moe) static data, cached by game version (DESIGN.md section 4.4).

Six small public calls, no login. ``static/version`` gives ``vh``, a version
tag that changes when the game data updates. Avatars, weapons, artifact sets,
daily domains, and namecards are fetched only when that version is new, and kept
as the raw responses in ``.cache/ambr/<version>/``.

When Project Amber can't be reached, or a response no longer has the expected
shape, the newest cached version is used instead, with a warning.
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

import aiohttp

from gplanner.config import project_root
from gplanner.models import (
    AmbrArtifactSet,
    AmbrAvatar,
    AmbrData,
    AmbrDomain,
    AmbrWeapon,
)

BASE_URL = "https://gi.yatta.moe/api/v2/"
ASSET_BASE = "https://gi.yatta.moe/assets/UI/"
HEADERS = {"User-Agent": "gplanner/0.1"}

ENDPOINTS = {
    "version": "static/version",
    "avatar": "en/avatar",
    "weapon": "en/weapon",
    "reliquary": "en/reliquary",
    "daily_dungeon": "en/dailyDungeon",
    "namecard": "en/namecard",
}
CACHED = ("avatar", "weapon", "reliquary", "daily_dungeon", "namecard")

CITY_REGIONS: dict[int, str] = {
    1: "Mondstadt",
    2: "Liyue",
    3: "Inazuma",
    4: "Sumeru",
    5: "Fontaine",
    6: "Natlan",
    7: "Nod-Krai",
    8: "Snezhnaya",
}
_REGION_MAP: dict[str, str] = {
    "MONDSTADT": "Mondstadt",
    "LIYUE": "Liyue",
    "INAZUMA": "Inazuma",
    "SUMERU": "Sumeru",
    "FONTAINE": "Fontaine",
    "NATLAN": "Natlan",
    "NODKRAI": "Nod-Krai",
    "NOD_KRAI": "Nod-Krai",
    "SNEZHNAYA": "Snezhnaya",
}
_ELEMENT_MAP: dict[str, str] = {
    "Fire": "Pyro",
    "Water": "Hydro",
    "Wind": "Anemo",
    "Electric": "Electro",
    "Grass": "Dendro",
    "Ice": "Cryo",
    "Rock": "Geo",
}
_WEAPON_MAP: dict[str, str] = {
    "WEAPON_SWORD_ONE_HAND": "Sword",
    "WEAPON_CLAYMORE": "Claymore",
    "WEAPON_POLE": "Polearm",
    "WEAPON_CATALYST": "Catalyst",
    "WEAPON_BOW": "Bow",
}

DAY_NAMES: dict[str, str] = {
    "monday": "Mon",
    "tuesday": "Tue",
    "wednesday": "Wed",
    "thursday": "Thu",
    "friday": "Fri",
    "saturday": "Sat",
    "sunday": "Sun",
}
DAYS_ORDER: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
IGNORED_DUNGEON_REWARDS: frozenset[int] = frozenset({102, 105, 202})

_VERSION = re.compile(r"[0-9A-Za-z._-]{2,64}")

Fetch = Callable[[str], Awaitable[Mapping[str, Any]]]


class AmbrError(Exception):
    """A Project Amber call failed or returned something unexpected. Names the endpoint."""


@dataclass(frozen=True)
class AmbrResult:
    data: AmbrData | None
    # "fetched", "cached", "old cache", or None when there's no data.
    source: str | None
    warnings: tuple[str, ...] = ()


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "ambr"


class AmbrApi:
    """Fetches one Project Amber endpoint's ``data`` payload."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> AmbrApi:
        self._session = aiohttp.ClientSession(timeout=self._timeout, headers=HEADERS)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._session is not None:
            await self._session.close()

    async def __call__(self, name: str) -> Mapping[str, Any]:
        assert self._session is not None, "use AmbrApi as an async context manager"
        endpoint = ENDPOINTS[name]
        try:
            async with self._session.get(BASE_URL + endpoint) as response:
                if response.status != 200:
                    raise AmbrError(f"{endpoint}: HTTP {response.status}")
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise AmbrError(f"{endpoint}: {type(exc).__name__}: {exc}") from None
        if not isinstance(body, dict):
            raise AmbrError(f"{endpoint}: response is not a JSON object")
        data = body.get("data")
        if not isinstance(data, dict):
            raise AmbrError(f"{endpoint}: response has no data")
        return data


# Parsing


def parse_version(raw: Mapping[str, Any]) -> str:
    try:
        version = raw["vh"]
    except (KeyError, TypeError):
        raise AmbrError(f"{ENDPOINTS['version']}: no vh in the response") from None
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise AmbrError(f"{ENDPOINTS['version']}: unexpected version {version!r}")
    return version.lower()


def _region_name(raw_region: Any) -> str | None:
    if not isinstance(raw_region, str) or not raw_region.strip():
        return None
    cleaned = raw_region.strip()
    return _REGION_MAP.get(cleaned.upper(), cleaned.title())


def _clean_domain_name(name: str) -> str:
    for prefix in ("Domain of Mastery: ", "Domain of Forgery: "):
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _domain_kind(name: str) -> str | None:
    if "Domain of Mastery" in name:
        return "Talent book"
    if "Domain of Forgery" in name:
        return "Weapon material"
    return None


def _parse_int_id(raw_id: Any) -> int:
    text = str(raw_id).split("-", 1)[0]
    return int(text)


def parse_ambr_data(version: str, raw: Mapping[str, Mapping[str, Any]]) -> AmbrData:
    """Turn the cached raw responses into ``AmbrData``. Raises ``AmbrError`` on a shape change."""
    step = "namecard"
    try:
        namecards_by_slug: dict[str, str] = {}
        namecards_by_owner: dict[str, str] = {}
        for item in (raw["namecard"].get("items") or {}).values():
            icon = str(item.get("icon") or "")
            for prefix in ("UI_NameCardIcon_", "UI_NameCardPic_"):
                if icon.startswith(prefix):
                    slug = icon[len(prefix) :]
                    url = f"{ASSET_BASE}namecard/UI_NameCardPic_{slug}_P.png"
                    namecards_by_slug[slug.casefold()] = url
                    title = str(item.get("name") or "")
                    if item.get("type") in (None, "bond") and ":" in title:
                        owner = title.split(":", 1)[0].strip().casefold()
                        namecards_by_owner.setdefault(owner, url)
                    break

        step = "avatar"
        avatars: dict[int, AmbrAvatar] = {}
        for item in (raw["avatar"].get("items") or {}).values():
            avatar_id = _parse_int_id(item["id"])
            if avatar_id in avatars:
                continue
            icon = str(item.get("icon") or "")
            slug = icon[len("UI_AvatarIcon_") :] if icon.startswith("UI_AvatarIcon_") else ""
            element_raw = str(item.get("element") or "")
            weapon_raw = str(item.get("weaponType") or "")
            avatars[avatar_id] = AmbrAvatar(
                id=avatar_id,
                name=str(item["name"]),
                element=_ELEMENT_MAP.get(element_raw, element_raw),
                weapon_type=_WEAPON_MAP.get(weapon_raw, weapon_raw),
                rarity=int(item.get("rank") or 4),
                region=_region_name(item.get("region")),
                icon_url=f"{ASSET_BASE}{icon}.png" if icon else "",
                namecard_url=(
                    (namecards_by_slug.get(slug.casefold()) if slug else None)
                    or namecards_by_owner.get(str(item["name"]).casefold())
                ),
            )

        step = "weapon"
        weapons: dict[int, AmbrWeapon] = {}
        for item in (raw["weapon"].get("items") or {}).values():
            weapon_id = int(item["id"])
            icon = str(item.get("icon") or "")
            weapon_raw = str(item.get("type") or "")
            weapons[weapon_id] = AmbrWeapon(
                id=weapon_id,
                name=str(item["name"]),
                weapon_type=_WEAPON_MAP.get(weapon_raw, weapon_raw),
                rarity=int(item.get("rank") or 1),
                icon_url=f"{ASSET_BASE}{icon}.png" if icon else "",
            )

        step = "reliquary"
        artifact_sets: dict[int, AmbrArtifactSet] = {}
        for item in (raw["reliquary"].get("items") or {}).values():
            set_id = int(item["id"])
            icon = str(item.get("icon") or "")
            affixes = item.get("affixList") or {}
            bonuses = tuple(str(v) for _, v in sorted(affixes.items()))
            artifact_sets[set_id] = AmbrArtifactSet(
                id=set_id,
                name=str(item["name"]),
                icon_url=f"{ASSET_BASE}{icon}.png" if icon else "",
                bonuses=bonuses,
            )

        step = "daily_dungeon"
        by_item: dict[int, dict[str, Any]] = {}
        for day_key, domains in raw["daily_dungeon"].items():
            day = DAY_NAMES.get(str(day_key).lower())
            if day is None or not isinstance(domains, Mapping):
                continue
            for entry in domains.values():
                raw_name = str(entry.get("name") or "")
                kind = _domain_kind(raw_name)
                if kind is None:
                    continue
                domain_id = int(entry["id"])
                name = _clean_domain_name(raw_name)
                region = CITY_REGIONS.get(int(entry.get("city") or 0))
                rewards = [
                    int(r)
                    for r in (entry.get("reward") or ())
                    if int(r) not in IGNORED_DUNGEON_REWARDS
                ]
                for item_id in rewards:
                    slot = by_item.setdefault(
                        item_id,
                        {
                            "id": domain_id,
                            "name": name,
                            "kind": kind,
                            "region": region,
                            "days": set(),
                            "rewards": tuple(rewards),
                        },
                    )
                    slot["days"].add(day)

        domains_by_item: dict[int, AmbrDomain] = {}
        for item_id, info in by_item.items():
            days_with_sun = set(info["days"]) | {"Sun"}
            ordered_days = tuple(d for d in DAYS_ORDER if d in days_with_sun)
            domains_by_item[item_id] = AmbrDomain(
                id=info["id"],
                name=info["name"],
                kind=info["kind"],
                region=info["region"],
                days=ordered_days,
                reward_ids=info["rewards"],
            )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise AmbrError(
            f"{ENDPOINTS[step]}: response shape changed ({type(exc).__name__}: {exc})"
        ) from None

    if not avatars:
        raise AmbrError(f"{ENDPOINTS['avatar']}: no characters returned")
    return AmbrData(
        version=version,
        avatars=avatars,
        weapons=weapons,
        artifact_sets=artifact_sets,
        domains_by_item=domains_by_item,
    )


# Cache


def _read_cached(folder: Path) -> AmbrData:
    raw = {}
    for name in CACHED:
        try:
            raw[name] = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AmbrError(f"cache {folder.name}/{name}.json unreadable: {exc}") from None
    return parse_ambr_data(folder.name, raw)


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


def _fallback(cache_dir: Path, problem: str, *, skip: str | None = None) -> AmbrResult:
    warnings = [problem]
    for folder in cached_versions(cache_dir):
        if folder.name == skip:
            continue
        try:
            data = _read_cached(folder)
        except AmbrError as exc:
            warnings.append(str(exc))
            continue
        warnings.append(f"Using Project Amber data from an older cache (version {folder.name}).")
        return AmbrResult(data, "old cache", tuple(warnings))
    warnings.append("No cached Project Amber data available.")
    return AmbrResult(None, None, tuple(warnings))


async def load_ambr(fetch: Fetch, cache_dir: Path) -> AmbrResult:
    """Project Amber data for the current version, fetched only when the version is new."""
    try:
        version = parse_version(await fetch("version"))
    except AmbrError as exc:
        return _fallback(cache_dir, f"Ambr: {exc}")

    folder = cache_dir / version
    if folder.is_dir():
        try:
            return AmbrResult(_read_cached(folder), "cached")
        except AmbrError:
            pass  # damaged or from an older parser: fetch it again

    try:
        raw = {name: await fetch(name) for name in CACHED}
        data = parse_ambr_data(version, raw)
    except AmbrError as exc:
        return _fallback(cache_dir, f"Ambr: {exc}", skip=version)
    _write_cache(cache_dir, version, raw)
    return AmbrResult(data, "fetched")


async def current_version(fetch: Fetch) -> str:
    """Just the live Project Amber version, for refresh-ambr --dry-run."""
    return parse_version(await fetch("version"))
