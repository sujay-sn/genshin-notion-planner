"""Project Amber static data: parsing and version cache. No network."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from gplanner.ambr.client import (
    AmbrError,
    cached_versions,
    load_ambr,
    parse_ambr_data,
    parse_version,
)

FIXTURES = Path(__file__).parent / "fixtures" / "ambr"
VERSION = "72f1"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def raw() -> dict[str, dict[str, Any]]:
    return {
        name: fixture(name)
        for name in ("avatar", "weapon", "reliquary", "daily_dungeon", "namecard")
    }


class FakeFetch:
    def __init__(self, *, version: str = "72F1", fail: tuple[str, ...] = ()) -> None:
        self.version = version
        self.fail = fail
        self.calls: list[str] = []
        self.responses: dict[str, Any] = {**raw(), "version": {"vh": self.version}}

    async def __call__(self, name: str) -> Mapping[str, Any]:
        self.calls.append(name)
        if name in self.fail:
            raise AmbrError(f"{name}: HTTP 503")
        return self.responses[name]


def load(fetch: FakeFetch, cache: Path):
    return asyncio.run(load_ambr(fetch, cache))


def test_parse_ambr_data_extracts_avatars_weapons_sets_and_domains() -> None:
    data = parse_ambr_data(VERSION, raw())

    traveler = data.avatars[10000005]
    assert (traveler.name, traveler.element, traveler.weapon_type) == ("Traveler", "Anemo", "Sword")

    nahida = data.avatars[10000073]
    assert nahida.icon_url == "https://gi.yatta.moe/assets/UI/UI_AvatarIcon_Nahida.png"
    assert (
        nahida.namecard_url == "https://gi.yatta.moe/assets/UI/namecard/UI_NameCardPic_Nahida_P.png"
    )
    assert data.avatars[10000103].region == "Natlan"

    weapon = data.weapons[14511]
    assert (weapon.name, weapon.weapon_type, weapon.rarity) == (
        "A Thousand Floating Dreams",
        "Catalyst",
        5,
    )
    assert weapon.icon_url == "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Ayus.png"

    art = data.artifact_sets[15025]
    assert art.name == "Deepwood Memories"
    assert len(art.bonuses) == 2

    # Natlan, Nod-Krai, and Snezhnaya domains parsed; currency rewards ignored.
    assert 202 not in data.domains_by_item
    natlan = data.domains_by_item[90200001]
    assert (natlan.name, natlan.kind, natlan.region, natlan.days) == (
        "Blazing Ruins",
        "Talent book",
        "Natlan",
        ("Mon", "Thu", "Sun"),
    )
    nod_krai = data.domains_by_item[90300001]
    assert (nod_krai.name, nod_krai.kind, nod_krai.region, nod_krai.days) == (
        "Lunar Spire",
        "Weapon material",
        "Nod-Krai",
        ("Mon", "Sun"),
    )
    snezhnaya = data.domains_by_item[90400001]
    assert (snezhnaya.name, snezhnaya.kind, snezhnaya.region, snezhnaya.days) == (
        "Frost Palace",
        "Talent book",
        "Snezhnaya",
        ("Tue", "Sun"),
    )


def test_parse_ambr_data_matches_pic_prefix_and_bond_name_fallback() -> None:
    sample = raw()
    sample["avatar"]["items"].update(
        {
            "10000044": {
                "id": 10000044,
                "name": "Xinyan",
                "element": "Fire",
                "weaponType": "WEAPON_CLAYMORE",
                "rank": 4,
                "region": "LIYUE",
                "icon": "UI_AvatarIcon_Xinyan",
            },
            "10000058": {
                "id": 10000058,
                "name": "Yae Miko",
                "element": "Electric",
                "weaponType": "WEAPON_CATALYST",
                "rank": 5,
                "region": "INAZUMA",
                "icon": "UI_AvatarIcon_Yae",
            },
            "10000061": {
                "id": 10000061,
                "name": "Kirara",
                "element": "Grass",
                "weaponType": "WEAPON_SWORD_ONE_HAND",
                "rank": 4,
                "region": "INAZUMA",
                "icon": "UI_AvatarIcon_Momoka",
            },
        }
    )
    sample["namecard"]["items"].update(
        {
            "210045": {
                "id": 210045,
                "name": "Xinyan: Song's End",
                "type": "bond",
                "icon": "UI_NameCardPic_Xinyan",
            },
            "210112": {
                "id": 210112,
                "name": "Yae Miko: Kitsune Dreaming",
                "type": "bond",
                "icon": "UI_NameCardIcon_Yae1",
            },
            "210158": {
                "id": 210158,
                "name": "Kirara: Neko Box",
                "type": "bond",
                "icon": "UI_NameCardIcon_Kirara",
            },
            "210999": {
                "id": 210999,
                "name": "Traveler: Journey",
                "type": "achievement",
                "icon": "UI_NameCardIcon_Journey",
            },
        }
    )

    data = parse_ambr_data(VERSION, sample)

    assert (
        data.avatars[10000044].namecard_url
        == "https://gi.yatta.moe/assets/UI/namecard/UI_NameCardPic_Xinyan_P.png"
    )
    assert (
        data.avatars[10000058].namecard_url
        == "https://gi.yatta.moe/assets/UI/namecard/UI_NameCardPic_Yae1_P.png"
    )
    assert (
        data.avatars[10000061].namecard_url
        == "https://gi.yatta.moe/assets/UI/namecard/UI_NameCardPic_Kirara_P.png"
    )
    assert data.avatars[10000005].namecard_url is None


def test_parse_names_the_endpoint_when_shape_changes() -> None:
    broken = raw()
    broken["avatar"] = {"items": "bad"}
    with pytest.raises(AmbrError, match="en/avatar: response shape changed"):
        parse_ambr_data(VERSION, broken)


@pytest.mark.parametrize("version", ["", "../../etc", "x", None])
def test_parse_version_rejects_bad_values(version: Any) -> None:
    with pytest.raises(AmbrError, match="version"):
        parse_version({"vh": version})


def test_new_version_is_fetched_cached_and_reused(tmp_path: Path) -> None:
    fetch = FakeFetch()
    first = load(fetch, tmp_path)
    assert first.source == "fetched"
    assert first.data is not None and first.data.version == VERSION
    assert sorted(fetch.calls) == [
        "avatar",
        "daily_dungeon",
        "namecard",
        "reliquary",
        "version",
        "weapon",
    ]
    assert [p.name for p in cached_versions(tmp_path)] == [VERSION]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".partial")]

    again = FakeFetch()
    second = load(again, tmp_path)
    assert second.source == "cached"
    assert again.calls == ["version"]
    assert second.data == first.data


def test_unreachable_ambr_falls_back_to_newest_cache(tmp_path: Path) -> None:
    load(FakeFetch(version="71f0"), tmp_path)
    load(FakeFetch(version="72f1"), tmp_path)
    os.utime(tmp_path / "71f0", (1, 1))

    result = load(FakeFetch(fail=("version",)), tmp_path)
    assert result.source == "old cache"
    assert result.data is not None and result.data.version == "72f1"
    assert "version: HTTP 503" in result.warnings[0]
    assert "older cache (version 72f1)" in result.warnings[-1]


def test_no_ambr_and_no_cache_returns_none(tmp_path: Path) -> None:
    result = load(FakeFetch(fail=("avatar",)), tmp_path)
    assert result.data is None
    assert result.source is None
    assert any("No cached Project Amber data" in w for w in result.warnings)
