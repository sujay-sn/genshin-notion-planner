"""The planner's inputs, worked out in memory from the roster, the plan and your app settings.

Pure: no network, files or environment. Times go through ``Clock``.

The farm models carry a ``page_id`` that other planner code joins on. Here it is an
in-memory key: ``char:<HoYo ID>`` for a character, ``team:<team key>`` for a team, and
the material key (``item:<HoYo item ID>``) for a material.

Rules:

* With ``manual_override`` on in the app, your ``building``, ``priority`` and targets win.
  A blank target means "no change", the same as a blank target always has.
* With it off, auto-pilot's plan decides, and the app's values are ignored.
* ``ascended_at_cap`` always applies, but only at a cap level.
* A team pinned in the app is passed to auto-pilot as forced active or forced benched.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from gplanner.clock import Clock
from gplanner.models import (
    ASCENSION_CAPS,
    AmbrData,
    AppSettings,
    BuildTarget,
    CharacterSetting,
    CharacterSnapshot,
    CostPurpose,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
    Material,
    MaterialCost,
)
from gplanner.planner.keys import material_key
from gplanner.planner.recommend import (
    ROLE_PRIORITY,
    CharacterEvaluation,
    ManualCharacterOverride,
    RecommendationPlan,
)

TARGET_WEAPON_LEVEL = 90


def character_key(hoyo_id: int) -> str:
    return f"char:{hoyo_id}"


def team_key(key: str) -> str:
    return f"team:{key}"


def overrides_from_settings(
    app: AppSettings,
) -> tuple[dict[int, ManualCharacterOverride], frozenset[str], frozenset[str]]:
    """Your manual characters and team pins, as auto-pilot takes them."""
    characters = {
        row.hoyo_id: ManualCharacterOverride(
            building=row.building,
            target_level=row.target_level,
            target_talents=row.target_talents,
        )
        for row in app.characters
        if row.manual_override
    }
    pinned = [t for t in app.teams if t.manual_override and not t.satisfied]
    active = frozenset(t.team_key for t in pinned if t.active)
    benched = frozenset(t.team_key for t in pinned if not t.active)
    return characters, active, benched


def satisfied_teams_from_settings(app: AppSettings) -> frozenset[str]:
    """Teams you marked good enough for now. Auto-pilot leaves them and their characters be."""
    return frozenset(t.team_key for t in app.teams if t.satisfied)


def _settings_by_id(app: AppSettings) -> dict[int, CharacterSetting]:
    return {row.hoyo_id: row for row in app.characters}


def build_targets(
    roster: Sequence[CharacterSnapshot],
    plan: RecommendationPlan | None,
    app: AppSettings,
) -> tuple[list[BuildTarget], list[str]]:
    """The characters you're building, highest priority first, plus warnings."""
    settings = _settings_by_id(app)
    evaluations = {ev.hoyo_id: ev for ev in plan.characters} if plan is not None else {}
    warnings: list[str] = []
    targets: list[BuildTarget] = []

    for char in roster:
        row = settings.get(char.hoyo_id)
        ev = evaluations.get(char.hoyo_id)

        ascended_at_cap = False
        if row is not None and row.ascended_at_cap:
            if char.level in ASCENSION_CAPS:
                ascended_at_cap = True
            else:
                warnings.append(
                    f"{char.name}: 'Already ascended' is on but level {char.level} isn't a cap. "
                    "Turn it off so it doesn't count at the next cap."
                )

        if row is not None and row.manual_override:
            building = row.building
            priority = row.priority
            target_level = row.target_level
            target_talents = row.target_talents
        elif ev is not None:
            building = ev.building
            priority = ev.priority
            target_level = ev.target_level
            target_talents = ev.target_talents
        else:
            continue
        if not building:
            continue

        targets.append(
            BuildTarget(
                page_id=character_key(char.hoyo_id),
                hoyo_id=char.hoyo_id,
                name=char.name,
                element=char.element,
                priority=priority,
                level=char.level,
                ascended_at_cap=ascended_at_cap,
                talents=char.talents,
                target_level=target_level,
                target_talents=target_talents,
                weapon_name=char.weapon.name,
                weapon_id=char.weapon.hoyo_id,
                weapon_rarity=char.weapon.rarity,
                weapon_level_current=char.weapon.level,
                weapon_level_target=TARGET_WEAPON_LEVEL,
            )
        )

    targets.sort(key=lambda t: (t.priority is None, t.priority or 0, t.name.casefold(), t.hoyo_id))
    return targets, warnings


