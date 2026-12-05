"""Recommendation and Teams sync against the in-memory fake Notion. No network."""

from __future__ import annotations

import asyncio
from typing import Any

from gplanner.planner.recommend import (
    CharacterEvaluation,
    ManualCharacterOverride,
    TeamRecommendation,
)

from fake_notion import FakeNotion
from gplanner.models import TalentTargets
from gplanner.notion.props import decode, encode, external_url
from gplanner.notion.recommend import (
    apply_recommendations,
    fetch_teams,
    plan_character_recommendations,
    plan_teams,
    read_character_overrides,
    read_team_overrides,
)
from gplanner.notion.repo import fetch_pages
from gplanner.notion.schema import (
    CHARACTERS,
    CHARACTERS_AUTOPILOT,
    CHARACTERS_USER_OWNED,
    TEAMS,
)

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


def add_character_page(
    fake: FakeNotion,
    chars_ds: str,
    hoyo_id: int,
    name: str,
    *,
    manual_override: bool = False,
    building: bool = False,
    priority: int | None = None,
    ascended_at_cap: bool = False,
    target_level: int | None = None,
    target_talents: tuple[int | None, int | None, int | None] = (None, None, None),
) -> str:
    props: dict[str, Any] = {
        "Name": encode("title", name),
        "HoYo ID": encode("number", hoyo_id),
        "Manual override": encode("checkbox", manual_override),
        "Building": encode("checkbox", building),
        "Ascended at cap": encode("checkbox", ascended_at_cap),
    }
    if priority is not None:
        props["Priority"] = encode("number", priority)
    if target_level is not None:
        props["Target level"] = encode("number", target_level)
    for slot_prop, val in zip(
        ("Target Normal", "Target Skill", "Target Burst"), target_talents, strict=True
    ):
        if val is not None:
            props[slot_prop] = encode("number", val)
    created = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": chars_ds},
            properties=props,
        )
    )
    return created["id"]


def evaluation(
    hoyo_id: int = 90000001,
    name: str = "Fixture A",
    *,
    in_meta: bool = True,
    meta_role: str | None = "On-Field DPS",
    meta_tier: str | None = "S+",
    build_status: str = "Building",
    build_check: str = "Set OK · Main stats OK · ER 130%/140%",
    recommended_set: str = "4pc Crimson Witch",
    weapon_target: str = "Staff of Homa / Dragon's Bane (Lv 90)",
    target_level: int | None = 90,
    target_talents: TalentTargets | None = None,
    building: bool = True,
    priority: int | None = 1,
    manual_override: bool = False,
) -> CharacterEvaluation:
    return CharacterEvaluation(
        hoyo_id=hoyo_id,
        name=name,
        in_meta=in_meta,
        meta_role=meta_role,
        meta_tier=meta_tier,
        build_status=build_status,
        build_check=build_check,
        recommended_set=recommended_set,
        weapon_target=weapon_target,
        valid_weapons=(),
        filtered_weapons=(),
        target_level=target_level,
        target_talents=target_talents or TalentTargets(9, 9, 8),
        weapon_level_ready=False,
        guaranteed_ready=False,
        artifacts_ready=False,
        readiness_score=0.5,
        building=building,
        priority=priority,
        manual_override=manual_override,
    )


def team_rec(
    key: str = "fixture-vape",
    name: str = "Fixture Vaporize",
    *,
    archetype: str = "Vaporize",
    mode: str = "abyss",
    meta_rank: int = 1,
    usage_pct: float | None = 42.5,
    member_hoyo_ids: tuple[int, ...] = (90000001, 90000002),
    readiness_pct: int = 75,
    is_ready: bool = False,
    active: bool = True,
    notes: str = "Strong single-target team",
    icon_url: str | None = "https://example.invalid/team-dps.png",
) -> TeamRecommendation:
    return TeamRecommendation(
        key=key,
        name=name,
        archetype=archetype,
        mode=mode,
        meta_rank=meta_rank,
        usage_pct=usage_pct,
        meta_score_value=usage_pct if usage_pct is not None else float(meta_rank),
        slots=(),
        member_hoyo_ids=member_hoyo_ids,
        exact_owned=len(member_hoyo_ids),
        effective_owned=len(member_hoyo_ids),
        readiness_pct=readiness_pct,
        is_ready=is_ready,
        active=active,
        notes=notes,
        icon_url=icon_url,
    )


