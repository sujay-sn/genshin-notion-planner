"""The daily page's content (planner/daily.py). Pure, no network.

Thu 26 Nov 2026 at 19:00 UTC is 2:00 PM in Boston and 03:00 on Friday on
the server, so the server day is still Thursday and the reset is 3:00 PM.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import (
    AmbrArtifactSet,
    AmbrData,
    ArtifactDomain,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
    PageBlock,
    Segment,
)
from gplanner.planner.classify import ArtifactDomainMap
from gplanner.planner.daily import (
    MAP_URL,
    MAX_DAILY_BLOCKS,
    DailyPage,
    FarmItem,
    build_daily,
    farm_block,
    farm_list,
)

ROOT = Path(__file__).parent.parent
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


def test_daily_module_is_pure() -> None:
    source = (ROOT / "src" / "gplanner" / "planner" / "daily.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = ("os", "sys", "pathlib", "socket", "aiohttp", "yaml", "json", "gplanner.notion")
    for mod in imported:
        assert not any(mod == bad or mod.startswith(f"{bad}.") for bad in forbidden), mod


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
    assert page.resin_plan.budget.total_available == 127
    assert page.resin_plan.allocated_resin == 20
    assert page.resin_plan.unallocated_resin == 107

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
        "Today's Resin Plan",
        "Budget: 127 resin (120 now + 7 regen before reset; 3 Condensed + 7 resin).",
        (
            "Forsaken Rift — Freedom: 1 run (20 resin, 1 regular) — "
            "Teachings of Freedom (9 short), for Fixture B, Fixture A."
        ),
        "Leftover: 107 resin (save or craft Condensed for tomorrow).",
        "0-Resin Overworld Tasks",
        "Old Specialty: 1 short, for Fixture B.",
        "Valberry: 4 short, for Fixture B. Inazuma. Back 4:30 PM.",
        "Glaze Lily: 18 short, for Fixture A. Liyue. route",
        "Cor Lapis: 2 short, for Fixture C.",
        "Map",
        "",
    ]
    glaze = page.blocks[17]
    assert glaze.kind == "to_do" and glaze.key == "Glaze Lily"
    assert glaze.segments[-1] == Segment("route", ROUTE)
    assert page.blocks[-1] == PageBlock("embed", url=MAP_URL)
    assert page.blocks[3].kind == "bulleted_list_item"
    todo_keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert len(todo_keys) == len(set(todo_keys))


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
    assert (
        "Budget: ~180 resin estimated (Real-Time Notes unavailable; 4 Condensed + 20 resin)."
        in texts(page.blocks)
    )
    assert "Nothing you're short on needs resin today." in texts(page.blocks)
    assert "No 0-resin overworld materials short today." in texts(page.blocks)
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
        for i in range(100)
    ]
    page = build_daily(clock, NOW, notes=None, materials=many, characters=(), needs=())
    assert len(page.blocks) <= MAX_DAILY_BLOCKS < 100
    assert any(
        text.startswith("And ") and text.endswith(" more in Materials.")
        for text in texts(page.blocks)
    )
    assert page.blocks[-2].text == "Map"
    assert page.blocks[-1] == PageBlock("embed", url=MAP_URL)


def test_overworld_cap_on_monday_preserves_weekly_and_map_under_100_blocks(clock: Clock) -> None:
    many = [
        FarmMaterial(f"m{i}", f"Item {i:03d}", "Local specialty", farm_days=EVERY_DAY, short_by=1)
        for i in range(100)
    ]
    page = build_daily(
        clock,
        MONDAY,
        notes=replace(NOTES, transformer_ready_in_seconds=0),
        materials=[PUPPET, *many],
        characters=CHARACTERS,
        needs=[FarmNeed("char-b", PUPPET.page_id, 6)],
    )
    assert len(page.blocks) <= MAX_DAILY_BLOCKS < 100
    assert page.blocks[-2].text == "Map"
    assert page.blocks[-1] == PageBlock("embed", url=MAP_URL)
    assert "Weekly" in texts(page.blocks)
    assert "Parametric Transformer: ready" in texts(page.blocks)
    assert any(
        text.startswith("And ") and text.endswith(" more in Materials.")
        for text in texts(page.blocks)
    )
    todo_keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert len(todo_keys) == len(set(todo_keys))


def test_big_numbers_get_separators(clock: Clock) -> None:
    mora = FarmMaterial(
        "m-mora", "Mora", "Mora", source="Ley Line", farm_days=EVERY_DAY, short_by=2587125
    )
    page = build_daily(clock, NOW, notes=None, materials=[mora], characters=(), needs=())
    assert (
        "Ley Line — Mora: 9 runs (180 resin, 4 Condensed + 1 regular) — Mora (2,587,125 short)."
        in texts(page.blocks)
    )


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
    assert callouts[0].text == (
        "Forsaken Rift (Mondstadt) — Teachings of Freedom · 1 run (20 resin, 1 regular) "
        "· for Fixture B, Fixture A"
    )
    assert callouts[0].key == "Forsaken Rift (Mondstadt)"


def test_daily_renders_budget_cap_overflow_deferred_weekly_and_leftover(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Nahida", priority=1, building=True),
        FarmCharacter("c2", "Furina", priority=2, building=True),
    )
    mats = (
        FarmMaterial(
            "w1",
            "Puppet Strings",
            "Weekly boss drop",
            source="Scaramouche",
            farm_days=EVERY_DAY,
            short_by=2,
            icon="https://example.invalid/w1.png",
        ),
        FarmMaterial(
            "w2",
            "Lightless Mass",
            "Weekly boss drop",
            source="All-Devouring Narwhal",
            farm_days=EVERY_DAY,
            short_by=1,
        ),
        FarmMaterial(
            "w3",
            "Daka's Bell",
            "Weekly boss drop",
            source="Apep",
            farm_days=EVERY_DAY,
            short_by=1,
        ),
        FarmMaterial(
            "w4",
            "Mudra",
            "Weekly boss drop",
            source="Raiden Shogun",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
    )
    needs = (
        FarmNeed("c1", "w1", 2),
        FarmNeed("c1", "w3", 1),
        FarmNeed("c2", "w2", 1),
        FarmNeed("c2", "w4", 2),
    )
    # Mon 08:00 server -> 20h = 72000s before reset; 50 missing = 24000s -> 100 resin overflow
    notes = replace(
        NOTES, current_resin=150, resin_full_in_seconds=50 * 480, weekly_discounts_left=3
    )
    page = build_daily(clock, MONDAY, notes=notes, materials=mats, characters=chars, needs=needs)
    all_texts = texts(page.blocks)
    assert (
        "Budget: 200 resin (150 now + 50 regen before reset; 5 Condensed). "
        "Caps before reset (~100 overflow if unspent)." in all_texts
    )
    assert (
        "Weekly boss — Scaramouche: 1 run (30 resin) — "
        "Puppet Strings (2 short), for Nahida." in all_texts
    )
    assert (
        "Deferred weekly bosses (not scheduled in 30-resin discounts): "
        "All-Devouring Narwhal." in all_texts
    )
    assert "Leftover: 110 resin (save or craft Condensed for tomorrow)." in all_texts
    callouts = [b for b in page.blocks if b.kind == "callout"]
    assert len(callouts) == 1
    assert callouts[0].text == "Scaramouche — Puppet Strings · 1 run (30 resin) · for Nahida"


def test_sunday_multi_family_domain_aggregates_single_banner_and_unique_todo_keys(
    clock: Clock,
) -> None:
    sunday = datetime(2026, 11, 29, 0, 0, tzinfo=UTC)
    chars = (
        FarmCharacter("c1", "Diluc", priority=1, building=True),
        FarmCharacter("c2", "Kaeya", priority=2, building=True),
    )
    mats = (
        FarmMaterial(
            "wm1",
            "Tile of Decarabian's Tower",
            "Weapon material",
            source="Cecilia Garden",
            region="Mondstadt",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=8,  # ceil(8/2) = 4 runs (80 resin, 2 Condensed)
            icon="https://example.invalid/cecilia1.png",
        ),
        FarmMaterial(
            "wm2",
            "Boreal Wolf's Milk Tooth",
            "Weapon material",
            source="Cecilia Garden",
            region="Mondstadt",
            farm_days=("Tue", "Fri", "Sun"),
            short_by=2,  # ceil(2/2) = 1 run (20 resin, 1 regular)
            icon="https://example.invalid/cecilia2.png",
        ),
    )
    needs = (FarmNeed("c1", "wm1", 8), FarmNeed("c2", "wm2", 2))
    page = build_daily(
        clock,
        sunday,
        notes=replace(NOTES, current_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    callouts = [b for b in page.blocks if b.kind == "callout"]
    assert len(callouts) == 1
    assert callouts[0].key == "Cecilia Garden (Mondstadt)"
    assert callouts[0].icon == "https://example.invalid/cecilia1.png"
    assert callouts[0].text == (
        "Cecilia Garden (Mondstadt) — Tile of Decarabian's Tower, Boreal Wolf's Milk Tooth · "
        "5 runs (100 resin, 2 Condensed + 1 regular) · for Diluc, Kaeya"
    )
    todo_keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert "Cecilia Garden — Mon/Thu" in todo_keys
    assert "Cecilia Garden — Tue/Fri" in todo_keys
    assert len(todo_keys) == len(set(todo_keys))


def test_artifact_domain_step_and_team_forwarding_in_build_daily(clock: Clock) -> None:
    domains = ArtifactDomainMap(
        (
            ArtifactDomain(
                domain="Momiji-Dyed Court",
                region="Inazuma",
                sets=("Emblem of Severed Fate", "Shimenawa's Reminiscence"),
            ),
        )
    )
    ambr = AmbrData(
        version="72f1",
        avatars={},
        weapons={},
        artifact_sets={
            15020: AmbrArtifactSet(
                15020, "Emblem of Severed Fate", "https://example.invalid/emblem.png"
            ),
        },
        domains_by_item={},
    )
    chars = (
        FarmCharacter(
            "c1",
            "Xiangling",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Emblem of Severed Fate",
        ),
        FarmCharacter(
            "c2",
            "Xingqiu",
            priority=2,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Emblem of Severed Fate",
        ),
    )
    teams = (FarmTeam("t1", "National", "national", active=True, member_pages=("c1", "c2")),)
    page = build_daily(
        clock,
        NOW,
        notes=replace(NOTES, current_resin=160, resin_full_in_seconds=40 * 480),
        materials=(),
        characters=chars,
        needs=(),
        teams=teams,
        artifact_domains=domains,
        ambr_data=ambr,
    )
    assert len(page.resin_plan.steps) == 1
    assert page.resin_plan.unallocated_resin == 7  # 167 total -> 8 runs = 160 -> 7 leftover (<20)
    all_texts = texts(page.blocks)
    assert not any(t.startswith("Leftover:") for t in all_texts)
    assert (
        "Artifact — Momiji-Dyed Court: 8 runs (160 resin, 4 Condensed) — "
        "Emblem of Severed Fate, for Xiangling, Xingqiu." in all_texts
    )
    callouts = [b for b in page.blocks if b.kind == "callout"]
    assert len(callouts) == 1
    assert callouts[0].icon == "https://example.invalid/emblem.png"
    assert callouts[0].text == (
        "Momiji-Dyed Court (Inazuma) — Emblem of Severed Fate · "
        "8 runs (160 resin, 4 Condensed) · for Xiangling, Xingqiu"
    )


def test_colon_and_emdash_sanitization_and_global_todo_key_uniqueness(clock: Clock) -> None:
    mats = (
        FarmMaterial(
            "m-part-a",
            "Part: A",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=3,
        ),
        FarmMaterial(
            "m-part-b",
            "Part: B",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=4,
        ),
        FarmMaterial(
            "m-comm",
            "Commissions",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=1,
        ),
        FarmMaterial(
            "m-wb",
            "Weekly bosses",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
        FarmMaterial(
            "m-dom-a",
            "Teachings of Light",
            "Talent book",
            source="Domain — Alpha",
            region="Fontaine",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
            icon="https://example.invalid/dom-a.png",
        ),
        FarmMaterial(
            "m-dom-b",
            "Teachings of Equity",
            "Talent book",
            source="Domain — Beta",
            region="Fontaine",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
            icon="https://example.invalid/dom-b.png",
        ),
    )
    direct = farm_block(FarmItem(mats[0], (), None), clock, MONDAY)
    assert direct.key == "Part - A"

    page = build_daily(clock, MONDAY, notes=NOTES, materials=mats, characters=(), needs=())
    todo_keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert len(todo_keys) == len(set(todo_keys))
    assert "Part - A" in todo_keys
    assert "Part - B" in todo_keys
    assert "Commissions" in todo_keys
    assert "Commissions (2)" in todo_keys
    assert "Weekly bosses" in todo_keys
    assert "Weekly bosses (2)" in todo_keys

    callout_keys = [b.key for b in page.blocks if b.kind == "callout"]
    assert len(callout_keys) == 2
    assert len(callout_keys) == len(set(callout_keys))
    assert callout_keys == ["Domain - Alpha (Fontaine)", "Domain - Beta (Fontaine)"]


def test_high_overcap_resin_with_many_steps_and_overworld_stays_under_block_cap(
    clock: Clock,
) -> None:
    domain_mats = [
        FarmMaterial(
            f"d-{i}",
            f"Teachings of Book{i:02d}",
            "Talent book",
            source=f"Domain {i:02d}",
            region="Sumeru",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=10,
            icon=f"https://example.invalid/d-{i}.png",
        )
        for i in range(50)
    ]
    overworld_mats = [
        FarmMaterial(
            f"o-{i}",
            f"Specialty: {i:03d}",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=2,
        )
        for i in range(150)
    ]
    notes = replace(NOTES, current_resin=2000, max_resin=200, resin_full_in_seconds=0)
    page = build_daily(
        clock,
        MONDAY,
        notes=notes,
        materials=[*domain_mats, *overworld_mats],
        characters=(),
        needs=(),
    )
    assert len(page.resin_plan.steps) == 50
    assert len(page.blocks) <= MAX_DAILY_BLOCKS < 100
    all_texts = texts(page.blocks)
    assert "Weekly" in all_texts
    assert "Map" in all_texts
    assert page.blocks[-2].text == "Map"
    assert page.blocks[-1] == PageBlock("embed", url=MAP_URL)
    assert any(t.startswith("And ") and t.endswith(" more steps in Materials.") for t in all_texts)
    assert any(t.startswith("And ") and t.endswith(" more in Materials.") for t in all_texts)
    todo_keys = [b.key for b in page.blocks if b.kind == "to_do"]
    assert len(todo_keys) == len(set(todo_keys))
    callout_keys = [b.key for b in page.blocks if b.kind == "callout"]
    assert len(callout_keys) == len(set(callout_keys))