def farm_characters(
    roster: Sequence[CharacterSnapshot],
    plan: RecommendationPlan | None,
    targets: Sequence[BuildTarget],
    *,
    ambr_data: AmbrData | None = None,
) -> list[FarmCharacter]:
    """Every owned character as the daily plan reads them."""
    evaluations: dict[int, CharacterEvaluation] = (
        {ev.hoyo_id: ev for ev in plan.characters} if plan is not None else {}
    )
    building = {t.hoyo_id: t for t in targets}
    result: list[FarmCharacter] = []
    for char in sorted(roster, key=lambda c: (c.name.casefold(), c.hoyo_id)):
        ev = evaluations.get(char.hoyo_id)
        target = building.get(char.hoyo_id)
        avatar = ambr_data.avatars.get(char.hoyo_id) if ambr_data is not None else None
        result.append(
            FarmCharacter(
                page_id=character_key(char.hoyo_id),
                name=char.name,
                priority=target.priority if target is not None else None,
                icon=char.icon or (avatar.icon_url if avatar and avatar.icon_url else None),
                cover=avatar.namecard_url if avatar is not None else None,
                hoyo_id=char.hoyo_id,
                building=target is not None,
                build_status=ev.build_status if ev is not None else None,
                recommended_set=ev.recommended_set if ev is not None else "",
                build_check=ev.build_check if ev is not None else "",
                farm_artifacts=ev.farm_artifacts if ev is not None else None,
            )
        )
    return result


def farm_teams(plan: RecommendationPlan | None) -> list[FarmTeam]:
    """Teams as the daily plan reads them: building teams first, in the order auto-pilot
    picked them, and each team's members in role order (main DPS first).

    The Finish first team resin mode cascades in exactly this order.
    """
    if plan is None:
        return []
    picked = {key: i for i, key in enumerate(plan.active_team_keys)}
    ordered = sorted(
        enumerate(plan.teams),
        key=lambda item: (picked.get(item[1].key, len(picked)), item[0]),
    )
    result: list[FarmTeam] = []
    for _, team in ordered:
        members = sorted(
            (s for s in team.slots if s.assigned_hoyo_id is not None),
            key=lambda s: (ROLE_PRIORITY.get(s.role, len(ROLE_PRIORITY)), s.slot_index),
        )
        member_ids = [s.assigned_hoyo_id for s in members if s.assigned_hoyo_id is not None]
        # Teams built without slot detail keep their member order.
        member_ids += [hid for hid in team.member_hoyo_ids if hid not in member_ids]
        result.append(
            FarmTeam(
                page_id=team_key(team.key),
                name=team.name,
                team_key=team.key,
                active=team.active,
                member_pages=tuple(character_key(hid) for hid in member_ids),
                readiness_pct=team.readiness_pct,
                archetype=team.archetype,
                notes=team.notes,
            )
        )
    return result


def farm_needs(
    targets: Sequence[BuildTarget],
    costs: Mapping[str, Sequence[MaterialCost]],
) -> list[FarmNeed]:
    """One need per character and material, summed, for the characters you're building.

    Each need keeps what the material is for (level, each talent, weapon), merged
    when the same step shows up twice.
    """
    result: list[FarmNeed] = []
    for target in targets:
        totals: dict[str, int] = {}
        purposes: dict[str, dict[tuple[str, int, int], int]] = {}
        for cost in costs.get(target.page_id, ()):
            if cost.quantity > 0:
                key = material_key(cost.item_id, cost.name)
                totals[key] = totals.get(key, 0) + cost.quantity
                merged = purposes.setdefault(key, {})
                for p in cost.purposes:
                    step = (p.kind, p.current, p.target)
                    merged[step] = merged.get(step, 0) + p.quantity
        result.extend(
            FarmNeed(
                target.page_id,
                key,
                qty,
                tuple(
                    CostPurpose(kind, current, goal, amount)
                    for (kind, current, goal), amount in purposes[key].items()
                ),
            )
            for key, qty in totals.items()
        )
    return result


def farm_materials(
    materials: Iterable[Material],
    needs: Sequence[FarmNeed],
    app: AppSettings,
    clock: Clock,
    *,
    respawn_hours: int,
) -> tuple[list[FarmMaterial], list[str]]:
    """Materials with what's short (needed minus owned) and when a gathered one is back."""
    needed: dict[str, int] = {}
    for need in needs:
        needed[need.material_page] = needed.get(need.material_page, 0) + need.quantity
    collected = {row.item_key: row.collected_at for row in app.collections}

    warnings: list[str] = []
    result: list[FarmMaterial] = []
    for material in sorted(materials, key=lambda m: m.item_id):
        key = material_key(material.item_id, material.name)
        back_at: str | None = None
        if key in collected:
            try:
                back_at = clock.respawn_at(collected[key], respawn_hours).isoformat(
                    timespec="seconds"
                )
            except ValueError:
                warnings.append(
                    f"{material.name}: the gathered time saved in the app isn't a date. Ignored."
                )
        owned = material.owned if material.owned is not None else 0
        result.append(
            FarmMaterial(
                page_id=key,
                name=material.name,
                type=material.type,
                source=material.source,
                region=material.region,
                farm_days=material.farm_days,
                map_link=material.map_link,
                short_by=max(needed.get(key, 0) - owned, 0),
                back_at=back_at,
                icon=material.icon,
                item_id=material.item_id,
                resin_cost=material.resin_cost,
            )
        )
    return result, warnings
