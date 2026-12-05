"""Recommendation and Teams sync into Characters and Teams (DESIGN.md sections 6.1, 6.2, 8).

Planning is pure. ``read_character_overrides`` and ``read_team_overrides`` read
user-owned ``Manual override`` flags and manual targets from Notion.
``plan_character_recommendations`` diffs meta evaluations and (when ``Manual
override`` is unchecked) auto-pilot targets against ``Characters``.
``plan_teams`` upserts recommended teams into ``Teams`` by ``Team key`` and
deactivates stale un-overridden teams. ``apply_recommendations`` writes all
changes paced under Notion's rate limit.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from notion_client import AsyncClient
from notion_client.helpers import async_collect_paginated_api

from gplanner.models import TalentTargets
from gplanner.notion.client import call
from gplanner.notion.props import encode, external_file, external_url, normalize, page_values
from gplanner.notion.repo import WRITE_INTERVAL_SECONDS, RowWrite
from gplanner.notion.schema import CHARACTERS, CHARACTERS_AUTOPILOT, TEAMS
from gplanner.planner.recommend import (
    CharacterEvaluation,
    ManualCharacterOverride,
    TeamRecommendation,
)

CHAR_KEY = "HoYo ID"
TEAM_KEY = "Team key"
LAST_SYNCED = "Last synced"
MANUAL_OVERRIDE = "Manual override"

CHARACTER_META_PROPS: tuple[str, ...] = (
    "Meta role",
    "Meta tier",
    "Build status",
    "Build check",
    "Recommended set",
    "Weapon target",
)
CHARACTER_AUTOPILOT_PROPS: tuple[str, ...] = tuple(sorted(CHARACTERS_AUTOPILOT))


def _whole(value: Any) -> int | None:
    if not isinstance(value, bool) and isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


def _whole_or_warn(value: Any, row_name: str, prop: str, warnings: list[str]) -> int | None:
    whole = _whole(value)
    if value is not None and whole is None:
        warnings.append(f"{row_name}: {prop} {value} isn't a whole number. Ignored.")
    return whole


def read_character_overrides(
    pages: Sequence[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], dict[int, ManualCharacterOverride], list[str]]:
    """Map HoYo ID -> page and collect checked Manual override targets.

    Rows without a HoYo ID are ignored. Duplicate HoYo IDs emit a warning and
    the extra rows are skipped.
    """
    names = [
        "Name",
        CHAR_KEY,
        MANUAL_OVERRIDE,
        "Building",
        "Target level",
        "Target Normal",
        "Target Skill",
        "Target Burst",
    ]
    pages_by_hoyo_id: dict[int, dict[str, Any]] = {}
    overrides: dict[int, ManualCharacterOverride] = {}
    warnings: list[str] = []

    for page in pages:
        v = page_values(page, names)
        hoyo_id = _whole(v.get(CHAR_KEY))
        if hoyo_id is None:
            continue
        name = v.get("Name") or f"HoYo ID {hoyo_id}"
        if hoyo_id in pages_by_hoyo_id:
            warnings.append(
                f"{name}: duplicate Characters row for HoYo ID {hoyo_id}. "
                "Delete the extra ones; duplicate skipped."
            )
            continue
        pages_by_hoyo_id[hoyo_id] = page
        if v.get(MANUAL_OVERRIDE):
            overrides[hoyo_id] = ManualCharacterOverride(
                building=bool(v.get("Building")),
                target_level=_whole_or_warn(v.get("Target level"), name, "Target level", warnings),
                target_talents=TalentTargets(
                    normal=_whole_or_warn(v.get("Target Normal"), name, "Target Normal", warnings),
                    skill=_whole_or_warn(v.get("Target Skill"), name, "Target Skill", warnings),
                    burst=_whole_or_warn(v.get("Target Burst"), name, "Target Burst", warnings),
                ),
            )

    return pages_by_hoyo_id, overrides, warnings


def read_team_overrides(
    pages: Sequence[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], set[str], set[str], list[str]]:
    """Map Team key -> pages and return (forced_active, forced_inactive) keys.

    Rows with blank or missing Team key are ignored. Duplicate Team keys emit a
    warning and are omitted from override sets.
    """
    by_key: dict[str, list[dict[str, Any]]] = {}
    for page in pages:
        raw_key = page_values(page, [TEAM_KEY]).get(TEAM_KEY)
        team_key = raw_key.strip() if isinstance(raw_key, str) else ""
        if not team_key:
            continue
        by_key.setdefault(team_key, []).append(page)

    forced_active: set[str] = set()
    forced_inactive: set[str] = set()
    warnings: list[str] = []

    for team_key, matches in by_key.items():
        if len(matches) > 1:
            name = page_values(matches[0], ["Name"]).get("Name") or team_key
            warnings.append(
                f"{name}: {len(matches)} Teams pages have Team key {team_key!r}. "
                "Delete the extra ones; this team was skipped."
            )
            continue
        v = page_values(matches[0], ["Active", MANUAL_OVERRIDE])
        if v.get(MANUAL_OVERRIDE):
            if v.get("Active"):
                forced_active.add(team_key)
            else:
                forced_inactive.add(team_key)

    return by_key, forced_active, forced_inactive, warnings


@dataclass(frozen=True)
class CharacterRecommendPlan:
    updates: tuple[RowWrite, ...] = ()
    unchanged: int = 0
    warnings: tuple[str, ...] = ()

    @property
    def writes(self) -> tuple[RowWrite, ...]:
        return self.updates


@dataclass(frozen=True)
class TeamsPlan:
    creates: tuple[RowWrite, ...] = ()
    updates: tuple[RowWrite, ...] = ()
    unchanged: int = 0
    warnings: tuple[str, ...] = ()

    @property
    def writes(self) -> tuple[RowWrite, ...]:
        return self.creates + self.updates


def _encode_props(types: Mapping[str, str], values: Mapping[str, Any]) -> dict[str, Any]:
    return {name: encode(types[name], value) for name, value in values.items()}


def plan_character_recommendations(
    evaluations: Sequence[CharacterEvaluation],
    character_pages: Sequence[dict[str, Any]],
    synced_at: str,
) -> CharacterRecommendPlan:
    """Plan updates to Characters for meta fields and (unless overridden) auto-pilot targets."""
    char_types = CHARACTERS.expected_types()
    by_key: dict[int, list[dict[str, Any]]] = {}
    for page in character_pages:
        hoyo_id = _whole(page_values(page, [CHAR_KEY]).get(CHAR_KEY))
        if hoyo_id is not None:
            by_key.setdefault(hoyo_id, []).append(page)

    updates: list[RowWrite] = []
    unchanged = 0
    warnings: list[str] = []

    for ev in evaluations:
        matches = by_key.get(ev.hoyo_id, [])
        if len(matches) > 1:
            warnings.append(
                f"{ev.name}: {len(matches)} Characters pages have HoYo ID {ev.hoyo_id}. "
                "Delete the extra ones; this character was skipped."
            )
            continue
        if not matches:
            warnings.append(
                f"{ev.name}: not in Characters (HoYo ID {ev.hoyo_id}). Run sync-roster first."
            )
            continue

        page = matches[0]
        base_values = page_values(page, [MANUAL_OVERRIDE, *CHARACTER_META_PROPS])
        manual_override = bool(base_values.get(MANUAL_OVERRIDE))

        desired: dict[str, Any] = {
            "Meta role": ev.meta_role,
            "Meta tier": ev.meta_tier,
            "Build status": ev.build_status,
            "Build check": ev.build_check,
            "Recommended set": ev.recommended_set,
            "Weapon target": ev.weapon_target,
        }
        current: dict[str, Any] = {name: base_values.get(name) for name in CHARACTER_META_PROPS}

        if not manual_override:
            autopilot_values = page_values(page, CHARACTER_AUTOPILOT_PROPS)
            current.update(autopilot_values)
            desired.update(
                {
                    "Building": ev.building,
                    "Priority": ev.priority,
                    "Target level": ev.target_level,
                    "Target Normal": ev.target_talents.normal,
                    "Target Skill": ev.target_talents.skill,
                    "Target Burst": ev.target_talents.burst,
                }
            )

        changes: dict[str, tuple[Any, Any]] = {}
        for name, new in desired.items():
            prop_type = char_types[name]
            old = current.get(name)
            if normalize(prop_type, old) != normalize(prop_type, new):
                changes[name] = (old, new)

        if not changes:
            unchanged += 1
            continue

        values = {name: new for name, (_, new) in changes.items()}
        values[LAST_SYNCED] = synced_at
        updates.append(
            RowWrite(
                name=ev.name,
                page_id=page["id"],
                changes=changes,
                properties=_encode_props(char_types, values),
            )
        )

    return CharacterRecommendPlan(tuple(updates), unchanged, tuple(warnings))


def plan_teams(
    recommendations: Sequence[TeamRecommendation],
    team_pages: Sequence[dict[str, Any]],
    character_pages_by_hoyo_id: Mapping[int, Mapping[str, Any]],
) -> TeamsPlan:
    """Plan creates and updates for Teams, strictly honoring Manual override."""
    team_types = TEAMS.expected_types()
    by_key: dict[str, list[dict[str, Any]]] = {}
    for page in team_pages:
        raw_key = page_values(page, [TEAM_KEY]).get(TEAM_KEY)
        team_key = raw_key.strip() if isinstance(raw_key, str) else ""
        if team_key:
            by_key.setdefault(team_key, []).append(page)

    creates: list[RowWrite] = []
    updates: list[RowWrite] = []
    unchanged = 0
    warnings: list[str] = []
    seen_keys: set[str] = set()

    for rec in recommendations:
        seen_keys.add(rec.key)
        member_ids = tuple(
            character_pages_by_hoyo_id[hid]["id"]
            for hid in rec.member_hoyo_ids
            if hid in character_pages_by_hoyo_id
        )
        desired: dict[str, Any] = {
            "Name": rec.name,
            TEAM_KEY: rec.key,
            "Archetype": rec.archetype,
            "Meta rank / Usage %": rec.meta_score_value,
            "Members": member_ids,
            "Readiness %": rec.readiness_pct,
            "Notes": rec.notes,
        }
        desired_icon = rec.icon_url
        matches = by_key.get(rec.key, [])

        if len(matches) > 1:
            warnings.append(
                f"{rec.name}: {len(matches)} Teams pages have Team key {rec.key!r}. "
                "Delete the extra ones; this team was skipped."
            )
            continue

        if not matches:
            values = {**desired, "Active": rec.active}
            changes: dict[str, tuple[Any, Any]] = {name: (None, v) for name, v in values.items()}
            if desired_icon:
                changes["Icon"] = (None, desired_icon)
            creates.append(
                RowWrite(
                    name=rec.name,
                    page_id=None,
                    changes=changes,
                    properties=_encode_props(team_types, values),
                    icon=desired_icon,
                )
            )
            continue

        page = matches[0]
        manual_override = bool(page_values(page, [MANUAL_OVERRIDE]).get(MANUAL_OVERRIDE))
        read_names = list(desired)
        if not manual_override:
            read_names.append("Active")
            desired["Active"] = rec.active

        current = page_values(page, read_names)
        changes = {}
        for name, new in desired.items():
            prop_type = team_types[name]
            old = current.get(name)
            if normalize(prop_type, old) != normalize(prop_type, new):
                changes[name] = (old, new)

        old_icon = external_url(page.get("icon"))
        icon_write = desired_icon if desired_icon and desired_icon != old_icon else None
        if icon_write:
            changes["Icon"] = (old_icon, icon_write)

        if not changes:
            unchanged += 1
            continue

        prop_values = {name: new for name, (_, new) in changes.items() if name in team_types}
        updates.append(
            RowWrite(
                name=rec.name,
                page_id=page["id"],
                changes=changes,
                properties=_encode_props(team_types, prop_values),
                icon=icon_write,
            )
        )

    for team_key, matches in by_key.items():
        if team_key in seen_keys:
            continue
        if len(matches) > 1:
            name = page_values(matches[0], ["Name"]).get("Name") or team_key
            warnings.append(
                f"{name}: {len(matches)} Teams pages have Team key {team_key!r}. "
                "Delete the extra ones; this team was skipped."
            )
            continue
        page = matches[0]
        v = page_values(page, ["Name", MANUAL_OVERRIDE, "Active"])
        if not v.get(MANUAL_OVERRIDE) and v.get("Active"):
            name = v.get("Name") or team_key
            updates.append(
                RowWrite(
                    name=name,
                    page_id=page["id"],
                    changes={"Active": (True, False)},
                    properties=_encode_props(team_types, {"Active": False}),
                )
            )
        else:
            unchanged += 1

    return TeamsPlan(tuple(creates), tuple(updates), unchanged, tuple(warnings))


async def fetch_teams(notion: AsyncClient, ds_id: str) -> list[dict[str, Any]]:
    return await call(
        "Read Teams",
        async_collect_paginated_api(notion.data_sources.query, data_source_id=ds_id),
    )


async def apply_recommendations(
    notion: AsyncClient,
    teams_ds: str,
    char_plan: CharacterRecommendPlan,
    teams_plan: TeamsPlan,
    *,
    sleep: Callable[[float], Awaitable[Any]],
    interval: float = WRITE_INTERVAL_SECONDS,
) -> None:
    """Apply Characters and Teams recommendation writes paced under Notion's rate limit."""
    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(interval)
        first = False

    for write in char_plan.writes:
        await pace()
        assert write.page_id is not None
        await call(
            f"Update character {write.name}",
            notion.pages.update(page_id=write.page_id, properties=dict(write.properties)),
        )

    for write in teams_plan.writes:
        await pace()
        extras: dict[str, Any] = {}
        if write.icon:
            extras["icon"] = external_file(write.icon)
        if write.page_id is None:
            await call(
                f"Create team {write.name}",
                notion.pages.create(
                    parent={"type": "data_source_id", "data_source_id": teams_ds},
                    properties=dict(write.properties),
                    **extras,
                ),
            )
        else:
            update_kwargs: dict[str, Any] = dict(extras)
            if write.properties:
                update_kwargs["properties"] = dict(write.properties)
            await call(
                f"Update team {write.name}",
                notion.pages.update(page_id=write.page_id, **update_kwargs),
            )
