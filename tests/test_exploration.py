"""Exploration numbers: the pure helpers, the cache and the snapshot block. No network."""

from __future__ import annotations

import ast
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import genshin

from gplanner import exploration_cache
from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.hoyolab.client import exploration_from
from gplanner.models import AreaProgress, ChestCounts, ExplorationStats, RegionExploration
from gplanner.planner.daily import build_daily
from gplanner.planner.exploration import (
    changes_to_dict,
    exploration_changes,
    exploration_from_dict,
    exploration_to_dict,
)
from gplanner.planner.snapshot import build_snapshot

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)


def fixture_stats() -> ExplorationStats:
    raw = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
    return exploration_from(genshin.models.PartialGenshinUserStats(**raw))


def test_exploration_module_is_pure() -> None:
    source = (ROOT / "src" / "gplanner" / "planner" / "exploration.py").read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = ("os", "sys", "pathlib", "json", "aiohttp", "genshin", "gplanner.hoyolab")
    for mod in imported:
        assert not any(mod == bad or mod.startswith(f"{bad}.") for bad in forbidden), mod


def test_fixture_reads_into_regions_areas_oculi_and_chests() -> None:
    stats = fixture_stats()
    north = stats.regions[0]
    assert (north.name, north.explored) == ("Fixture Northland", 87.2)
    assert north.areas == (
        AreaProgress("Fixture Tundra", 100.0),
        AreaProgress("Fixture Valley", 74.5),
    )
    assert [o.name for o in north.offerings] == ["Fixture Tree", "Reputation"]
    assert north.background == "https://example.invalid/northland-bg.png"
    assert stats.oculus("cryoculus") == 180
    assert stats.oculus("lunoculus") == 150
    assert stats.chests == ChestCounts(2100, 1400, 520, 160, 90)
    assert stats.chests.total == 4270
    assert (stats.achievements, stats.waypoints, stats.domains) == (812, 410, 60)


def test_round_trip_through_a_dict() -> None:
    stats = fixture_stats()
    assert exploration_from_dict(exploration_to_dict(stats)) == stats


def test_a_dict_that_does_not_fit_reads_as_none() -> None:
    assert exploration_from_dict({"regions": "nope"}) is None
    body = exploration_to_dict(fixture_stats())
    del body["chests"]["common"]
    assert exploration_from_dict(body) is None


def test_no_earlier_run_means_no_changes() -> None:
    assert exploration_changes(None, fixture_stats(), previous_at_utc=None) is None


def _later(stats: ExplorationStats) -> ExplorationStats:
    north = stats.regions[0]
    north = replace(
        north,
        explored=88.0,
        areas=(AreaProgress("Fixture Tundra", 100.0), AreaProgress("Fixture Valley", 79.0)),
    )
    oculi = tuple((k, c + 3 if k == "cryoculus" else c) for k, c in stats.oculi)
    return replace(
        stats,
        regions=(north, *stats.regions[1:]),
        oculi=oculi,
        chests=replace(
            stats.chests, common=stats.chests.common + 4, exquisite=stats.chests.exquisite + 1
        ),
        achievements=stats.achievements + 2,
    )


def test_changes_list_only_what_went_up() -> None:
    before = fixture_stats()
    changes = exploration_changes(
        before, _later(before), previous_at_utc="2026-11-25T19:00:00+00:00"
    )
    assert changes is not None
    assert changes.since_utc == "2026-11-25T19:00:00+00:00"
    assert changes.chests_opened == 5
    assert changes.oculi == (("cryoculus", 3),)
    assert changes.achievements == 2
    assert [(p.region, p.area, p.before, p.after) for p in changes.percents] == [
        ("Fixture Northland", None, 87.2, 88.0),
        ("Fixture Northland", "Fixture Valley", 74.5, 79.0),
    ]
    assert not changes.empty
    assert changes_to_dict(changes)["oculi"] == [{"kind": "cryoculus", "gained": 3}]


def test_same_numbers_twice_is_an_empty_change() -> None:
    stats = fixture_stats()
    changes = exploration_changes(stats, stats, previous_at_utc="2026-11-25T19:00:00+00:00")
    assert changes is not None and changes.empty


def test_a_new_region_is_not_counted_as_a_change() -> None:
    before = fixture_stats()
    added = RegionExploration(
        999, 0, "Fixture New Land", 12.0, areas=(AreaProgress("Fixture Bay", 12.0),)
    )
    after = replace(before, regions=(*before.regions, added))
    changes = exploration_changes(before, after, previous_at_utc="2026-11-25T19:00:00+00:00")
    assert changes is not None and changes.percents == ()


def test_cache_round_trip_and_bad_files(tmp_path: Path) -> None:
    folder = tmp_path / "exploration"
    assert exploration_cache.read_last(folder) is None
    stats = fixture_stats()
    exploration_cache.write_last(folder, stats, "2026-11-26T19:00:00+00:00")
    cached = exploration_cache.read_last(folder)
    assert cached is not None
    assert cached.stats == stats
    assert cached.as_of_utc == "2026-11-26T19:00:00+00:00"
    assert not list(folder.glob(".exploration-*.tmp"))

    (folder / "latest.json").write_text(json.dumps({"format": 99}), encoding="utf-8")
    assert exploration_cache.read_last(folder) is None
    (folder / "latest.json").write_text("not json", encoding="utf-8")
    assert exploration_cache.read_last(folder) is None


def _snapshot(**kwargs: object) -> dict[str, object]:
    clock = Clock(Settings.load({}))
    page = build_daily(clock, NOW, notes=None, materials=(), characters=(), needs=())
    return build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=None,
        page=page,
        resin_plan=page.resin_plan,
        characters=(),
        materials=(),
        **kwargs,  # type: ignore[arg-type]
    )


def test_snapshot_without_exploration_has_null() -> None:
    assert _snapshot()["exploration"] is None


def test_snapshot_carries_exploration_and_changes() -> None:
    before = fixture_stats()
    after = _later(before)
    changes = exploration_changes(before, after, previous_at_utc="2026-11-25T19:00:00+00:00")
    block = _snapshot(exploration=after, exploration_changes=changes)["exploration"]
    assert isinstance(block, dict)
    assert block["as_of_utc"] == "2026-11-26T19:00:00+00:00"
    assert block["chests"]["total"] == 4275
    assert {"kind": "cryoculus", "count": 183} in block["oculi"]
    assert block["regions"][0]["areas"][1] == {"name": "Fixture Valley", "explored": 79.0}
    assert block["changes"]["chests_opened"] == 5
    json.dumps(block)  # serializable
