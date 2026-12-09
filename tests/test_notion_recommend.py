"""The plan's Characters properties and Teams, against the in-memory fake Notion. No network."""

from __future__ import annotations

import asyncio
from typing import Any

from fake_notion import FakeNotion
from gplanner.notion.props import decode, encode, external_url
from gplanner.notion.recommend import (
    TeamsPlan,
    apply_recommendations,
    fetch_teams,
    pages_by_hoyo_id,
    plan_characters,
    plan_teams,
)
from gplanner.notion.repo import fetch_pages
from gplanner.notion.schema import CHARACTERS, CHARACTERS_PLAN, TEAMS
from gplanner.planner.recommend import TeamRecommendation

SYNC_1 = "2026-12-05T00:00:00+00:00"
SYNC_2 = "2026-12-05T01:00:00+00:00"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class NoSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def workspace() -> tuple[FakeNotion, str, str]:
    fake = FakeNotion()
    chars_ds = fake.add_source("Characters", CHARACTERS.expected_types())
    teams_ds = fake.add_source("Teams", TEAMS.expected_types())
    return fake, chars_ds, teams_ds


def add_character_page(fake: FakeNotion, chars_ds: str, hoyo_id: int, name: str) -> str:
    created = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": chars_ds},
            properties={"Name": encode("title", name), "HoYo ID": encode("number", hoyo_id)},
        )
    )
    return created["id"]


def add_team_page(fake: FakeNotion, teams_ds: str, key: str, name: str, **values: bool) -> str:
    properties: dict[str, Any] = {
        "Name": encode("title", name),
        "Team key": encode("rich_text", key),
    }
    properties.update({prop: encode("checkbox", v) for prop, v in values.items()})
    created = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties=properties,
        )
    )
    return created["id"]


def planned(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "Meta role": "On-Field DPS",
        "Meta tier": "S+",
        "Build status": "Building",
        "Build check": "Set OK · ER 130%/140%",
        "Recommended set": "4pc Crimson Witch",
        "Weapon target": "Staff of Homa (Lv 90)",
        "Building": True,
        "Priority": 1,
        "Target level": 90,
        "Target Normal": 9,
        "Target Skill": 9,
        "Target Burst": 8,
        "Manual override": False,
        "Ascended at cap": False,
    }
    values.update(overrides)
    return values


def team_rec(
    key: str = "fixture-vape",
    name: str = "Fixture Vaporize",
    *,
    member_hoyo_ids: tuple[int, ...] = (90000001, 90000002),
    readiness_pct: int = 75,
    active: bool = True,
    icon_url: str | None = "https://example.invalid/team-dps.png",
) -> TeamRecommendation:
    return TeamRecommendation(
        key=key,
        name=name,
        archetype="Vaporize",
        mode="abyss",
        meta_rank=1,
        usage_pct=42.5,
        meta_score_value=42.5,
        slots=(),
        member_hoyo_ids=member_hoyo_ids,
        exact_owned=len(member_hoyo_ids),
        effective_owned=len(member_hoyo_ids),
        readiness_pct=readiness_pct,
        is_ready=False,
        active=active,
        notes="Strong single-target team",
        icon_url=icon_url,
    )


def page_value(page: dict[str, Any], prop: str) -> Any:
    return decode(page["properties"][prop])


def test_pages_by_hoyo_id_skips_blank_rows_and_warns_on_duplicates() -> None:
    fake, chars_ds, _ = workspace()
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": chars_ds},
            properties={"Name": encode("title", "Notes row")},
        )
    )
    first = add_character_page(fake, chars_ds, 90000001, "Fixture A")
    add_character_page(fake, chars_ds, 90000002, "Fixture B")
    add_character_page(fake, chars_ds, 90000001, "Fixture A again")

    by_id, warnings = pages_by_hoyo_id(run(fetch_pages(fake, chars_ds)))
    assert set(by_id) == {90000001, 90000002}
    assert by_id[90000001]["id"] == first
    assert len(warnings) == 1 and "90000001" in warnings[0]


