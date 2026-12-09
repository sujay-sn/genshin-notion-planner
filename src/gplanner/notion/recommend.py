"""The plan's Characters properties and the Teams database (DESIGN.md sections 6.1, 6.2, 8).

Notion is a copy of the plan, so everything here is written from the run's own
values and a Notion edit is overwritten. Planning is pure: ``plan_characters``
diffs each character's planned properties against Characters, and ``plan_teams``
upserts teams by ``Team key`` and switches off teams that dropped out of the
plan. ``apply_recommendations`` writes, paced under Notion's rate limit.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Any

from notion_client import AsyncClient
from notion_client.helpers import async_collect_paginated_api

from gplanner.notion.client import call
from gplanner.notion.props import encode, external_file, external_url, normalize, page_values
from gplanner.notion.repo import WRITE_INTERVAL_SECONDS, RowWrite
from gplanner.notion.schema import CHARACTERS, TEAMS
from gplanner.planner.recommend import TeamRecommendation

CHAR_KEY = "HoYo ID"
TEAM_KEY = "Team key"
LAST_SYNCED = "Last synced"
MANUAL_OVERRIDE = "Manual override"


def _whole(value: Any) -> int | None:
    if not isinstance(value, bool) and isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


def pages_by_hoyo_id(
    pages: Sequence[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], list[str]]:
    """HoYo ID -> its Characters page. Extra pages for the same ID get a warning."""
    by_id: dict[int, dict[str, Any]] = {}
    warnings: list[str] = []
    for page in pages:
        v = page_values(page, ["Name", CHAR_KEY])
        hoyo_id = _whole(v.get(CHAR_KEY))
        if hoyo_id is None:
            continue
        if hoyo_id in by_id:
            name = v.get("Name") or f"HoYo ID {hoyo_id}"
            warnings.append(
                f"{name}: more than one Characters page has HoYo ID {hoyo_id}. "
                "Delete the extra ones; only the first is kept up to date."
            )
            continue
        by_id[hoyo_id] = page
    return by_id, warnings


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


def plan_characters(
    desired: Mapping[int, Mapping[str, Any]],
    names: Mapping[int, str],
    character_pages: Mapping[int, Mapping[str, Any]],
    synced_at: str,
) -> CharacterRecommendPlan:
    """Updates so each character's plan properties match ``desired`` (property -> value).

    A character with no page yet is skipped: the roster sync creates it, and the
    next run fills it in.
    """
    char_types = CHARACTERS.expected_types()
    updates: list[RowWrite] = []
    unchanged = 0
    for hoyo_id, values in desired.items():
        page = character_pages.get(hoyo_id)
        if page is None:
            continue
        current = page_values(page, list(values))
        changes = {
            name: (current.get(name), new)
            for name, new in values.items()
            if normalize(char_types[name], current.get(name)) != normalize(char_types[name], new)
        }
        if not changes:
            unchanged += 1
            continue
        written = {name: new for name, (_, new) in changes.items()}
        written[LAST_SYNCED] = synced_at
        updates.append(
            RowWrite(
                name=names.get(hoyo_id, f"HoYo ID {hoyo_id}"),
                page_id=page["id"],
                changes=changes,
                properties=_encode_props(char_types, written),
            )
        )
    return CharacterRecommendPlan(tuple(updates), unchanged)


def plan_teams(
    recommendations: Sequence[TeamRecommendation],
    team_pages: Sequence[dict[str, Any]],
    character_pages_by_hoyo_id: Mapping[int, Mapping[str, Any]],
    *,
    pinned: Set[str] = frozenset(),
) -> TeamsPlan:
    """Creates and updates so Teams matches the plan.

    ``pinned`` holds the keys of teams pinned in the app, written as Manual override.
    A team that dropped out of the plan is switched off and unpinned.
    """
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

    def duplicate(name: str, key: str, count: int) -> str:
        return (
            f"{name}: {count} Teams pages have Team key {key!r}. "
            "Delete the extra ones; this team was skipped."
        )

    def diff(page: Mapping[str, Any], desired: Mapping[str, Any]) -> dict[str, tuple[Any, Any]]:
        current = page_values(page, list(desired))
        return {
            name: (current.get(name), new)
            for name, new in desired.items()
            if normalize(team_types[name], current.get(name)) != normalize(team_types[name], new)
        }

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
            "Active": rec.active,
            MANUAL_OVERRIDE: rec.key in pinned,
        }
        desired_icon = rec.icon_url
        matches = by_key.get(rec.key, [])

        if len(matches) > 1:
            warnings.append(duplicate(rec.name, rec.key, len(matches)))
            continue

        if not matches:
            changes: dict[str, tuple[Any, Any]] = {name: (None, v) for name, v in desired.items()}
            if desired_icon:
                changes["Icon"] = (None, desired_icon)
            creates.append(
                RowWrite(
                    name=rec.name,
                    page_id=None,
                    changes=changes,
                    properties=_encode_props(team_types, desired),
                    icon=desired_icon,
                )
            )
            continue

        page = matches[0]
        changes = diff(page, desired)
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
        name = page_values(matches[0], ["Name"]).get("Name") or team_key
        if len(matches) > 1:
            warnings.append(duplicate(name, team_key, len(matches)))
            continue
        changes = diff(matches[0], {"Active": False, MANUAL_OVERRIDE: False})
        if not changes:
            unchanged += 1
            continue
        updates.append(
            RowWrite(
                name=name,
                page_id=matches[0]["id"],
                changes=changes,
                properties=_encode_props(team_types, {n: v for n, (_, v) in changes.items()}),
            )
        )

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
    """Apply Characters and Teams writes paced under Notion's rate limit."""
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
