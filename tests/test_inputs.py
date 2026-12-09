"""Planner inputs worked out in memory (src/gplanner/planner/inputs.py)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import (
    AppSettings,
    CharacterSetting,
    CharacterSnapshot,
    CostPurpose,
    FarmNeed,
    Material,
    MaterialCollection,
    MaterialCost,
    Talents,
    TalentTargets,
    TeamSetting,
    WeaponSnapshot,
)
from gplanner.planner.inputs import (
    build_targets,
    character_key,
    farm_characters,
    farm_materials,
    farm_needs,
    farm_teams,
    overrides_from_settings,
    satisfied_teams_from_settings,
)
from gplanner.planner.recommend import (
    CharacterEvaluation,
    ManualCharacterOverride,
    RecommendationPlan,
    TeamRecommendation,
    TeamSlotAssignment,
)


@pytest.fixture
def clock() -> Clock:
    return Clock(Settings())


def char(hoyo_id: int, name: str, level: int = 80) -> CharacterSnapshot:
    return CharacterSnapshot(
        hoyo_id=hoyo_id,
        name=name,
        element="Hydro",
        weapon_type="Sword",
        rarity=5,
        level=level,
        ascension=5,
        ascension_ambiguous=level == 80,
        constellation=0,
        talents=Talents(1, 6, 6),
        weapon=WeaponSnapshot(11426, "Fleuve Cendre Ferryman", 4, 80, 5, 5),
    )


def evaluation(
    hoyo_id: int, name: str, *, building: bool, priority: int | None
) -> CharacterEvaluation:
    return CharacterEvaluation(
        hoyo_id=hoyo_id,
        name=name,
        in_meta=True,
        meta_role="Sub-DPS",
        meta_tier="S",
        build_status="Building" if building else "Queued",
        build_check="Set OK",
        recommended_set="4pc Golden Troupe",
        weapon_target="",
        valid_weapons=(),
        filtered_weapons=(),
        target_level=90,
        target_talents=TalentTargets(1, 9, 9),
        weapon_level_ready=True,
        guaranteed_ready=False,
        artifacts_ready=False,
        readiness_score=0.5,
        building=building,
        priority=priority,
    )


def plan(
    *evaluations: CharacterEvaluation, teams: tuple[TeamRecommendation, ...] = ()
) -> RecommendationPlan:
    return RecommendationPlan(
        teams=teams,
        characters=evaluations,
        active_team_keys=tuple(t.key for t in teams if t.active),
        expanded_to_three=False,
    )


FURINA = char(10000089, "Furina")
FISCHL = char(10000031, "Fischl", level=72)


def test_overrides_from_settings_keeps_only_what_you_set_by_hand() -> None:
    app = AppSettings(
        characters=(
            CharacterSetting(10000089, manual_override=True, building=True, target_level=90),
            CharacterSetting(10000031, building=True, priority=1),  # override off: ignored
        ),
        teams=(
            TeamSetting("a", manual_override=True, active=True),
            TeamSetting("b", manual_override=True, active=False),
            TeamSetting("c", manual_override=False, active=True),
            # Satisfied wins over the pin it was saved with.
            TeamSetting("d", manual_override=True, active=False, satisfied=True),
        ),
    )
    characters, active, benched = overrides_from_settings(app)
    assert characters == {10000089: ManualCharacterOverride(building=True, target_level=90)}
    assert active == {"a"}
    assert benched == {"b"}
    assert satisfied_teams_from_settings(app) == {"d"}


def test_build_targets_follow_auto_pilot_unless_overridden() -> None:
    rec = plan(
        evaluation(10000089, "Furina", building=True, priority=2),
        evaluation(10000031, "Fischl", building=True, priority=1),
    )
    app = AppSettings(
        characters=(
            CharacterSetting(
                10000089,
                manual_override=True,
                building=True,
                priority=5,
                target_level=80,
                target_talents=TalentTargets(skill=8),
            ),
            # Override off: auto-pilot's priority wins over this one.
            CharacterSetting(10000031, priority=9),
        )
    )
    targets, warnings = build_targets([FURINA, FISCHL], rec, app)
    assert warnings == []
    assert [t.name for t in targets] == ["Fischl", "Furina"]
    fischl, furina = targets
    assert (fischl.priority, fischl.target_level) == (1, 90)
    assert fischl.target_talents == TalentTargets(1, 9, 9)
    assert (furina.priority, furina.target_level) == (5, 80)
    assert furina.target_talents == TalentTargets(skill=8)
    assert furina.page_id == character_key(10000089) == "char:10000089"
    assert furina.weapon_id == 11426
    assert furina.weapon_level_target == 90


def test_build_targets_skip_whoever_isnt_building() -> None:
    rec = plan(evaluation(10000089, "Furina", building=True, priority=1))
    app = AppSettings(
        characters=(CharacterSetting(10000089, manual_override=True, building=False),)
    )
    assert build_targets([FURINA], rec, app) == ([], [])
    # Without a plan only hand-set builds count.
    assert build_targets([FURINA], None, AppSettings()) == ([], [])
    hand = AppSettings(
        characters=(CharacterSetting(10000089, manual_override=True, building=True),)
    )
    (target,), _ = build_targets([FURINA], None, hand)
    assert target.target_level is None


def test_ascended_at_cap_only_counts_at_a_cap() -> None:
    app = AppSettings(
        characters=(
            CharacterSetting(10000089, manual_override=True, building=True, ascended_at_cap=True),
            CharacterSetting(10000031, manual_override=True, building=True, ascended_at_cap=True),
        )
    )
    targets, warnings = build_targets([FURINA, FISCHL], None, app)
    by_name = {t.name: t for t in targets}
    assert by_name["Furina"].ascended_at_cap is True
    assert by_name["Fischl"].ascended_at_cap is False
    assert warnings == [
        "Fischl: 'Already ascended' is on but level 72 isn't a cap. "
        "Turn it off so it doesn't count at the next cap."
    ]


def test_farm_characters_cover_the_whole_roster() -> None:
    rec = plan(evaluation(10000089, "Furina", building=True, priority=1))
    targets, _ = build_targets([FURINA, FISCHL], rec, AppSettings())
    farm = farm_characters([FURINA, FISCHL], rec, targets)
    assert [(c.name, c.building, c.priority) for c in farm] == [
        ("Fischl", False, None),
        ("Furina", True, 1),
    ]
    assert farm[1].build_status == "Building"
    assert farm[1].recommended_set == "4pc Golden Troupe"


def test_farm_teams_link_members_by_character_key() -> None:
    team = TeamRecommendation(
        key="hydro",
        name="Hydro",
        archetype="Vaporize",
        mode="abyss",
        meta_rank=1,
        usage_pct=None,
        meta_score_value=1.0,
        slots=(),
        member_hoyo_ids=(10000089, 10000031),
        exact_owned=2,
        effective_owned=2,
        readiness_pct=60,
        is_ready=False,
        active=True,
        notes="",
        icon_url=None,
    )
    (farm,) = farm_teams(plan(teams=(team,)))
    assert farm.active is True
    assert farm.member_pages == ("char:10000089", "char:10000031")
    assert farm_teams(None) == []


def test_farm_teams_put_building_teams_first_and_members_in_role_order() -> None:
    def slot(index: int, hoyo_id: int, role: str) -> TeamSlotAssignment:
        return TeamSlotAssignment(
            index, f"C{hoyo_id}", role, True, f"C{hoyo_id}", hoyo_id, False, (), True
        )

    def team(key: str, active: bool, slots: tuple[TeamSlotAssignment, ...]) -> TeamRecommendation:
        return TeamRecommendation(
            key=key,
            name=key,
            archetype="",
            mode="abyss",
            meta_rank=1,
            usage_pct=None,
            meta_score_value=1.0,
            slots=slots,
            member_hoyo_ids=tuple(s.assigned_hoyo_id for s in slots if s.assigned_hoyo_id),
            exact_owned=len(slots),
            effective_owned=len(slots),
            readiness_pct=50,
            is_ready=False,
            active=active,
            notes="",
            icon_url=None,
        )

    bench = team("bench", False, (slot(0, 1, "On-Field DPS"),))
    second = team("second", True, (slot(0, 2, "On-Field DPS"),))
    # The main DPS sits in slot 2 but still comes first.
    first = team(
        "first", True, (slot(0, 3, "Sustain"), slot(1, 4, "Sub-DPS"), slot(2, 5, "On-Field DPS"))
    )
    rec = RecommendationPlan(
        teams=(bench, second, first),
        characters=(),
        active_team_keys=("first", "second"),
        expanded_to_three=False,
    )
    farm = farm_teams(rec)
    assert [t.team_key for t in farm] == ["first", "second", "bench"]
    assert farm[0].member_pages == ("char:5", "char:4", "char:3")


def test_needs_and_materials_work_out_shortages_and_respawns(clock: Clock) -> None:
    targets, _ = build_targets(
        [FURINA, FISCHL],
        None,
        AppSettings(
            characters=(
                CharacterSetting(10000089, manual_override=True, building=True),
                CharacterSetting(10000031, manual_override=True, building=True),
            )
        ),
    )
    costs = {
        "char:10000089": (
            MaterialCost(
                101238,
                "Lakelight Lily",
                30,
                purposes=(CostPurpose("level", 80, 90, 30),),
            ),
            MaterialCost(
                101238,
                "Lakelight Lily",
                16,
                purposes=(CostPurpose("level", 80, 90, 10), CostPurpose("weapon", 1, 90, 6)),
            ),
            MaterialCost(202, "Mora", 0),
        ),
        "char:10000031": (MaterialCost(101238, "Lakelight Lily", 10),),
    }
    needs = farm_needs(targets, costs)
    # Repeat costs sum, and so do their purposes, step by step.
    assert sorted(needs, key=lambda n: n.character_page) == [
        FarmNeed("char:10000031", "item:101238", 10),
        FarmNeed(
            "char:10000089",
            "item:101238",
            46,
            (CostPurpose("level", 80, 90, 40), CostPurpose("weapon", 1, 90, 6)),
        ),
    ]

    materials = [
        Material(101238, "Lakelight Lily", "Local specialty", owned=20),
        Material(112039, "Energy Nectar", "Common enemy drop"),
    ]
    app = AppSettings(
        collections=(
            MaterialCollection("item:101238", "2026-12-08T12:00:00.000Z"),
            MaterialCollection("item:112039", "not a date"),
        )
    )
    farm, warnings = farm_materials(materials, needs, app, clock, respawn_hours=48)
    lily, nectar = farm
    assert lily.page_id == "item:101238"
    assert lily.short_by == 36  # 56 needed, 20 owned
    assert lily.back_at == "2026-12-10T12:00:00+00:00"
    assert nectar.short_by == 0
    assert nectar.back_at is None
    assert warnings == ["Energy Nectar: the gathered time saved in the app isn't a date. Ignored."]


def test_clock_respawn_at_adds_hours_in_utc(clock: Clock) -> None:
    assert clock.respawn_at("2026-12-08T07:00:00-05:00", 48) == datetime(
        2026, 12, 10, 12, 0, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        clock.respawn_at("2026-12-08T07:00:00Z", 0)
    with pytest.raises(ValueError):
        clock.respawn_at("yesterday", 48)
