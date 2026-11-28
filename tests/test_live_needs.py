"""One-off live check of the M3 calls: map static data and the calculator.

Skipped by default. Run it on purpose with output shown:

    pytest -m live -s tests/test_live_needs.py

Read-only. It fetches the four public map calls into a temporary folder,
then fetches the roster (2 requests) and asks the calculator about one
character below level 90 (2 requests), plus one more if that character sits
at a level cap. Nothing is written to Notion. It never prints cookies or the
UID.

What it settles:

* The calculator accepts the request genshin.py builds from a ``CostRequest``,
  and every material classifies or comes out as Unclassified with a hint.
* "Ascended at cap" works by starting one level up: from a cap level L, the
  request from L + 1 should drop that cap's ascension materials.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from gplanner.config import Settings
from gplanner.hoyolab.client import HoyolabClient
from gplanner.hoyolab.map import MapApi, load_map
from gplanner.models import ASCENSION_CAPS, CostRequest, TalentStep
from gplanner.planner import classify

pytestmark = pytest.mark.live

ROOT = Path(__file__).parent.parent


def test_live_map_and_calculator(tmp_path: Path) -> None:
    asyncio.run(_check(tmp_path))


async def _check(tmp_path: Path) -> None:
    async with MapApi() as fetch:
        result = await load_map(fetch, tmp_path)
    assert result.data is not None, result.warnings
    specialties = [
        label for label in result.data.labels.values() if label.group == "Local Specialties"
    ]
    linked = [label for label in specialties if label.item_id]
    print(
        f"\nMap {result.data.version}: {len(result.data.labels)} categories, "
        f"{len(linked)}/{len(specialties)} specialties linked to an item, "
        f"{len(result.data.character_labels)} characters in game_item."
    )

    settings = Settings.load()
    if not (settings.hoyolab_ltuid_v2 and settings.hoyolab_ltoken_v2 and settings.genshin_uid):
        pytest.skip("HoYoLAB cookies or GENSHIN_UID not set in .env")
    client = HoyolabClient.from_settings(settings)
    roster = await client.fetch_roster()
    candidates = [c for c in roster.characters if c.level < 90 and c.talents is not None]
    if not candidates:
        pytest.skip("Every character is level 90")
    character = sorted(candidates, key=lambda c: (c.level not in ASCENSION_CAPS, -c.level))[0]
    assert character.talents is not None

    talents = tuple(
        TalentStep(slot, current, current + 1)
        for slot, current in (
            ("normal", character.talents.normal),
            ("skill", character.talents.skill),
            ("burst", character.talents.burst),
        )
        if current < 10
    )
    request = CostRequest(
        hoyo_id=character.hoyo_id,
        element=character.element,
        level_current=character.level,
        level_target=90,
        talents=talents,
    )
    costs = await client.fetch_cost(request)
    assert costs, "The calculator returned no materials"

    schedule = classify.load_domain_schedule(ROOT / "data" / "domain_schedule.yaml")
    overrides = classify.load_overrides(ROOT / "data" / "material_overrides.yaml")
    print(f"\n{character.name}: Lv {character.level} -> 90, each talent +1:")
    for cost in costs:
        material = classify.classify(cost, schedule, result.data, overrides)
        print(f"    {cost.name} x{cost.quantity}: {material.type} {material.source}".rstrip())
    hint = classify.map_hint(result.data, [character.hoyo_id])
    print(f"    map enemy categories: {hint or '(none)'}")

    if character.level in ASCENSION_CAPS:
        level_only = CostRequest(character.hoyo_id, character.element, character.level, 90)
        from_cap = {c.name: c.quantity for c in await client.fetch_cost(level_only)}
        ascended = CostRequest(character.hoyo_id, character.element, character.level + 1, 90)
        after = {c.name: c.quantity for c in await client.fetch_cost(ascended)}
        print(f"\nAscended at cap, Lv {character.level} vs {character.level + 1} -> 90:")
        for name in sorted(set(from_cap) | set(after)):
            if from_cap.get(name) != after.get(name):
                print(f"    {name}: {from_cap.get(name, 0)} -> {after.get(name, 0)}")
