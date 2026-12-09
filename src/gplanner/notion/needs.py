"""Materials and Needs, written from the plan (DESIGN.md sections 6.1, 6.2 and 8).

Planning is pure. ``plan_materials`` diffs the run's materials against
Materials by HoYo item ID, including Owned and the Last collected time from
the app. ``plan_needs`` diffs each character's needs against their Needs
rows. ``apply_needs_plan`` then writes, materials first, since a new Needs
row links to its Materials page.

A second run with nothing changed makes no writes. Needs rows of characters
no longer being built are moved to the trash. A character whose calculator
request failed keeps their rows as they are.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from notion_client import AsyncClient
from notion_client.helpers import async_collect_paginated_api

from gplanner.clock import Clock
from gplanner.models import Material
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


def _whole(value: Any) -> int | None:
    if isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


# Materials


def material_values(m: Material, collected_at: str | None = None) -> dict[str, Any]:
    """Materials values for one material, as the plan has them.

    ``collected_at`` is when you last ticked it as gathered in the app. A blank Owned
    or Last collected is written as blank, so Notion's Short by and Back at match the plan.
    """
    return {
        "Name": m.name,
        MATERIAL_KEY: m.item_id,
        "Type": m.type,
        "Source": m.source,
        "Region": m.region,
        "Farm days": m.farm_days,
        "Resin cost": m.resin_cost,
        "Spawn points": m.spawn_points,
        "Map link": m.map_link,
        "Owned": m.owned,
        "Last collected": collected_at,
    }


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


def plan_materials(
    materials: Iterable[Material],
    pages: Sequence[dict[str, Any]],
    *,
    collected: Mapping[int, str] | None = None,
    clock: Clock | None = None,
) -> MaterialsPlan:
    """``collected`` maps HoYo item ID -> when it was last gathered. With ``clock``, dates
    are compared as instants, since Notion may read a time back in another form."""
    types = MATERIALS.expected_types()
    compared = sorted(MATERIALS.script_owned)
    collected = collected or {}

    def same(name: str, old: Any, new: Any) -> bool:
        if types[name] == "date" and clock is not None and old and new:
            return clock.parse(str(old)) == clock.parse(str(new))
        return normalize(types[name], old) == normalize(types[name], new)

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
        desired = material_values(material, collected.get(material.item_id))
        matches = by_key.get(material.item_id, [])
        if not matches:
            desired = {name: value for name, value in desired.items() if value is not None}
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
            if not same(name, current.get(name), new)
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
