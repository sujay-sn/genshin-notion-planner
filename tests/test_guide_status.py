"""What the account's numbers prove done among the guide videos."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from gplanner.guides import parse_guides
from gplanner.models import AreaProgress, ExplorationStats, RegionExploration
from gplanner.planner.guide_status import guide_facts
from gplanner.planner.snapshot import _serialize_guides

VALID = Path(__file__).parent / "fixtures" / "guides" / "guides_valid.json"
AREAS = (
    "Volkodlak Tundra",
    "Everfrozen Earth",
    "Fellfrost Peak",
    "Flamefeather Valley",
    "White Birch Snowgrave",
    "Novokitezhgrad",
    "Wingspan Peak",
)


@pytest.fixture
def raw() -> dict[str, Any]:
    return json.loads(VALID.read_text(encoding="utf-8"))


def stats(percents: dict[str, float] | None = None, cryo: int = 28) -> ExplorationStats:
    percents = percents or {}
    region = RegionExploration(
        region_id=20,
        parent_id=0,
        name="Snezhnaya",
        explored=17.0,
        areas=tuple(AreaProgress(a, percents.get(a, 40.0)) for a in AREAS),
    )
    return ExplorationStats(regions=(region,), oculi=(("cryoculus", cryo),))


def test_nothing_is_proven_without_exploration_numbers(raw: dict[str, Any]) -> None:
    facts = guide_facts(parse_guides(raw), None)
    assert facts.auto_done == {}
    assert facts.oculi == ()
    assert facts.playlist_areas == {"PLfixtureGuides01": ()}


def test_partial_areas_prove_nothing_but_show_the_oculus_shortfall(raw: dict[str, Any]) -> None:
    facts = guide_facts(parse_guides(raw), stats())
    assert facts.auto_done == {}
    [cryo] = facts.oculi
    assert (cryo.element, cryo.collected, cryo.tracked_total, cryo.routes) == (
        "cryoculus",
        28,
        140,
        1,
    )
    # One playlist for the region: it covers every area.
    assert facts.playlist_areas["PLfixtureGuides01"] == (
        "Volkodlak Tundra",
        "Flamefeather Valley",
        "Everfrozen Earth",
        "Fellfrost Peak",
        "White Birch Snowgrave",
        "Novokitezhgrad",
        "Wingspan Peak",
    )


def test_a_chest_route_is_done_when_its_areas_are_at_100(raw: dict[str, Any]) -> None:
    facts = guide_facts(
        parse_guides(raw), stats({"Volkodlak Tundra": 100.0, "Flamefeather Valley": 100.4})
    )
    assert facts.auto_done == {"fxvideo0013": "Volkodlak Tundra and Flamefeather Valley at 100%"}


def test_oculus_routes_are_done_once_the_count_covers_them(raw: dict[str, Any]) -> None:
    assert guide_facts(parse_guides(raw), stats(cryo=139)).auto_done == {}
    facts = guide_facts(parse_guides(raw), stats(cryo=140))
    assert facts.auto_done == {"fxvideo0001": "140 of 140 Cryoculi collected"}


def test_a_finished_playlist_marks_its_exploration_videos_done(raw: dict[str, Any]) -> None:
    facts = guide_facts(parse_guides(raw), stats(dict.fromkeys(AREAS, 100.0)))
    done = facts.auto_done
    assert done["fxvideo0002"] == "every Snezhnaya 7.0 area at 100%"
    assert done["fxvideo0013"] == "Volkodlak Tundra and Flamefeather Valley at 100%"
    # Achievements don't move the percentage; the Archon quest isn't listed at all.
    assert "fxvideo0010" not in done
    assert "fxvideo0014" not in done
    assert len(done) == 15


def test_a_newer_playlist_claims_the_areas_its_chest_routes_name(raw: dict[str, Any]) -> None:
    newer = copy.deepcopy(raw["videos"][12])  # the chest route
    newer.update(
        video_id="fxvideo0072",
        playlist_id="PLfixtureGuides02",
        version="7.2",
        title="ALL Chest Locations in Snezhnaya 7.2 | Novokitezhgrad + Wingspan Peak",
        sub_areas=["Novokitezhgrad", "Wingspan Peak"],
    )
    quest = copy.deepcopy(raw["videos"][16])
    quest.update(video_id="fxvideo0073", playlist_id="PLfixtureGuides02", version="7.2")
    raw["videos"] += [newer, quest]
    raw["stats"]["videos"] += 2
    guides = parse_guides(raw)

    facts = guide_facts(guides, stats())
    assert facts.playlist_areas["PLfixtureGuides02"] == ("Novokitezhgrad", "Wingspan Peak")
    assert "Novokitezhgrad" not in facts.playlist_areas["PLfixtureGuides01"]
    assert len(facts.playlist_areas["PLfixtureGuides01"]) == 5

    old_done = {a: 100.0 for a in AREAS if a not in ("Novokitezhgrad", "Wingspan Peak")}
    done = guide_facts(guides, stats(old_done)).auto_done
    assert done["fxvideo0002"] == "every Snezhnaya 7.0 area at 100%"
    assert "fxvideo0072" not in done and "fxvideo0073" not in done


def test_area_names_hoyolab_doesnt_list_are_reported_not_guessed(raw: dict[str, Any]) -> None:
    raw["videos"][12]["sub_areas"] = ["Volkodlak Tundra", "Nowhere Vale"]
    facts = guide_facts(parse_guides(raw), stats({"Volkodlak Tundra": 100.0}))
    assert facts.unmatched_areas == ("Snezhnaya: Nowhere Vale",)
    assert "fxvideo0013" not in facts.auto_done


def test_snapshot_block_carries_the_facts(raw: dict[str, Any]) -> None:
    block = _serialize_guides(parse_guides(raw), stats(cryo=140))
    assert block is not None
    first = block["videos"][0]
    assert first["auto_done"] == "140 of 140 Cryoculi collected"
    assert block["videos"][1]["auto_done"] is None
    assert block["oculi"] == [
        {"element": "cryoculus", "collected": 140, "tracked_total": 140, "routes": 1}
    ]
    assert len(block["playlist_areas"]["PLfixtureGuides01"]) == 7
    assert block["unmatched_areas"] == []
    assert _serialize_guides(None, stats()) is None
