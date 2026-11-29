"""Map static data: parsing and the map_version cache. No network.

The fixtures are a few real categories from the public label tree, with icons
dropped and route share links and author UIDs replaced by placeholders.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from gplanner.hoyolab.map import (
    MapError,
    cached_versions,
    english_link,
    load_map,
    parse_map_data,
    parse_version,
)

FIXTURES = Path(__file__).parent / "fixtures" / "map"
VERSION = "bd70cde160dbd523926208d9fa8961a1"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def raw() -> dict[str, dict[str, Any]]:
    return {name: fixture(name) for name in ("label_tree", "game_item", "areas")}


class FakeFetch:
    """Serves the fixtures, or raises for the endpoints listed in ``fail``."""

    def __init__(self, *, version: str = VERSION, fail: tuple[str, ...] = ()) -> None:
        self.version = version
        self.fail = fail
        self.calls: list[str] = []
        self.responses: dict[str, Any] = {**raw(), "info": fixture("info")}

    async def __call__(self, name: str) -> Mapping[str, Any]:
        self.calls.append(name)
        if name in self.fail:
            raise MapError(f"{name}: HTTP 503")
        if name == "info":
            return {"info": {"detail_v2": {"map_version": self.version}}}
        return self.responses[name]


def load(fetch: FakeFetch, cache: Path):
    return asyncio.run(load_map(fetch, cache))


def test_parse_finds_specialties_by_item_and_regions() -> None:
    data = parse_map_data(VERSION, raw())
    glaze = data.label_for_item(100030)
    assert glaze is not None
    assert (glaze.name, glaze.group, glaze.region) == ("Glaze Lily", "Local Specialties", "Liyue")
    assert glaze.point_count == 50
    assert glaze.route_url and "share_type=path" in glaze.route_url
    assert "lang=en-us" in glaze.route_url and "zh-cn" not in glaze.route_url

    # Two nations listed (or none, as for newer regions) means unknown.
    assert data.label_for_item(101206).region is None  # Sea Ganoderma
    assert data.label_for_item(101237).region is None  # Lumitoile
    # A specialty with no harvest route.
    assert data.label_for_item(101241).route_url is None  # Clearwater Jade

    assert data.character_labels[10000126] == (38, 739, 769)
    assert data.labels[739].group == "Enemies"
    assert data.labels[739].item_id == 0


def test_parse_names_the_endpoint_when_the_shape_changes() -> None:
    broken = raw()
    broken["game_item"] = {"avatars": []}
    with pytest.raises(MapError, match="v1/map/game_item: response shape changed"):
        parse_map_data(VERSION, broken)


@pytest.mark.parametrize("version", ["", "../../etc", "not-a-hash", None])
def test_parse_version_rejects_anything_but_a_hash(version: Any) -> None:
    with pytest.raises(MapError, match="map_version"):
        parse_version({"info": {"detail_v2": {"map_version": version}}})


def test_new_version_is_fetched_and_cached_then_reused(tmp_path: Path) -> None:
    fetch = FakeFetch()
    first = load(fetch, tmp_path)
    assert first.source == "fetched"
    assert first.data is not None and first.data.version == VERSION
    assert sorted(fetch.calls) == ["areas", "game_item", "info", "label_tree"]
    assert [p.name for p in cached_versions(tmp_path)] == [VERSION]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".partial")]

    again = FakeFetch()
    second = load(again, tmp_path)
    assert second.source == "cached"
    assert again.calls == ["info"]
    assert second.data == first.data


def test_unreachable_map_falls_back_to_newest_cache(tmp_path: Path) -> None:
    load(FakeFetch(version="a" * 32), tmp_path)
    load(FakeFetch(version="b" * 32), tmp_path)
    os.utime(tmp_path / ("a" * 32), (1, 1))  # make "b" clearly the newest

    result = load(FakeFetch(fail=("info",)), tmp_path)
    assert result.source == "old cache"
    assert result.data is not None and result.data.version == "b" * 32
    assert "info: HTTP 503" in result.warnings[0]
    assert "older cache (version bbbb" in result.warnings[-1]


def test_shape_change_in_a_new_version_keeps_the_old_cache(tmp_path: Path) -> None:
    load(FakeFetch(version="a" * 32), tmp_path)
    fetch = FakeFetch(version="c" * 32)
    fetch.responses["label_tree"] = {"nodes": []}

    result = load(fetch, tmp_path)
    assert result.source == "old cache"
    assert result.data is not None and result.data.version == "a" * 32
    assert "v2/map/label/tree: response shape changed" in result.warnings[0]
    assert [p.name for p in cached_versions(tmp_path)] == ["a" * 32]


def test_no_map_and_no_cache_means_no_data(tmp_path: Path) -> None:
    result = load(FakeFetch(fail=("label_tree",)), tmp_path)
    assert result.data is None
    assert result.source is None
    assert any("no map links" in warning for warning in result.warnings)
    assert cached_versions(tmp_path) == []


def test_damaged_cache_is_fetched_again(tmp_path: Path) -> None:
    load(FakeFetch(), tmp_path)
    (tmp_path / VERSION / "label_tree.json").write_text("{not json", encoding="utf-8")

    fetch = FakeFetch()
    result = load(fetch, tmp_path)
    assert result.source == "fetched"
    assert "label_tree" in fetch.calls


def test_english_link_sets_lang_and_drops_tracking() -> None:
    url = (
        "https://act.hoyolab.com/ys/app/interactive-map/index.html?bbs_presentation_style=no_header"
        "&utm_campaign=map&utm_id=2&utm_source=hoyolab&lang=zh-cn&bbs_theme=dark"
        "#/map/2?share_id=fixture-route&index=15&share_type=path"
    )
    assert english_link(url) == (
        "https://act.hoyolab.com/ys/app/interactive-map/index.html?bbs_presentation_style=no_header"
        "&lang=en-us&bbs_theme=dark#/map/2?share_id=fixture-route&index=15&share_type=path"
    )


def test_english_link_adds_lang_when_missing_and_is_stable() -> None:
    url = "https://act.hoyolab.com/ys/app/interactive-map/index.html?a=1#/map/2?share_id=x"
    once = english_link(url)
    assert (
        once
        == "https://act.hoyolab.com/ys/app/interactive-map/index.html?a=1&lang=en-us#/map/2?share_id=x"
    )
    assert english_link(once) == once
