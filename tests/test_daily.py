"""The daily page's content (planner/daily.py). Pure, no network.

Thu 26 Nov 2026 at 19:00 UTC is 2:00 PM in Boston and 03:00 on Friday on
the server, so the server day is still Thursday and the reset is 3:00 PM.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import (
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    PageBlock,
    Segment,
)
from gplanner.planner.daily import MAP_URL, DailyPage, build_daily, farm_list

NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)
EVERY_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ROUTE = "https://act.hoyolab.com/ys/app/interactive-map/index.html?lang=en-us#/map/2?share_id=x"

CHARACTERS = (
    FarmCharacter("char-a", "Fixture A", 2),
    FarmCharacter("char-b", "Fixture B", 1),
    FarmCharacter("char-c", "Fixture C", None),
)
MATERIALS = (
    FarmMaterial(
        "m-freedom",
        "Teachings of Freedom",
        "Talent book",
        source="Forsaken Rift",
        region="Mondstadt",
        farm_days=("Mon", "Thu", "Sun"),
        short_by=9,
    ),
    FarmMaterial(
        "m-glaze",
        "Glaze Lily",
        "Local specialty",
        source="Map: Glaze Lily",
        region="Liyue",
        farm_days=EVERY_DAY,
        map_link=ROUTE,
        short_by=18,
    ),
    FarmMaterial(
        "m-valberry",
        "Valberry",
        "Local specialty",
        region="Inazuma",
        farm_days=EVERY_DAY,
        short_by=4,
        back_at="2026-11-26T16:30:00.000-05:00",
    ),
    FarmMaterial("m-cor", "Cor Lapis", "Local specialty", farm_days=EVERY_DAY, short_by=2),
    FarmMaterial(
        "m-ballad",
        "Philosophies of Ballad",
        "Talent book",
        farm_days=("Wed", "Sat", "Sun"),
        short_by=3,
    ),
    FarmMaterial("m-mora", "Mora", "Mora", farm_days=EVERY_DAY, short_by=0),
    FarmMaterial("m-crown", "Crown of Insight", "Crown", short_by=1),
    FarmMaterial("m-drop", "Fixture Drop", "Unclassified", short_by=5),
    FarmMaterial(
        "m-old",
        "Old Specialty",
        "Local specialty",
        farm_days=EVERY_DAY,
        short_by=1,
        back_at="2026-11-25",
    ),
)
NEEDS = (
    FarmNeed("char-a", "m-freedom", 6),
    FarmNeed("char-b", "m-freedom", 3),
    FarmNeed("char-a", "m-glaze", 18),
    FarmNeed("char-b", "m-valberry", 4),
    FarmNeed("char-c", "m-cor", 2),
    FarmNeed("char-a", "m-drop", 5),
    FarmNeed("char-b", "m-old", 1),
)
NOTES = DailyNotes(
    current_resin=120,
    max_resin=200,
    resin_full_in_seconds=38400,
    completed_commissions=2,
    max_commissions=4,
    commission_reward_claimed=False,
    weekly_discounts_left=2,
    max_weekly_discounts=3,
    expeditions_finished=1,
    expeditions_out=3,
    max_expeditions=5,
    realm_currency=1800,
    max_realm_currency=2400,
    transformer_ready_in_seconds=None,
)


@pytest.fixture
def clock() -> Clock:
    return Clock(Settings.load({}))


def texts(blocks: tuple[PageBlock, ...]) -> list[str]:
    return [b.text for b in blocks]


def test_farm_list_is_todays_short_materials_in_priority_order(clock: Clock) -> None:
    farm = farm_list(clock, NOW, MATERIALS, CHARACTERS, NEEDS)
    assert [item.material.name for item in farm] == [
        "Teachings of Freedom",  # day-bound first
        "Old Specialty",  # Fixture B, priority 1
        "Valberry",  # Fixture B, priority 1
        "Glaze Lily",  # Fixture A, priority 2
        "Cor Lapis",  # no priority, last
    ]
    assert [c.name for c in farm[0].characters] == ["Fixture B", "Fixture A"]
    # A Back at still ahead is kept, one already past is dropped.
    by_name = {item.material.name: item for item in farm}
    assert by_name["Valberry"].back_at == datetime(2026, 11, 26, 21, 30, tzinfo=UTC)
    assert by_name["Old Specialty"].back_at is None


def test_saturday_switches_the_books(clock: Clock) -> None:
    saturday = datetime(2026, 11, 28, 19, 0, tzinfo=UTC)
    names = [i.material.name for i in farm_list(clock, saturday, MATERIALS, CHARACTERS, NEEDS)]
    assert "Philosophies of Ballad" in names
    assert "Teachings of Freedom" not in names


def test_after_the_reset_it_is_already_tomorrow(clock: Clock) -> None:
    # Wed 25 Nov at 3:01 PM Boston is Thursday on the server.
    after = datetime(2026, 11, 25, 20, 1, tzinfo=UTC)
    names = [i.material.name for i in farm_list(clock, after, MATERIALS, CHARACTERS, NEEDS)]
    assert names[0] == "Teachings of Freedom"


def test_whole_page(clock: Clock) -> None:
    page = build_daily(
        clock,
        NOW,
        notes=NOTES,
        materials=MATERIALS,
        characters=CHARACTERS,
        needs=NEEDS,
        warnings=["Using map data from an older cache (version abc)."],
    )
    assert page.server_day == date(2026, 11, 26)
    assert page.title == "Thu 26 Nov"
    assert (page.resin_at_sync, page.commissions, page.weekly_discounts_left) == (120, "2/4", 2)
    # 19:00 UTC + 38400 s = 05:40 UTC Friday = 12:40 AM Friday in Boston.
    assert page.resin_full_at == "2026-11-27T00:40:00-05:00"

    assert texts(page.blocks) == [
        "Server: Thursday. Next reset 3:00 PM.",
        "Resin 120/200, full at Fri 12:40 AM. Commissions 2/4.",
        "Warnings",
        "Using map data from an older cache (version abc).",
        "Unclassified: Fixture Drop, needed by Fixture A. Add it to data/material_overrides.yaml.",
        "Checklist",
        "Commissions: 2/4 done",
        "Spend resin: 120/200",
        "Expeditions: 1 of 3 back, 5 slots",
        "Teapot: 1800/2400 realm currency",
        "Farm list",
        "Teachings of Freedom: 9 short, for Fixture B, Fixture A. Forsaken Rift.",
        "Old Specialty: 1 short, for Fixture B.",
        "Valberry: 4 short, for Fixture B. Inazuma. Back 4:30 PM.",
        "Glaze Lily: 18 short, for Fixture A. Liyue. route",
        "Cor Lapis: 2 short, for Fixture C.",
        "Map",
        "",
    ]
    glaze = page.blocks[14]
    assert glaze.kind == "to_do" and glaze.key == "Glaze Lily"
    assert glaze.segments[-1] == Segment("route", ROUTE)
    assert page.blocks[-1] == PageBlock("embed", url=MAP_URL)
    assert page.blocks[3].kind == "bulleted_list_item"


def test_without_notes_the_page_still_builds(clock: Clock) -> None:
    page = build_daily(
        clock, NOW, notes=None, materials=(), characters=(), needs=(), map_block_id="block-1"
    )
    assert not page.has_notes
    assert page.resin_at_sync is None
    assert texts(page.blocks)[:2] == [
        "Server: Thursday. Next reset 3:00 PM.",
        "Resin and commissions unavailable this run. See warnings.",
    ]
    assert "Nothing you're short on is farmable today." in texts(page.blocks)
    assert [b.key for b in page.blocks if b.kind == "to_do"] == [
        "Commissions",
        "Spend resin",
        "Expeditions",
        "Teapot",
    ]
    assert page.blocks[-1] == PageBlock("synced_block", synced_from="block-1")


def test_full_resin_has_no_full_at(clock: Clock) -> None:
    page = build_daily(
        clock,
        NOW,
        notes=replace(NOTES, current_resin=200, resin_full_in_seconds=0),
        materials=(),
        characters=(),
        needs=(),
    )
    assert page.resin_full_at is None
    assert page.blocks[1].text == "Resin 200/200, full now. Commissions 2/4."


def test_long_farm_list_is_capped(clock: Clock) -> None:
    many = [
        FarmMaterial(f"m{i}", f"Item {i:03d}", "Local specialty", farm_days=EVERY_DAY, short_by=1)
        for i in range(60)
    ]
    page = build_daily(clock, NOW, notes=None, materials=many, characters=(), needs=())
    assert sum(1 for b in page.blocks if b.kind == "to_do") == 4 + 50
    assert "And 10 more in Materials." in texts(page.blocks)
    assert len(page.blocks) < 100


def test_big_numbers_get_separators(clock: Clock) -> None:
    mora = FarmMaterial(
        "m-mora", "Mora", "Mora", source="Ley Line", farm_days=EVERY_DAY, short_by=2587125
    )
    page = build_daily(clock, NOW, notes=None, materials=[mora], characters=(), needs=())
    assert "Mora: 2,587,125 short. Ley Line." in texts(page.blocks)


MONDAY = datetime(2026, 11, 30, 0, 0, tzinfo=UTC)  # Monday 08:00 on the server
PUPPET = FarmMaterial(
    "m-puppet",
    "Puppet Strings",
    "Weekly boss drop",
    source="Everlasting Lord of Arcane Wisdom",
    farm_days=EVERY_DAY,
    short_by=6,
)


def weekly(page: DailyPage) -> list[str]:
    start = texts(page.blocks).index("Weekly")
    end = texts(page.blocks).index("Map")
    return texts(page.blocks)[start:end]


def test_weekly_block_only_on_server_mondays(clock: Clock) -> None:
    page = build_daily(clock, NOW, notes=NOTES, materials=(), characters=(), needs=())
    assert "Weekly" not in texts(page.blocks)
    # Sunday 3:30 PM Boston is already Monday on the server.
    sunday_afternoon = datetime(2026, 11, 29, 20, 30, tzinfo=UTC)
    page = build_daily(clock, sunday_afternoon, notes=NOTES, materials=(), characters=(), needs=())
    assert "Weekly" in texts(page.blocks)
    # Monday 3:30 PM Boston is Tuesday on the server.
    monday_afternoon = datetime(2026, 11, 30, 20, 30, tzinfo=UTC)
    page = build_daily(clock, monday_afternoon, notes=NOTES, materials=(), characters=(), needs=())
    assert "Weekly" not in texts(page.blocks)


def test_weekly_block_with_notes(clock: Clock) -> None:
    notes = replace(NOTES, transformer_ready_in_seconds=5 * 86400 + 3600)
    page = build_daily(
        clock, MONDAY, notes=notes, materials=[PUPPET], characters=CHARACTERS, needs=NEEDS
    )
    assert weekly(page) == [
        "Weekly",
        "Weekly bosses: 2 of 3 discounts left. "
        "Short on Puppet Strings (Everlasting Lord of Arcane Wisdom)",
        "Reputation bounties",
        "Parametric Transformer: back in 5 days",
    ]
    keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert len(keys) == len(set(keys))
    assert page.blocks[-1].kind == "embed"


def test_weekly_block_transformer_ready_or_missing(clock: Clock) -> None:
    ready = replace(NOTES, transformer_ready_in_seconds=0)
    page = build_daily(clock, MONDAY, notes=ready, materials=(), characters=(), needs=())
    assert weekly(page)[1:] == [
        "Weekly bosses: 2 of 3 discounts left",
        "Reputation bounties",
        "Parametric Transformer: ready",
    ]
    page = build_daily(clock, MONDAY, notes=NOTES, materials=(), characters=(), needs=())
    assert weekly(page)[-1] == "Reputation bounties"


def test_weekly_block_without_notes(clock: Clock) -> None:
    page = build_daily(clock, MONDAY, notes=None, materials=[PUPPET], characters=(), needs=())
    assert weekly(page)[1:] == [
        "Weekly bosses: Short on Puppet Strings (Everlasting Lord of Arcane Wisdom)",
        "Reputation bounties",
        "Parametric Transformer",
    ]


def test_daily_page_emits_domain_callout_banners_and_character_visuals(clock: Clock) -> None:
    chars = (
        FarmCharacter(
            "char-b",
            "Fixture B",
            1,
            icon="https://example.invalid/b-icon.png",
            cover="https://example.invalid/b-cover.png",
        ),
        FarmCharacter("char-a", "Fixture A", 2),
    )
    mats = (
        replace(MATERIALS[0], icon="https://example.invalid/book.png"),
        MATERIALS[1],
    )
    page = build_daily(clock, NOW, notes=NOTES, materials=mats, characters=chars, needs=NEEDS[:3])
    assert page.icon == "https://example.invalid/b-icon.png"
    assert page.cover == "https://example.invalid/b-cover.png"
    callouts = [b for b in page.blocks if b.kind == "callout"]
    assert len(callouts) == 1
    assert callouts[0].icon == "https://example.invalid/book.png"
    assert "Forsaken Rift (Mondstadt) — Teachings of Freedom · for Fixture B, Fixture A" in (
        callouts[0].text
    )
