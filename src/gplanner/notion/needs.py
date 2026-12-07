"""Materials and Needs sync (DESIGN.md sections 6.1 and 8).

Planning is pure. ``read_build_targets`` turns Characters pages into the
characters you're building. ``plan_materials`` diffs classified materials
against Materials by HoYo item ID. ``plan_needs`` diffs each character's
needs against their Needs rows. ``apply_needs_plan`` then writes, materials
first, since a new Needs row links to its Materials page.

Only script-owned properties are compared or written (section 6.2), so
Owned and Last collected are never touched, and a second run with nothing
changed makes no writes. Needs rows of characters you've stopped building
are moved to the trash. A character whose calculator request failed keeps
their rows as they are.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from notion_client import AsyncClient
from notion_client.helpers import async_collect_paginated_api

from gplanner.models import (
    AmbrData,
    AmbrWeapon,
    BuildTarget,
    CharacterSnapshot,
    Material,
    Talents,
    TalentTargets,
)
from gplanner.notion.client import call
from gplanner.notion.props import (
    bare_id,
    encode,
    external_file,
    external_url,
    normalize,
    page_values,
)
from gplanner.notion.repo import WRITE_INTERVAL_SECONDS
from gplanner.notion.schema import MATERIALS, NEEDS

MATERIAL_KEY = "HoYo item ID"
TARGET_WEAPON_LEVEL = 90
_WEAPON_LABEL_RE = re.compile(r"^(.+?)\s+Lv(\d+)\s+R\d+$")


# Reading Characters


def _whole(value: Any) -> int | None:
    if isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


def _normalize_weapon_name(name: str) -> str:
    return " ".join(name.split()).casefold()


def _index_ambr_weapons(ambr_data: AmbrData | None) -> dict[str, list[AmbrWeapon]]:
    index: dict[str, list[AmbrWeapon]] = {}
    if ambr_data is None:
        return index
    for weapon in ambr_data.weapons.values():
        key = _normalize_weapon_name(weapon.name)
        if key:
            index.setdefault(key, []).append(weapon)
    return index


def _resolve_ambr_weapon(
    name: str, weapons_by_name: Mapping[str, Sequence[AmbrWeapon]]
) -> AmbrWeapon | None:
    matches = weapons_by_name.get(_normalize_weapon_name(name))
    if not matches:
        return None
    # Prefer playable weapon IDs (< 300_000) over trial/quest duplicates (e.g. Exaiphanes Blade).
    return min(matches, key=lambda weapon: (0 if weapon.id < 300_000 else 1, weapon.id))


def read_build_targets(
    pages: Sequence[dict[str, Any]],
    *,
    ambr_data: AmbrData | None = None,
    roster: Sequence[CharacterSnapshot] = (),
) -> tuple[list[BuildTarget], list[str]]:
    """Characters with Building ticked, plus warnings for rows that can't be used."""
    names = [
        "Name",
        "HoYo ID",
        "Element",
        "Level",
        "Normal",
        "Skill",
        "Burst",
        "Weapon",
        "Building",
        "Priority",
        "Ascended at cap",
        "Target level",
        "Target Normal",
        "Target Skill",
        "Target Burst",
    ]
    roster_by_id = {char.hoyo_id: char for char in roster}
    weapons_by_name = _index_ambr_weapons(ambr_data)
    targets: list[BuildTarget] = []
    warnings: list[str] = []
    seen: dict[int, str] = {}
    for page in pages:
        v = page_values(page, names)
        if not v.get("Building"):
            continue
        name = v.get("Name") or "(untitled)"
        hoyo_id = _whole(v.get("HoYo ID"))
        level = _whole(v.get("Level"))
        if hoyo_id is None or level is None:
            warnings.append(f"{name}: Building is ticked but HoYo ID or Level is blank. Skipped.")
            continue
        if hoyo_id in seen:
            warnings.append(f"{name}: another Building row has HoYo ID {hoyo_id}. Skipped.")
            continue
        seen[hoyo_id] = name

        def number(prop: str, row: Mapping[str, Any] = v, row_name: str = name) -> int | None:
            raw = row.get(prop)
            value = _whole(raw)
            if raw is not None and value is None:
                warnings.append(f"{row_name}: {prop} {raw} isn't a whole number. Ignored.")
            return value

        current = [_whole(v.get(slot)) for slot in ("Normal", "Skill", "Burst")]
        talents = None if None in current else Talents(*current)  # type: ignore[arg-type]

        weapon_name: str | None = None
        weapon_id: int | None = None
        weapon_rarity: int | None = None
        weapon_level_current: int | None = None
        weapon_level_target: int | None = None
        snap = roster_by_id.get(hoyo_id)
        if snap is not None:
            weapon_name = snap.weapon.name
            weapon_id = snap.weapon.hoyo_id
            weapon_rarity = snap.weapon.rarity
            weapon_level_current = snap.weapon.level
            weapon_level_target = TARGET_WEAPON_LEVEL
        else:
            raw_weapon = (v.get("Weapon") or "").strip()
            match = _WEAPON_LABEL_RE.match(raw_weapon) if raw_weapon else None
            if match is not None:
                parsed_name = match.group(1).strip()
                parsed_level = int(match.group(2))
                matched = _resolve_ambr_weapon(parsed_name, weapons_by_name)
                if matched is not None:
                    weapon_name = matched.name
                    weapon_id = matched.id
                    weapon_rarity = matched.rarity
                    weapon_level_current = parsed_level
                    weapon_level_target = TARGET_WEAPON_LEVEL

        targets.append(
            BuildTarget(
                page_id=page["id"],
                hoyo_id=hoyo_id,
                name=name,
                element=v.get("Element"),
                priority=number("Priority"),
                level=level,
                ascended_at_cap=bool(v.get("Ascended at cap")),
                talents=talents,
                target_level=number("Target level"),
                target_talents=TalentTargets(
                    normal=number("Target Normal"),
                    skill=number("Target Skill"),
                    burst=number("Target Burst"),
                ),
                weapon_name=weapon_name,
                weapon_id=weapon_id,
                weapon_rarity=weapon_rarity,
                weapon_level_current=weapon_level_current,
                weapon_level_target=weapon_level_target,
            )
        )
    return targets, warnings