def page_value(page: dict[str, Any], prop: str) -> Any:
    return decode(page["properties"][prop])


def test_read_character_overrides_handles_blanks_duplicates_and_manual_rows() -> None:
    fake, chars_ds, _ = workspace()
    # Blank HoYo ID row -> ignored without warning.
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": chars_ds},
            properties={"Name": encode("title", "Notes row")},
        )
    )
    add_character_page(
        fake,
        chars_ds,
        90000001,
        "Fixture A",
        manual_override=True,
        building=True,
        target_level=85,
        target_talents=(6, 9, 8),
    )
    add_character_page(fake, chars_ds, 90000002, "Fixture B", manual_override=False, building=True)
    # Duplicate HoYo ID row -> warns and skips duplicate.
    add_character_page(fake, chars_ds, 90000001, "Fixture A Dup", manual_override=False)

    pages_by_id, overrides, warnings = read_character_overrides(run(fetch_pages(fake, chars_ds)))

    assert set(pages_by_id) == {90000001, 90000002}
    assert overrides == {
        90000001: ManualCharacterOverride(
            building=True,
            target_level=85,
            target_talents=TalentTargets(6, 9, 8),
        )
    }
    assert len(warnings) == 1
    assert "90000001" in warnings[0]


def test_read_team_overrides_ignores_blanks_and_separates_forced_states() -> None:
    fake, _, teams_ds = workspace()
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={"Name": encode("title", "Blank team row")},
        )
    )
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={
                "Name": encode("title", "Forced Active"),
                "Team key": encode("rich_text", "team-a"),
                "Manual override": encode("checkbox", True),
                "Active": encode("checkbox", True),
            },
        )
    )
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={
                "Name": encode("title", "Forced Inactive"),
                "Team key": encode("rich_text", "team-b"),
                "Manual override": encode("checkbox", True),
                "Active": encode("checkbox", False),
            },
        )
    )
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={
                "Name": encode("title", "Auto Team"),
                "Team key": encode("rich_text", "team-c"),
                "Manual override": encode("checkbox", False),
                "Active": encode("checkbox", True),
            },
        )
    )
    for idx in range(2):
        run(
            fake.pages.create(
                parent={"type": "data_source_id", "data_source_id": teams_ds},
                properties={
                    "Name": encode("title", f"Dup {idx}"),
                    "Team key": encode("rich_text", "team-dup"),
                    "Manual override": encode("checkbox", True),
                    "Active": encode("checkbox", True),
                },
            )
        )

    by_key, forced_active, forced_inactive, warnings = read_team_overrides(
        run(fetch_teams(fake, teams_ds))
    )

    assert set(by_key) == {"team-a", "team-b", "team-c", "team-dup"}
    assert forced_active == {"team-a"}
    assert forced_inactive == {"team-b"}
    assert len(warnings) == 1
    assert "team-dup" in warnings[0]


