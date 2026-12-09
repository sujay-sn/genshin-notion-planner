"""Calculator requests from Building characters, and the request cache. No network."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from gplanner.hoyolab.cost_cache import CostCache
from gplanner.models import (
    BuildTarget,
    CostPurpose,
    CostRequest,
    MaterialCost,
    Talents,
    TalentStep,
    TalentTargets,
)
from gplanner.planner.needs import cost_request


def target(**changes: Any) -> BuildTarget:
    base = BuildTarget(
        page_id="page-1",
        hoyo_id=90000001,
        name="Fixture A",
        element="Pyro",
        priority=1,
        level=70,
        ascended_at_cap=False,
        talents=Talents(1, 6, 6),
        target_level=90,
        target_talents=TalentTargets(normal=None, skill=9, burst=9),
    )
    return dataclasses.replace(base, **changes)


def test_targets_become_a_request() -> None:
    plan = cost_request(target())
    assert plan.warnings == ()
    assert plan.request == CostRequest(
        hoyo_id=90000001,
        element="Pyro",
        level_current=70,
        level_target=90,
        talents=(TalentStep("skill", 6, 9), TalentStep("burst", 6, 9)),
    )


def test_blank_targets_mean_no_change() -> None:
    plan = cost_request(target(target_level=None, target_talents=TalentTargets()))
    assert plan.request.is_empty
    assert plan.request.level_target == 70


def test_talents_already_at_target_are_left_out() -> None:
    plan = cost_request(target(target_talents=TalentTargets(normal=1, skill=6, burst=8)))
    assert plan.request.talents == (TalentStep("burst", 6, 8),)


def test_ascended_at_cap_starts_one_level_up() -> None:
    plan = cost_request(target(level=80, ascended_at_cap=True))
    assert (plan.request.level_current, plan.request.level_target) == (81, 90)

    at_target = cost_request(target(level=80, ascended_at_cap=True, target_level=80))
    assert (at_target.request.level_current, at_target.request.level_target) == (81, 81)
    assert at_target.warnings == ()

    # Away from a cap the box is ignored (sync-roster warns about it).
    away = cost_request(target(level=75, ascended_at_cap=True))
    assert away.request.level_current == 75


def test_targets_below_current_or_out_of_range_are_ignored_with_a_warning() -> None:
    plan = cost_request(
        target(target_level=60, target_talents=TalentTargets(normal=11, skill=5, burst=9))
    )
    assert plan.request.level_target == 70
    assert plan.request.talents == (TalentStep("burst", 6, 9),)
    assert len(plan.warnings) == 3
    assert "Target level 60 is below level 70" in plan.warnings[0]
    assert "Target Normal 11 is outside 1-10" in plan.warnings[1]
    assert "Target Skill 5 is below 6" in plan.warnings[2]


def test_unknown_current_talents_skip_talent_targets() -> None:
    plan = cost_request(target(talents=None))
    assert plan.request.talents == ()
    assert plan.request.level_target == 90
    assert all("didn't report current talent levels" in w for w in plan.warnings)


# Calculator cache


def test_cache_round_trip_and_new_request_misses(tmp_path: Path) -> None:
    cache = CostCache(tmp_path / "calculator")
    request = cost_request(target()).request
    costs = (MaterialCost(202, "Mora", 1000), MaterialCost(100030, "Glaze Lily", 168))
    assert cache.get(request) is None

    cache.put(request, costs)
    assert cache.get(request) == costs

    changed = dataclasses.replace(request, level_target=80)
    assert cache.get(changed) is None
    cache.put(changed, costs[:1])
    # Only the newest answer per character is kept.
    assert cache.get(request) is None
    assert len(list((tmp_path / "calculator").iterdir())) == 1


def test_cache_keeps_what_each_material_is_for(tmp_path: Path) -> None:
    cache = CostCache(tmp_path)
    request = cost_request(target()).request
    costs = (
        MaterialCost(
            202,
            "Mora",
            3000,
            purposes=(CostPurpose("level", 80, 90, 1000), CostPurpose("burst", 6, 8, 2000)),
        ),
    )
    cache.put(request, costs)
    assert cache.get(request) == costs


def test_unreadable_cache_file_is_a_miss(tmp_path: Path) -> None:
    cache = CostCache(tmp_path)
    request = cost_request(target()).request
    cache.put(request, (MaterialCost(202, "Mora", 1),))
    (next(tmp_path.iterdir())).write_text("{", encoding="utf-8")
    assert cache.get(request) is None


def test_weapon_upgrade_populates_request_even_when_character_is_at_target() -> None:
    plan = cost_request(
        target(
            level=90,
            target_level=90,
            target_talents=TalentTargets(),
            weapon_name="Exaiphanes Blade",
            weapon_id=11521,
            weapon_rarity=5,
            weapon_level_current=70,
            weapon_level_target=90,
        )
    )
    assert plan.warnings == ()
    assert plan.notes == ()
    assert plan.request.has_weapon
    assert not plan.request.is_empty
    assert (
        plan.request.weapon_id,
        plan.request.weapon_level_current,
        plan.request.weapon_level_target,
    ) == (11521, 70, 90)


def test_placeholder_low_rarity_weapon_is_skipped_with_note() -> None:
    plan = cost_request(
        target(
            weapon_name="Dull Blade",
            weapon_id=11101,
            weapon_rarity=1,
            weapon_level_current=1,
            weapon_level_target=90,
        )
    )
    assert plan.warnings == ()
    assert len(plan.notes) == 1
    assert "Dull Blade (1★) is a placeholder" in plan.notes[0]
    assert not plan.request.has_weapon
    assert plan.request.weapon_id is None


def test_weapon_target_below_current_warns_and_is_ignored() -> None:
    plan = cost_request(
        target(
            weapon_name="Exaiphanes Blade",
            weapon_id=11521,
            weapon_rarity=5,
            weapon_level_current=90,
            weapon_level_target=80,
        )
    )
    assert len(plan.warnings) == 1
    assert "Target weapon level 80 is below 90" in plan.warnings[0]
    assert plan.notes == ()
    assert not plan.request.has_weapon
    assert plan.request.weapon_id is None


def test_weapon_already_at_target_leaves_weapon_fields_unset() -> None:
    plan = cost_request(
        target(
            weapon_name="Exaiphanes Blade",
            weapon_id=11521,
            weapon_rarity=5,
            weapon_level_current=90,
            weapon_level_target=90,
        )
    )
    assert plan.warnings == ()
    assert plan.notes == ()
    assert not plan.request.has_weapon
    assert plan.request.weapon_id is None