def test_character_plan_values_are_written_and_a_notion_edit_is_overwritten() -> None:
    fake, chars_ds, teams_ds = workspace()
    auto = add_character_page(fake, chars_ds, 90000001, "Fixture Auto")
    manual = add_character_page(fake, chars_ds, 90000002, "Fixture Manual")
    desired = {
        90000001: planned(),
        90000002: planned(
            **{"Manual override": True, "Ascended at cap": True, "Priority": 5, "Target level": 80}
        ),
        # No page yet (the roster sync creates it): skipped quietly.
        90000003: planned(),
    }
    names = {90000001: "Fixture Auto", 90000002: "Fixture Manual", 90000003: "New"}

    def plan(synced_at: str):
        by_id, _ = pages_by_hoyo_id(run(fetch_pages(fake, chars_ds)))
        return plan_characters(desired, names, by_id, synced_at)

    first = plan(SYNC_1)
    assert first.warnings == ()
    fake.calls.clear()
    run(apply_recommendations(fake, teams_ds, first, TeamsPlan(), sleep=NoSleep()))
    for method, payload in fake.writes():
        assert method == "pages.update"
        assert set(payload["properties"]) <= CHARACTERS_PLAN | {"Last synced"}

    manual_page = fake.pages_by_id[manual]
    assert page_value(manual_page, "Manual override") is True
    assert page_value(manual_page, "Ascended at cap") is True
    assert page_value(manual_page, "Priority") == 5
    assert page_value(fake.pages_by_id[auto], "Target Skill") == 9
    assert page_value(fake.pages_by_id[auto], "Last synced") == SYNC_1

    # Nothing new: no writes.
    second = plan(SYNC_2)
    assert second.writes == () and second.unchanged == 2

    # Someone unticks Building in Notion: the next run puts it back.
    fake.set_property(auto, "Building", encode("checkbox", False))
    third = plan(SYNC_2)
    (update,) = third.updates
    assert dict(update.changes) == {"Building": (False, True)}
    run(apply_recommendations(fake, teams_ds, third, TeamsPlan(), sleep=NoSleep()))
    assert page_value(fake.pages_by_id[auto], "Building") is True


def test_teams_follow_the_plan_and_the_apps_pins() -> None:
    fake, chars_ds, teams_ds = workspace()
    c1 = add_character_page(fake, chars_ds, 90000001, "Fixture A")
    c2 = add_character_page(fake, chars_ds, 90000002, "Fixture B")
    stale = add_team_page(
        fake, teams_ds, "old-team", "Old Team", Active=True, **{"Manual override": True}
    )
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={"Name": encode("title", "A row with no key")},
        )
    )
    by_id, _ = pages_by_hoyo_id(run(fetch_pages(fake, chars_ds)))
    recs = [
        team_rec("fixture-vape", "Fixture Vaporize"),
        team_rec("fixture-bench", "Fixture Bench", member_hoyo_ids=(90000001,), active=False),
    ]

    def plan():
        return plan_teams(recs, run(fetch_teams(fake, teams_ds)), by_id, pinned={"fixture-bench"})

    first = plan()
    assert len(first.creates) == 2
    assert len(first.updates) == 1  # the team that dropped out of the plan
    fake.calls.clear()
    run(
        apply_recommendations(
            fake, teams_ds, plan_characters({}, {}, {}, SYNC_1), first, sleep=NoSleep()
        )
    )

    pages = {page_value(p, "Team key"): p for p in run(fetch_teams(fake, teams_ds))}
    vape, bench = pages["fixture-vape"], pages["fixture-bench"]
    assert page_value(vape, "Active") is True
    assert page_value(vape, "Manual override") is False
    assert set(page_value(vape, "Members")) == {c1.replace("-", ""), c2.replace("-", "")}
    assert external_url(vape.get("icon")) == "https://example.invalid/team-dps.png"
    assert page_value(bench, "Active") is False
    assert page_value(bench, "Manual override") is True
    # Out of the plan: switched off and unpinned.
    assert page_value(fake.pages_by_id[stale], "Active") is False
    assert page_value(fake.pages_by_id[stale], "Manual override") is False

    # Nothing new: no writes.
    assert plan().writes == ()

    # A pin or tick made in Notion is overwritten.
    fake.set_property(vape["id"], "Active", encode("checkbox", False))
    fake.set_property(vape["id"], "Manual override", encode("checkbox", True))
    (update,) = plan().updates
    assert dict(update.changes) == {"Active": (False, True), "Manual override": (True, False)}


def test_apply_recommendations_paces_writes() -> None:
    fake, chars_ds, teams_ds = workspace()
    add_character_page(fake, chars_ds, 90000001, "Fixture A")
    add_character_page(fake, chars_ds, 90000002, "Fixture B")
    by_id, _ = pages_by_hoyo_id(run(fetch_pages(fake, chars_ds)))

    char_plan = plan_characters(
        {90000001: planned(), 90000002: planned(Priority=2)},
        {90000001: "Fixture A", 90000002: "Fixture B"},
        by_id,
        SYNC_1,
    )
    teams_plan = plan_teams(
        [team_rec("team-1", "Team 1"), team_rec("team-2", "Team 2", member_hoyo_ids=(90000001,))],
        [],
        by_id,
    )
    sleep = NoSleep()
    run(apply_recommendations(fake, teams_ds, char_plan, teams_plan, sleep=sleep))

    assert len(char_plan.writes) + len(teams_plan.writes) == 4
    assert sleep.delays == [0.35, 0.35, 0.35]