def test_character_recommendations_respect_manual_override_and_are_idempotent() -> None:
    fake, chars_ds, teams_ds = workspace()
    auto_page_id = add_character_page(fake, chars_ds, 90000001, "Fixture Auto")
    manual_page_id = add_character_page(
        fake,
        chars_ds,
        90000002,
        "Fixture Manual",
        manual_override=True,
        building=True,
        priority=99,
        ascended_at_cap=True,
        target_level=80,
        target_talents=(10, 10, 10),
    )
    evals = [
        evaluation(90000001, "Fixture Auto", building=True, priority=1),
        evaluation(
            90000002,
            "Fixture Manual",
            meta_role="Support",
            meta_tier="S",
            build_status="Building",
            building=False,
            priority=None,
            target_level=90,
            target_talents=TalentTargets(1, 8, 8),
            manual_override=True,
        ),
    ]

    char_pages = run(fetch_pages(fake, chars_ds))
    char_plan = plan_character_recommendations(evals, char_pages, SYNC_1)
    teams_plan = plan_teams([], [], {})
    fake.calls.clear()
    run(apply_recommendations(fake, teams_ds, char_plan, teams_plan, sleep=NoSleep()))

    # Verify auto-pilot updated all fields on Fixture Auto, and never wrote user-owned props.
    auto_page = fake.pages_by_id[auto_page_id]
    assert page_value(auto_page, "Meta role") == "On-Field DPS"
    assert page_value(auto_page, "Meta tier") == "S+"
    assert page_value(auto_page, "Build status") == "Building"
    assert page_value(auto_page, "Building") is True
    assert page_value(auto_page, "Priority") == 1
    assert page_value(auto_page, "Target level") == 90
    assert page_value(auto_page, "Target Normal") == 9
    assert page_value(auto_page, "Target Skill") == 9
    assert page_value(auto_page, "Target Burst") == 8
    assert page_value(auto_page, "Last synced") == SYNC_1

    # Verify Fixture Manual had ONLY meta fields written; autopilot & user fields untouched.
    manual_page = fake.pages_by_id[manual_page_id]
    assert page_value(manual_page, "Meta role") == "Support"
    assert page_value(manual_page, "Build status") == "Building"
    assert page_value(manual_page, "Building") is True
    assert page_value(manual_page, "Priority") == 99
    assert page_value(manual_page, "Ascended at cap") is True
    assert page_value(manual_page, "Target level") == 80
    assert page_value(manual_page, "Target Normal") == 10
    assert page_value(manual_page, "Target Skill") == 10
    assert page_value(manual_page, "Target Burst") == 10

    for method, payload in fake.writes():
        assert method == "pages.update"
        written_props = set(payload["properties"])
        assert not (written_props & CHARACTERS_USER_OWNED)
        if payload["page_id"] == manual_page_id:
            assert not (written_props & CHARACTERS_AUTOPILOT)

    # Repeat run with same evaluations makes zero writes.
    writes_before = len(fake.writes())
    char_plan_2 = plan_character_recommendations(evals, run(fetch_pages(fake, chars_ds)), SYNC_2)
    assert char_plan_2.writes == ()
    assert char_plan_2.unchanged == 2
    run(apply_recommendations(fake, teams_ds, char_plan_2, teams_plan, sleep=NoSleep()))
    assert len(fake.writes()) == writes_before
    assert page_value(auto_page, "Last synced") == SYNC_1