# Materials


def material_values(m: Material) -> dict[str, Any]:
    """Script-owned Materials values for one material."""
    values: dict[str, Any] = {
        "Name": m.name,
        MATERIAL_KEY: m.item_id,
        "Type": m.type,
        "Source": m.source,
        "Region": m.region,
        "Farm days": m.farm_days,
        "Resin cost": m.resin_cost,
        "Spawn points": m.spawn_points,
        "Map link": m.map_link,
    }
    if m.owned is not None:
        values["Owned"] = m.owned
    return values


@dataclass(frozen=True)
class MaterialWrite:
    item_id: int
    name: str
    page_id: str | None  # None means create
    changes: Mapping[str, tuple[Any, Any]]
    properties: Mapping[str, Any]
    icon: str | None = None


@dataclass(frozen=True)
class MaterialsPlan:
    creates: tuple[MaterialWrite, ...] = ()
    updates: tuple[MaterialWrite, ...] = ()
    unchanged: int = 0
    # HoYo item ID -> existing page ID, for linking Needs rows.
    existing: Mapping[int, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def _encode(spec_types: Mapping[str, str], values: Mapping[str, Any]) -> dict[str, Any]:
    return {name: encode(spec_types[name], value) for name, value in values.items()}


def plan_materials(materials: Iterable[Material], pages: Sequence[dict[str, Any]]) -> MaterialsPlan:
    types = MATERIALS.expected_types()
    compared = sorted(MATERIALS.script_owned)
    by_key: dict[int, list[dict[str, Any]]] = {}
    for page in pages:
        key = _whole(page_values(page, [MATERIAL_KEY]).get(MATERIAL_KEY))
        if key is not None:
            by_key.setdefault(key, []).append(page)

    warnings: list[str] = []
    existing = {key: matches[0]["id"] for key, matches in by_key.items()}
    for key, matches in by_key.items():
        if len(matches) > 1:
            name = page_values(matches[0], ["Name"]).get("Name") or f"item {key}"
            warnings.append(
                f"{name}: {len(matches)} Materials pages have HoYo item ID {key}. "
                "Needs link to the first; delete the others."
            )

    creates: list[MaterialWrite] = []
    updates: list[MaterialWrite] = []
    unchanged = 0
    for material in sorted(materials, key=lambda m: m.item_id):
        desired = material_values(material)
        matches = by_key.get(material.item_id, [])
        if not matches:
            changes = {name: (None, value) for name, value in desired.items()}
            if material.icon:
                changes["Icon"] = (None, material.icon)
            creates.append(
                MaterialWrite(
                    item_id=material.item_id,
                    name=material.name,
                    page_id=None,
                    changes=changes,
                    properties=_encode(types, desired),
                    icon=material.icon,
                )
            )
            continue
        if len(matches) > 1:
            continue
        current = page_values(matches[0], compared)
        changes = {
            name: (current.get(name), new)
            for name, new in desired.items()
            if normalize(types[name], current.get(name)) != normalize(types[name], new)
        }
        old_icon = external_url(matches[0].get("icon"))
        icon_write = material.icon if material.icon and material.icon != old_icon else None
        if icon_write:
            changes["Icon"] = (old_icon, icon_write)
        if not changes:
            unchanged += 1
            continue
        prop_changes = {name: new for name, (_, new) in changes.items() if name in types}
        updates.append(
            MaterialWrite(
                item_id=material.item_id,
                name=material.name,
                page_id=matches[0]["id"],
                changes=changes,
                properties=_encode(types, prop_changes),
                icon=icon_write,
            )
        )
    return MaterialsPlan(tuple(creates), tuple(updates), unchanged, existing, tuple(warnings))


# Needs


@dataclass(frozen=True)
class NeedRow:
    """One desired Needs row."""

    character_page: str
    character_name: str
    item_id: int
    material_name: str
    quantity: int

    @property
    def key(self) -> str:
        return f"{self.character_name}: {self.material_name}"


@dataclass(frozen=True)
class NeedWrite:
    key: str
    page_id: str | None  # None means create
    changes: Mapping[str, tuple[Any, Any]]
    properties: Mapping[str, Any]  # encoded; a create's Material relation is added on apply
    item_id: int | None = None  # the material a create links to


@dataclass(frozen=True)
class NeedRemoval:
    key: str
    page_id: str
    reason: str


@dataclass(frozen=True)
class NeedsPlan:
    creates: tuple[NeedWrite, ...] = ()
    updates: tuple[NeedWrite, ...] = ()
    removals: tuple[NeedRemoval, ...] = ()
    unchanged: int = 0
    warnings: tuple[str, ...] = ()


def plan_needs(
    desired: Mapping[str, Sequence[NeedRow]],
    keep: Iterable[str],
    pages: Sequence[dict[str, Any]],
    material_items: Mapping[str, int],
) -> NeedsPlan:
    """What to write to Needs.

    ``desired`` maps each refreshed character's page ID to their rows (an
    empty list means they need nothing). ``keep`` lists character page IDs
    whose rows must be left alone, because their calculator request failed.
    ``material_items`` maps Materials page IDs to HoYo item IDs.
    """
    types = NEEDS.expected_types()
    refreshed = {bare_id(page_id) for page_id in desired}
    kept = {bare_id(page_id) for page_id in keep}
    items = {bare_id(page_id): item for page_id, item in material_items.items()}

    warnings: list[str] = []
    removals: list[NeedRemoval] = []
    unchanged = 0
    existing: dict[tuple[str, int], tuple[dict[str, Any], dict[str, Any]]] = {}

    for page in pages:
        values = page_values(page, ["Key", "Character", "Material", "Quantity"])
        key = values.get("Key") or "(untitled)"
        characters = values.get("Character") or ()
        materials = values.get("Material") or ()
        if not (values.get("Key") or characters or materials):
            warnings.append(
                "An empty Needs row (no Key, Character or Material), probably added in "
                "Notion by hand. Delete it there. The script leaves it alone."
            )
            continue
        if len(characters) != 1 or len(materials) != 1:
            warnings.append(
                f"Needs row {key!r} links {len(characters)} characters and {len(materials)} "
                "materials, expected one each. Left as it is."
            )
            continue
        character, material = characters[0], materials[0]
        if character in kept:
            unchanged += 1
            continue
        if character not in refreshed:
            removals.append(NeedRemoval(key, page["id"], "character not being built"))
            continue
        item = items.get(material)
        if item is None:
            removals.append(NeedRemoval(key, page["id"], "its Materials row is gone"))
            continue
        if (character, item) in existing:
            removals.append(NeedRemoval(key, page["id"], "duplicate row"))
            continue
        existing[(character, item)] = (page, values)

    creates: list[NeedWrite] = []
    updates: list[NeedWrite] = []
    wanted: set[tuple[str, int]] = set()
    for character_page, rows in desired.items():
        character = bare_id(character_page)
        for row in rows:
            wanted.add((character, row.item_id))
            new = {"Key": row.key, "Quantity": row.quantity}
            found = existing.get((character, row.item_id))
            if found is None:
                values = {**new, "Character": (character_page,)}
                creates.append(
                    NeedWrite(
                        key=row.key,
                        page_id=None,
                        changes={name: (None, value) for name, value in new.items()},
                        properties=_encode(types, values),
                        item_id=row.item_id,
                    )
                )
                continue
            page, current = found
            changes = {
                name: (current.get(name), value)
                for name, value in new.items()
                if normalize(types[name], current.get(name)) != normalize(types[name], value)
            }
            if not changes:
                unchanged += 1
                continue
            updates.append(
                NeedWrite(
                    key=row.key,
                    page_id=page["id"],
                    changes=changes,
                    properties=_encode(types, {n: v for n, (_, v) in changes.items()}),
                )
            )

    for (character, item), (page, values) in existing.items():
        if (character, item) not in wanted:
            key = values.get("Key") or "(untitled)"
            removals.append(NeedRemoval(key, page["id"], "no longer needed"))

    return NeedsPlan(tuple(creates), tuple(updates), tuple(removals), unchanged, tuple(warnings))


# Reading and writing


async def fetch_all(notion: AsyncClient, ds_id: str, title: str) -> list[dict[str, Any]]:
    return await call(
        f"Read {title}",
        async_collect_paginated_api(notion.data_sources.query, data_source_id=ds_id),
    )


def material_items(pages: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Materials page ID -> HoYo item ID."""
    items = {}
    for page in pages:
        key = _whole(page_values(page, [MATERIAL_KEY]).get(MATERIAL_KEY))
        if key is not None:
            items[page["id"]] = key
    return items


async def apply_needs_plan(
    notion: AsyncClient,
    materials_ds: str,
    needs_ds: str,
    materials: MaterialsPlan,
    needs: NeedsPlan,
    *,
    sleep: Callable[[float], Awaitable[Any]],
    interval: float = WRITE_INTERVAL_SECONDS,
) -> None:
    """Make every write, one at a time, paced under Notion's rate limit."""
    pages = dict(materials.existing)
    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(interval)
        first = False

    for write in materials.creates:
        await pace()
        create_kwargs: dict[str, Any] = {}
        if write.icon:
            create_kwargs["icon"] = external_file(write.icon)
        created = await call(
            f"Create material {write.name}",
            notion.pages.create(
                parent={"type": "data_source_id", "data_source_id": materials_ds},
                properties=dict(write.properties),
                **create_kwargs,
            ),
        )
        pages[write.item_id] = created["id"]
    for write in materials.updates:
        await pace()
        update_kwargs: dict[str, Any] = {}
        if write.properties:
            update_kwargs["properties"] = dict(write.properties)
        if write.icon:
            update_kwargs["icon"] = external_file(write.icon)
        await call(
            f"Update material {write.name}",
            notion.pages.update(page_id=write.page_id, **update_kwargs),
        )

    for write in needs.creates:
        await pace()
        assert write.item_id is not None
        properties = {**write.properties, "Material": encode("relation", [pages[write.item_id]])}
        await call(
            f"Create need {write.key}",
            notion.pages.create(
                parent={"type": "data_source_id", "data_source_id": needs_ds},
                properties=properties,
            ),
        )
    for write in needs.updates:
        await pace()
        await call(
            f"Update need {write.key}",
            notion.pages.update(page_id=write.page_id, properties=dict(write.properties)),
        )
    for removal in needs.removals:
        await pace()
        await call(
            f"Remove need {removal.key}",
            notion.pages.update(page_id=removal.page_id, in_trash=True),
        )
