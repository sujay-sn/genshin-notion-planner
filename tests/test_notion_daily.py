"""Daily Log sync (notion/daily.py) against the in-memory fake. No network."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from fake_notion import FakeNotion
from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import DailyNotes, FarmCharacter, FarmMaterial, FarmNeed, FarmTeam
from gplanner.notion.daily import (
    apply_daily,
    fetch_blocks,
    plan_daily,
    read_farm,
    read_teams,
)
from gplanner.notion.props import external_url
from gplanner.notion.schema import DAILY
from gplanner.planner.daily import DailyPage, build_daily

NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)  # Thursday on the server
LATER = datetime(2026, 11, 26, 19, 40, tzinfo=UTC)
EVERY_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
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
CHARACTERS = [FarmCharacter("char-a", "Fixture A", 1)]
GLAZE = FarmMaterial(
    "m-glaze", "Glaze Lily", "Local specialty", region="Liyue", farm_days=EVERY_DAY, short_by=18
)
COR = FarmMaterial(
    "m-cor", "Cor Lapis", "Local specialty", region="Liyue", farm_days=EVERY_DAY, short_by=4
)
NEEDS = [FarmNeed("char-a", "m-glaze", 18), FarmNeed("char-a", "m-cor", 4)]


async def no_sleep(seconds: float) -> None:
    return None


@pytest.fixture
def clock() -> Clock:
    return Clock(Settings.load({}))


@pytest.fixture
def fake() -> FakeNotion:
    notion = FakeNotion()
    notion.add_source("Daily Log", DAILY.expected_types())
    return notion


def ds_id(fake: FakeNotion) -> str:
    (source,) = fake.sources
    return source


def page_for(clock: Clock, now: datetime = NOW, **overrides: Any) -> DailyPage:
    args: dict[str, Any] = {
        "notes": NOTES,
        "materials": [GLAZE],
        "characters": CHARACTERS,
        "needs": NEEDS,
    }
    args.update(overrides)
    return build_daily(clock, now, **args)


def sync(fake: FakeNotion, clock: Clock, page: DailyPage, map_block_id: str | None = None):
    """One daily run: read, plan, write. Returns the plan."""

    async def run() -> Any:
        source = ds_id(fake)
        pages = (await fake.data_sources.query(data_source_id=source))["results"]
        matches = [
            p
            for p in pages
            if (p["properties"]["Server day"]["date"] or {}).get("start")
            == page.server_day.isoformat()
        ]
        blocks = await fetch_blocks(fake, matches[0]["id"]) if len(matches) == 1 else None
        plan = plan_daily(
            page,
            pages,
            blocks,
            clock=clock,
            synced_at="2026-11-26T19:00:00+00:00",
            map_block_id=map_block_id,
        )
        await apply_daily(fake, source, plan, sleep=no_sleep)
        return plan

    return asyncio.run(run())


def only_page(fake: FakeNotion) -> dict[str, Any]:
    (page,) = [p for p in fake.pages_by_id.values() if not p.get("in_trash")]
    return page


def body_texts(fake: FakeNotion, page_id: str) -> list[str]:
    texts = []
    for block in fake.visible_blocks(page_id):
        body = block[block["type"]]
        texts.append("".join(part["plain_text"] for part in body.get("rich_text", [])))
    return texts


def todo(fake: FakeNotion, page_id: str, key: str) -> dict[str, Any]:
    for block in fake.visible_blocks(page_id):
        if block["type"] == "to_do":
            text = "".join(p["plain_text"] for p in block["to_do"]["rich_text"])
            if text.startswith(key):
                return block
    raise AssertionError(f"no to-do {key}")


def test_first_run_creates_the_page_in_one_request(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    ((method, payload),) = fake.writes()
    assert method == "pages.create"
    assert set(payload["properties"]) == {
        "Title",
        "Server day",
        "Kind",
        "Resin at sync",
        "Resin full at",
        "Commissions",
        "Weekly boss discounts left",
        "Synced at",
    }
    page = only_page(fake)
    assert page["properties"]["Title"]["title"][0]["plain_text"] == "Thu 26 Nov"
    texts = body_texts(fake, page["id"])
    assert texts[0] == "Server: Thursday. Next reset 3:00 PM."
    assert "Glaze Lily: 18 short, for Fixture A. Liyue." in texts
    assert fake.visible_blocks(page["id"])[-1]["type"] == "embed"


def test_second_run_with_nothing_new_writes_nothing(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    before = len(fake.writes())
    plan = sync(fake, clock, page_for(clock))
    assert not plan.writes
    assert len(fake.writes()) == before


def test_times_read_back_in_another_form_count_as_unchanged(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page = only_page(fake)
    # Notion reads times back with milliseconds, and may use another offset.
    fake.set_property(page["id"], "Resin full at", {"date": {"start": "2026-11-27T05:40:00.000Z"}})
    assert not sync(fake, clock, page_for(clock)).writes


def test_resin_going_up_edits_blocks_in_place_and_keeps_ticks(
    fake: FakeNotion, clock: Clock
) -> None:
    sync(fake, clock, page_for(clock))
    page_id = only_page(fake)["id"]
    commissions = todo(fake, page_id, "Commissions")
    commissions["to_do"]["checked"] = True  # you ticked it
    before = len(fake.writes())

    later = page_for(clock, LATER, notes=replace(NOTES, current_resin=125))
    plan = sync(fake, clock, later)

    assert plan.body.insert == () and plan.body.trash == ()
    methods = [m for m, _ in fake.writes()[before:]]
    assert (
        methods.count("blocks.update") == 3
    )  # the resin line, the Spend resin to-do, and the Budget summary
    assert methods[-1] == "pages.update"
    for method, payload in fake.writes()[before:]:
        if method == "blocks.update":
            assert "checked" not in payload.get("to_do", {})
    assert todo(fake, page_id, "Commissions")["to_do"]["checked"] is True
    assert todo(fake, page_id, "Spend resin")["to_do"]["rich_text"][0]["plain_text"] == (
        "Spend resin: 125/200"
    )
    assert any(
        t.startswith("Budget: 127 resin (125 now + 2 regen") for t in body_texts(fake, page_id)
    )
    assert not sync(fake, clock, later).writes


def test_new_material_rewrites_the_body_and_carries_ticks(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page_id = only_page(fake)["id"]
    todo(fake, page_id, "Glaze Lily")["to_do"]["checked"] = True
    # Something of yours below the map.
    fake.children[page_id].append(
        {
            "id": "yours",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"plain_text": "My own note", "href": None}]},
        }
    )
    old_ids = [b["id"] for b in fake.visible_blocks(page_id)][:-1]

    plan = sync(fake, clock, page_for(clock, materials=[GLAZE, COR]))

    assert set(plan.body.trash) == set(old_ids)
    texts = body_texts(fake, page_id)
    assert texts[-1] == "My own note"
    assert "Cor Lapis: 4 short, for Fixture A. Liyue." in texts
    assert todo(fake, page_id, "Glaze Lily")["to_do"]["checked"] is True
    assert todo(fake, page_id, "Cor Lapis")["to_do"]["checked"] is False
    assert fake.block("yours").get("in_trash") is None
    assert not sync(fake, clock, page_for(clock, materials=[GLAZE, COR])).writes


def test_rewrite_that_stopped_halfway_is_tidied_up(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page_id = only_page(fake)["id"]
    # Simulate a run that inserted the new blocks but crashed before trashing the old.
    new_page = page_for(clock, materials=[GLAZE, COR])
    plan = sync(fake, clock, new_page)
    for block_id in plan.body.trash:
        fake.block(block_id)["in_trash"] = False

    sync(fake, clock, new_page)
    texts = body_texts(fake, page_id)
    assert texts.count("Server: Thursday. Next reset 3:00 PM.") == 1
    assert not sync(fake, clock, new_page).writes


def test_no_map_block_leaves_the_body_alone(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page_id = only_page(fake)["id"]
    fake.visible_blocks(page_id)[-1]["in_trash"] = True  # you deleted the map
    before = len(fake.writes())

    plan = sync(fake, clock, page_for(clock, LATER, notes=replace(NOTES, current_resin=125)))

    assert plan.warnings and "no map block" in plan.warnings[0]
    assert [m for m, _ in fake.writes()[before:]] == ["pages.update"]


def test_synced_map_block_and_switching_to_it(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock, map_block_id="map-original"), map_block_id="map-original")
    page_id = only_page(fake)["id"]
    last = fake.visible_blocks(page_id)[-1]
    assert last["type"] == "synced_block"
    assert last["synced_block"]["synced_from"]["block_id"] == "map-original"
    assert not sync(
        fake, clock, page_for(clock, map_block_id="map-original"), map_block_id="map-original"
    ).writes

    # Unsetting NOTION_MAP_BLOCK_ID swaps the synced copy for a plain embed.
    sync(fake, clock, page_for(clock), map_block_id=None)
    assert fake.visible_blocks(page_id)[-1]["type"] == "embed"
    assert not sync(fake, clock, page_for(clock), map_block_id=None).writes


def test_failed_notes_keep_the_last_resin_values(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    before = len(fake.writes())
    sync(fake, clock, page_for(clock, LATER, notes=None))
    updates = [p for m, p in fake.writes()[before:] if m == "pages.update"]
    for payload in updates:
        assert not {"Resin at sync", "Resin full at", "Commissions"} & set(payload["properties"])
    page = only_page(fake)
    assert page["properties"]["Resin at sync"]["number"] == 120


def test_two_pages_for_the_day_are_left_alone(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page = only_page(fake)
    asyncio.run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": ds_id(fake)},
            properties={
                "Server day": {"date": {"start": "2026-11-26"}},
                "Kind": {"select": {"name": "Daily"}},
            },
        )
    )
    before = len(fake.writes())
    plan = sync(fake, clock, page_for(clock, LATER))
    assert plan.skipped and "2 Daily Log pages" in plan.warnings[0]
    assert len(fake.writes()) == before
    assert page["id"]


def test_your_notes_are_never_written(fake: FakeNotion, clock: Clock) -> None:
    sync(fake, clock, page_for(clock))
    page_id = only_page(fake)["id"]
    fake.set_property(page_id, "Notes", {"rich_text": [{"text": {"content": "mine"}}]})
    sync(fake, clock, page_for(clock, LATER, notes=replace(NOTES, current_resin=150)))
    for method, payload in fake.writes():
        if method.startswith("pages."):
            assert "Notes" not in payload.get("properties", {})
    assert only_page(fake)["properties"]["Notes"]["rich_text"][0]["plain_text"] == "mine"


def test_read_farm_reads_formulas_and_relations() -> None:
    characters = [
        {
            "id": "aaaa-1",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Fixture A"}]},
                "Priority": {"type": "number", "number": 2},
            },
        },
        {
            "id": "aaaa-2",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Fixture B"}]},
                "Priority": {"type": "number", "number": 1},
                "HoYo ID": {"type": "number", "number": 10000073},
                "Building": {"type": "checkbox", "checkbox": False},
                "Build status": {"type": "select", "select": {"name": "Needs Artifacts"}},
                "Recommended set": {
                    "type": "rich_text",
                    "rich_text": [{"plain_text": "4pc Deepwood Memories"}],
                },
                "Build check": {
                    "type": "rich_text",
                    "rich_text": [{"plain_text": "Set OK · ER 160%/160%"}],
                },
            },
        },
    ]
    materials = [
        {
            "id": "bbbb-1",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Glaze Lily"}]},
                "HoYo item ID": {"type": "number", "number": 100030},
                "Type": {"type": "select", "select": {"name": "Local specialty"}},
                "Source": {"type": "rich_text", "rich_text": []},
                "Region": {"type": "select", "select": {"name": "Liyue"}},
                "Farm days": {"type": "multi_select", "multi_select": [{"name": "Thu"}]},
                "Resin cost": {"type": "number", "number": 0},
                "Map link": {"type": "url", "url": None},
                "Short by": {"type": "formula", "formula": {"type": "number", "number": 18}},
                "Back at": {
                    "type": "formula",
                    "formula": {"type": "date", "date": {"start": "2026-11-26"}},
                },
            },
        },
        {
            "id": "bbbb-2",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Fixture Drop"}]},
                "Type": {"type": "select", "select": None},
                "Short by": {"type": "formula", "formula": {"type": "number", "number": None}},
                "Back at": {"type": "formula", "formula": {"type": "date", "date": None}},
            },
        },
    ]
    needs = [
        {
            "id": "cccc-1",
            "properties": {
                "Character": {"type": "relation", "relation": [{"id": "aaaa-1"}]},
                "Material": {"type": "relation", "relation": [{"id": "bbbb-1"}]},
                "Quantity": {"type": "number", "number": 18},
            },
        }
    ]
    chars, mats, need_rows = read_farm(characters, materials, needs)
    assert chars[0] == FarmCharacter("aaaa1", "Fixture A", 2, building=True)
    assert chars[1] == FarmCharacter(
        "aaaa2",
        "Fixture B",
        1,
        hoyo_id=10000073,
        building=False,
        build_status="Needs Artifacts",
        recommended_set="4pc Deepwood Memories",
        build_check="Set OK · ER 160%/160%",
    )
    assert mats[0] == FarmMaterial(
        "bbbb1",
        "Glaze Lily",
        "Local specialty",
        region="Liyue",
        farm_days=("Thu",),
        short_by=18,
        back_at="2026-11-26",
        item_id=100030,
        resin_cost=0,
    )
    assert (
        mats[1].type,
        mats[1].short_by,
        mats[1].back_at,
        mats[1].item_id,
        mats[1].resin_cost,
    ) == (
        "Unclassified",
        None,
        None,
        None,
        None,
    )
    assert need_rows == [FarmNeed("aaaa1", "bbbb1", 18)]


def test_read_teams_reads_properties_and_bare_member_ids() -> None:
    pages = [
        {
            "id": "tttt-1",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Nahida Hyperbloom"}]},
                "Team key": {
                    "type": "rich_text",
                    "rich_text": [{"plain_text": " nahida-hyperbloom "}],
                },
                "Active": {"type": "checkbox", "checkbox": True},
                "Members": {
                    "type": "relation",
                    "relation": [{"id": "char-2"}, {"id": "char-1-a"}],
                },
                "Readiness %": {"type": "number", "number": 84},
                "Archetype": {"type": "select", "select": {"name": "Hyperbloom"}},
                "Notes": {"type": "rich_text", "rich_text": [{"plain_text": "Core Abyss"}]},
            },
        },
        {
            "id": "tttt-2",
            "properties": {
                "Name": {"type": "title", "title": []},
                "Team key": {"type": "rich_text", "rich_text": []},
                "Active": {"type": "checkbox", "checkbox": False},
                "Members": {"type": "relation", "relation": []},
                "Readiness %": {"type": "number", "number": None},
                "Archetype": {"type": "select", "select": None},
                "Notes": {"type": "rich_text", "rich_text": []},
            },
        },
    ]
    teams = read_teams(pages)
    assert teams == [
        FarmTeam(
            page_id="tttt1",
            name="Nahida Hyperbloom",
            team_key="nahida-hyperbloom",
            active=True,
            member_pages=("char1a", "char2"),
            readiness_pct=84,
            archetype="Hyperbloom",
            notes="Core Abyss",
        ),
        FarmTeam(
            page_id="tttt2",
            name="(untitled)",
            team_key="",
            active=False,
            member_pages=(),
            readiness_pct=None,
            archetype="",
            notes="",
        ),
    ]


def test_daily_page_visuals_and_domain_callout_round_trip(fake: FakeNotion, clock: Clock) -> None:
    chars = [
        FarmCharacter(
            "char-a",
            "Fixture A",
            1,
            icon="https://example.invalid/a-icon.png",
            cover="https://example.invalid/a-cover.png",
        )
    ]
    book = FarmMaterial(
        "m-book",
        "Teachings of Freedom",
        "Talent book",
        source="Forsaken Rift",
        region="Mondstadt",
        farm_days=("Thu", "Sun"),
        short_by=9,
        icon="https://example.invalid/book.png",
    )
    page = page_for(
        clock,
        materials=[book],
        characters=chars,
        needs=[FarmNeed("char-a", "m-book", 9)],
    )
    sync(fake, clock, page)
    created = only_page(fake)
    assert external_url(created.get("icon")) == "https://example.invalid/a-icon.png"
    assert external_url(created.get("cover")) == "https://example.invalid/a-cover.png"
    callouts = [b for b in fake.visible_blocks(created["id"]) if b["type"] == "callout"]
    assert len(callouts) == 1
    assert external_url(callouts[0]["callout"].get("icon")) == "https://example.invalid/book.png"

    writes_before = len(fake.writes())
    plan = sync(fake, clock, page)
    assert not plan.writes
    assert len(fake.writes()) == writes_before


def test_m10_resin_plan_and_overworld_preserve_ticks_and_user_blocks(
    fake: FakeNotion, clock: Clock
) -> None:
    book = FarmMaterial(
        "m-book",
        "Teachings of Freedom",
        "Talent book",
        source="Forsaken Rift",
        region="Mondstadt",
        farm_days=("Thu", "Sun"),
        short_by=9,
        icon="https://example.invalid/book.png",
    )
    initial = page_for(
        clock,
        materials=[book, GLAZE],
        needs=[FarmNeed("char-a", "m-book", 9), FarmNeed("char-a", "m-glaze", 18)],
    )
    sync(fake, clock, initial)
    page_id = only_page(fake)["id"]
    todo(fake, page_id, "Forsaken Rift — Freedom")["to_do"]["checked"] = True
    todo(fake, page_id, "Glaze Lily")["to_do"]["checked"] = True
    fake.set_property(page_id, "Notes", {"rich_text": [{"text": {"content": "My daily note"}}]})
    fake.children[page_id].append(
        {
            "id": "user-block-below-map",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"plain_text": "Keep me below map", "href": None}]},
        }
    )

    # Resin changes in place: ticks and user blocks stay intact, Notes never written.
    later = page_for(
        clock,
        LATER,
        notes=replace(NOTES, current_resin=140),
        materials=[book, GLAZE],
        needs=[FarmNeed("char-a", "m-book", 9), FarmNeed("char-a", "m-glaze", 18)],
    )
    in_place = sync(fake, clock, later)
    assert in_place.body.insert == ()
    assert todo(fake, page_id, "Forsaken Rift — Freedom")["to_do"]["checked"] is True
    assert todo(fake, page_id, "Glaze Lily")["to_do"]["checked"] is True
    assert body_texts(fake, page_id)[-1] == "Keep me below map"

    # Adding a new overworld item rewrites the body, carries ticks, preserves below-map blocks.
    rewritten = page_for(
        clock,
        LATER,
        notes=replace(NOTES, current_resin=140),
        materials=[book, GLAZE, COR],
        needs=[
            FarmNeed("char-a", "m-book", 9),
            FarmNeed("char-a", "m-glaze", 18),
            FarmNeed("char-a", "m-cor", 4),
        ],
    )
    rewrite_plan = sync(fake, clock, rewritten)
    assert rewrite_plan.body.insert
    assert todo(fake, page_id, "Forsaken Rift — Freedom")["to_do"]["checked"] is True
    assert todo(fake, page_id, "Glaze Lily")["to_do"]["checked"] is True
    assert todo(fake, page_id, "Cor Lapis")["to_do"]["checked"] is False
    assert body_texts(fake, page_id)[-1] == "Keep me below map"
    assert fake.block("user-block-below-map").get("in_trash") is None
    for method, payload in fake.writes():
        if method.startswith("pages."):
            assert "Notes" not in payload.get("properties", {})
    assert only_page(fake)["properties"]["Notes"]["rich_text"][0]["plain_text"] == "My daily note"

    # Repeat run writes nothing.
    writes_before = len(fake.writes())
    assert not sync(fake, clock, rewritten).writes
    assert len(fake.writes()) == writes_before