def test_teams_upsert_relations_manual_override_stale_deactivation_and_idempotency() -> None:
    fake, chars_ds, teams_ds = workspace()
    c1 = add_character_page(fake, chars_ds, 90000001, "Fixture A")
    c2 = add_character_page(fake, chars_ds, 90000002, "Fixture B")
    # Pre-existing stale team (auto-pilot) and stale manual team, plus blank Team key row.
    stale_auto = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={
                "Name": encode("title", "Old Auto Team"),
                "Team key": encode("rich_text", "old-auto"),
                "Active": encode("checkbox", True),
                "Manual override": encode("checkbox", False),
            },
        )
    )["id"]
    stale_manual = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={
                "Name": encode("title", "Old Manual Team"),
                "Team key": encode("rich_text", "old-manual"),
                "Active": encode("checkbox", True),
                "Manual override": encode("checkbox", True),
            },
        )
    )["id"]
    run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": teams_ds},
            properties={"Name": encode("title", "User Notes Row")},
        )
    )

    char_pages_by_id, _, _ = read_character_overrides(run(fetch_pages(fake, chars_ds)))
    recs = [team_rec("fixture-vape", "Fixture Vaporize", member_hoyo_ids=(90000001, 90000002))]
    plan1 = plan_teams(recs, run(fetch_teams(fake, teams_ds)), char_pages_by_id)

    assert len(plan1.creates) == 1
    assert len(plan1.updates) == 1
    assert plan1.unchanged == 1  # stale_manual left untouched

    fake.calls.clear()
    run(
        apply_recommendations(
            fake, teams_ds, plan_character_recommendations([], [], SYNC_1), plan1, sleep=NoSleep()
        )
    )

    for _, payload in fake.writes():
        assert "Manual override" not in payload.get("properties", {})

    assert page_value(fake.pages_by_id[stale_auto], "Active") is False
    assert page_value(fake.pages_by_id[stale_manual], "Active") is True

    team_pages = run(fetch_teams(fake, teams_ds))
    created_team = next(p for p in team_pages if page_value(p, "Team key") == "fixture-vape")
    assert set(page_value(created_team, "Members")) == {
        c1.replace("-", ""),
        c2.replace("-", ""),
    }
    assert page_value(created_team, "Active") is True
    assert external_url(created_team.get("icon")) == "https://example.invalid/team-dps.png"

    # Second run with no changes makes zero writes.
    writes_before = len(fake.writes())
    plan2 = plan_teams(recs, run(fetch_teams(fake, teams_ds)), char_pages_by_id)
    assert plan2.writes == ()
    run(
        apply_recommendations(
            fake, teams_ds, plan_character_recommendations([], [], SYNC_2), plan2, sleep=NoSleep()
        )
    )
    assert len(fake.writes()) == writes_before

    # When Manual override is ticked on an existing team, Active is never written.
    fake.set_property(created_team["id"], "Manual override", encode("checkbox", True))
    fake.set_property(created_team["id"], "Active", encode("checkbox", False))
    recs_updated = [
        team_rec(
            "fixture-vape",
            "Fixture Vaporize",
            member_hoyo_ids=(90000001, 90000002),
            readiness_pct=90,
            active=True,
        )
    ]
    plan3 = plan_teams(recs_updated, run(fetch_teams(fake, teams_ds)), char_pages_by_id)
    assert len(plan3.updates) == 1
    assert "Active" not in plan3.updates[0].properties
    assert "Manual override" not in plan3.updates[0].properties
    fake.calls.clear()
    run(
        apply_recommendations(
            fake, teams_ds, plan_character_recommendations([], [], SYNC_2), plan3, sleep=NoSleep()
        )
    )
    assert page_value(fake.pages_by_id[created_team["id"]], "Readiness %") == 90
    assert page_value(fake.pages_by_id[created_team["id"]], "Active") is False


def test_apply_recommendations_paces_writes() -> None:
    fake, chars_ds, teams_ds = workspace()
    add_character_page(fake, chars_ds, 90000001, "Fixture A")
    add_character_page(fake, chars_ds, 90000002, "Fixture B")
    char_pages = run(fetch_pages(fake, chars_ds))
    char_pages_by_id, _, _ = read_character_overrides(char_pages)

    evals = [
        evaluation(90000001, "Fixture A", priority=1),
        evaluation(90000002, "Fixture B", priority=2),
    ]
    recs = [
        team_rec("team-1", "Team 1", member_hoyo_ids=(90000001, 90000002)),
        team_rec("team-2", "Team 2", member_hoyo_ids=(90000001,)),
    ]
    char_plan = plan_character_recommendations(evals, char_pages, SYNC_1)
    teams_plan = plan_teams(recs, [], char_pages_by_id)
    sleep = NoSleep()
    run(apply_recommendations(fake, teams_ds, char_plan, teams_plan, sleep=sleep))

    assert len(char_plan.writes) + len(teams_plan.writes) == 4
    assert sleep.delays == [0.35, 0.35, 0.35]
