"""Daily Log sync (DESIGN.md sections 6.1, 6.3 and 8).

Reading turns Characters, Materials and Needs pages into the planner's farm
inputs. Planning is pure: ``plan_daily`` matches the day's page and works out
which script-owned properties changed and what the body needs. ``apply_daily``
then writes.

The body follows section 6.3. The script owns everything from the top down
to the map block. A to-do's tick is yours, so blocks are edited without
``checked`` and a rewrite carries ticks over by the to-do's key. Blocks below
the map are yours and never touched.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from notion_client import AsyncClient
from notion_client.helpers import async_collect_paginated_api

from gplanner.clock import Clock
from gplanner.models import (
    UNCLASSIFIED,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
    PageBlock,
    Segment,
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
from gplanner.notion.schema import DAILY
from gplanner.planner.daily import MAP_HEADING, DailyPage

KIND_DAILY = "Daily"
SYNCED_AT = "Synced at"
MAP_EMBED_PREFIX = "https://act.hoyolab.com/ys/app/interactive-map/"
# Notion's limit for one rich text object.
MAX_TEXT = 2000
TEXT_KINDS = ("heading_2", "paragraph", "bulleted_list_item", "to_do")


# Reading the farm inputs


def _whole(value: Any) -> int | None:
    if not isinstance(value, bool) and isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


def _formula(page: Mapping[str, Any], name: str) -> Any:
    """A formula's value: a number, a date's start, a string or a boolean."""
    prop = page["properties"].get(name)
    if not prop or prop.get("type") != "formula":
        return None
    result = prop["formula"] or {}
    value = result.get(result.get("type", ""))
    if result.get("type") == "date":
        return value["start"] if value else None
    return value


def read_farm(
    characters: Sequence[dict[str, Any]],
    materials: Sequence[dict[str, Any]],
    needs: Sequence[dict[str, Any]],
) -> tuple[list[FarmCharacter], list[FarmMaterial], list[FarmNeed]]:
    """Notion pages as the planner's inputs. Page IDs come back without dashes."""
    farm_characters = []
    char_names = [
        "Name",
        "Priority",
        "HoYo ID",
        "Building",
        "Build status",
        "Recommended set",
        "Build check",
    ]
    for page in characters:
        v = page_values(page, char_names)
        building = bool(v["Building"]) if "Building" in v else True
        farm_characters.append(
            FarmCharacter(
                bare_id(page["id"]),
                v.get("Name") or "(untitled)",
                _whole(v.get("Priority")),
                icon=external_url(page.get("icon")),
                cover=external_url(page.get("cover")),
                hoyo_id=_whole(v.get("HoYo ID")),
                building=building,
                build_status=v.get("Build status"),
                recommended_set=v.get("Recommended set") or "",
                build_check=v.get("Build check") or "",
            )
        )

    farm_materials = []
    mat_names = [
        "Name",
        "HoYo item ID",
        "Type",
        "Source",
        "Region",
        "Farm days",
        "Resin cost",
        "Map link",
    ]
    for page in materials:
        v = page_values(page, mat_names)
        farm_materials.append(
            FarmMaterial(
                page_id=bare_id(page["id"]),
                name=v.get("Name") or "(untitled)",
                type=v.get("Type") or UNCLASSIFIED,
                source=v.get("Source") or "",
                region=v.get("Region"),
                farm_days=tuple(v.get("Farm days") or ()),
                map_link=v.get("Map link"),
                short_by=_whole(_formula(page, "Short by")),
                back_at=_formula(page, "Back at"),
                icon=external_url(page.get("icon")),
                item_id=_whole(v.get("HoYo item ID")),
                resin_cost=_whole(v.get("Resin cost")),
            )
        )

    farm_needs = []
    for page in needs:
        v = page_values(page, ["Character", "Material", "Quantity"])
        chars, mats = v.get("Character") or (), v.get("Material") or ()
        quantity = _whole(v.get("Quantity"))
        if len(chars) == 1 and len(mats) == 1 and quantity:
            farm_needs.append(FarmNeed(chars[0], mats[0], quantity))
    return farm_characters, farm_materials, farm_needs


def read_teams(pages: Sequence[dict[str, Any]]) -> list[FarmTeam]:
    """Teams pages as the daily planner and snapshot exporter read them."""
    names = ["Name", "Team key", "Active", "Members", "Readiness %", "Archetype", "Notes"]
    teams: list[FarmTeam] = []
    for page in pages:
        v = page_values(page, names)
        members = tuple(bare_id(m) for m in (v.get("Members") or ()))
        teams.append(
            FarmTeam(
                page_id=bare_id(page["id"]),
                name=v.get("Name") or "(untitled)",
                team_key=(v.get("Team key") or "").strip(),
                active=bool(v.get("Active")),
                member_pages=members,
                readiness_pct=_whole(v.get("Readiness %")),
                archetype=v.get("Archetype") or "",
                notes=v.get("Notes") or "",
            )
        )
    return teams


# Blocks


@dataclass(frozen=True)
class ExistingBlock:
    id: str
    block: PageBlock
    checked: bool = False


def _merge(segments: Sequence[Segment]) -> tuple[Segment, ...]:
    """Join neighbouring runs with the same link, since Notion may split or join them."""
    merged: list[Segment] = []
    for segment in segments:
        if not segment.text:
            continue
        if merged and merged[-1].link == segment.link:
            merged[-1] = Segment(merged[-1].text + segment.text, segment.link)
        else:
            merged.append(segment)
    return tuple(merged)


def _rich_text(segments: Sequence[Segment]) -> list[dict[str, Any]]:
    parts = []
    for segment in _merge(segments):
        text: dict[str, Any] = {"content": segment.text[:MAX_TEXT]}
        if segment.link:
            text["link"] = {"url": segment.link}
        parts.append({"type": "text", "text": text})
    return parts


def encode_block(block: PageBlock, *, checked: bool = False) -> dict[str, Any]:
    """The block as Notion's API takes it in a create or append."""
    if block.kind == "embed":
        return {"type": "embed", "embed": {"url": block.url}}
    if block.kind == "synced_block":
        return {
            "type": "synced_block",
            "synced_block": {"synced_from": {"type": "block_id", "block_id": block.synced_from}},
        }
    if block.kind == "image":
        return {"type": "image", "image": external_file(block.url or "")}
    if block.kind == "divider":
        return {"type": "divider", "divider": {}}
    body: dict[str, Any] = {"rich_text": _rich_text(block.segments)}
    if block.kind == "to_do":
        body["checked"] = checked
    elif block.kind == "callout" and block.icon:
        body["icon"] = external_file(block.icon)
    return {"type": block.kind, block.kind: body}


def encode_block_update(block: PageBlock) -> dict[str, Any]:
    """The payload for ``notion.blocks.update`` (without ``to_do.checked``)."""
    if block.kind == "embed":
        return {"embed": {"url": block.url}}
    if block.kind == "image":
        return {"image": external_file(block.url or "")}
    if block.kind == "divider":
        return {"divider": {}}
    body: dict[str, Any] = {"rich_text": _rich_text(block.segments)}
    if block.kind == "callout" and block.icon:
        body["icon"] = external_file(block.icon)
    return {block.kind: body}


def decode_block(raw: Mapping[str, Any]) -> ExistingBlock:
    """A block as a children listing returns it."""
    kind = raw["type"]
    body = raw.get(kind) or {}
    if kind == "embed":
        return ExistingBlock(raw["id"], PageBlock("embed", url=body.get("url")))
    if kind == "synced_block":
        source = (body.get("synced_from") or {}).get("block_id")
        return ExistingBlock(raw["id"], PageBlock("synced_block", synced_from=source))
    if kind == "image":
        return ExistingBlock(raw["id"], PageBlock("image", url=external_url(body)))
    if kind == "divider":
        return ExistingBlock(raw["id"], PageBlock("divider"))
    segments = [
        Segment(part.get("plain_text", ""), part.get("href"))
        for part in body.get("rich_text") or ()
    ]
    if kind == "callout":
        return ExistingBlock(
            raw["id"],
            PageBlock("callout", _merge(segments), icon=external_url(body.get("icon"))),
        )
    return ExistingBlock(
        raw["id"], PageBlock(kind, _merge(segments)), checked=bool(body.get("checked"))
    )


def _is_map(blocks: Sequence[ExistingBlock], index: int, map_block_id: str | None) -> bool:
    block = blocks[index].block
    if block.kind == "embed":
        return bool(block.url and block.url.startswith(MAP_EMBED_PREFIX))
    if block.kind != "synced_block":
        return False
    if map_block_id and block.synced_from and bare_id(block.synced_from) == bare_id(map_block_id):
        return True
    # A synced copy right under the Map heading, even if NOTION_MAP_BLOCK_ID changed since.
    previous = blocks[index - 1].block if index else None
    return previous is not None and previous.kind == "heading_2" and previous.text == MAP_HEADING


def block_layout(block: PageBlock) -> tuple[str, str]:
    key = bare_id(block.key) if block.kind == "synced_block" else block.key
    return block.kind, key


def same_block_content(a: PageBlock, b: PageBlock) -> bool:
    return _merge(a.segments) == _merge(b.segments) and a.url == b.url and a.icon == b.icon


@dataclass(frozen=True)
class BodyPlan:
    # Blocks edited in place: (block ID, new content). Ticks aren't sent.
    updates: tuple[tuple[str, PageBlock], ...] = ()
    # A rewrite: new blocks go in after `insert_after`, then `trash` goes to the trash.
    insert: tuple[dict[str, Any], ...] = ()
    insert_after: str | None = None
    trash: tuple[str, ...] = ()
    warning: str | None = None

    @property
    def writes(self) -> int:
        return len(self.updates) + (1 if self.insert else 0) + len(self.trash)


def plan_body(
    desired: Sequence[PageBlock],
    existing: Sequence[ExistingBlock],
    map_block_id: str | None,
) -> BodyPlan:
    """What the script-owned part of an existing page needs (section 6.3)."""
    last_map = max(
        (i for i in range(len(existing)) if _is_map(existing, i, map_block_id)), default=None
    )
    if last_map is None:
        return BodyPlan(
            warning="The daily page has no map block, so the script left its body alone. "
            "Delete the page to have it rebuilt."
        )
    owned = existing[: last_map + 1]

    if [block_layout(e.block) for e in owned] == [block_layout(b) for b in desired]:
        updates = tuple(
            (e.id, new)
            for e, new in zip(owned, desired, strict=True)
            if not same_block_content(e.block, new)
        )
        return BodyPlan(updates=updates)

    ticks: dict[str, bool] = {}
    for e in owned:
        if e.block.kind == "to_do":
            ticks[e.block.key] = ticks.get(e.block.key, False) or e.checked
    insert = tuple(encode_block(b, checked=ticks.get(b.key, False)) for b in desired)
    return BodyPlan(insert=insert, insert_after=owned[-1].id, trash=tuple(e.id for e in owned))


# Properties


def daily_values(page: DailyPage) -> dict[str, Any]:
    """Script-owned Daily Log values, except Synced at.

    The resin and commission values are left out when Real-Time Notes
    failed, so a bad run never blanks them.
    """
    values: dict[str, Any] = {
        "Title": page.title,
        "Server day": page.server_day.isoformat(),
        "Kind": KIND_DAILY,
    }
    if page.has_notes:
        values.update(
            {
                "Resin at sync": page.resin_at_sync,
                "Resin full at": page.resin_full_at,
                "Commissions": page.commissions,
                "Weekly boss discounts left": page.weekly_discounts_left,
            }
        )
    return values


def _instant(clock: Clock, value: Any) -> datetime | None:
    return clock.parse(value) if value else None


def _same(clock: Clock, name: str, old: Any, new: Any) -> bool:
    prop_type = DAILY.property_type(name)
    if prop_type == "date" and "T" in str(old or "") + str(new or ""):
        # Notion may read a time back in another offset or with milliseconds.
        return _instant(clock, old) == _instant(clock, new)
    return normalize(prop_type, old) == normalize(prop_type, new)


def find_daily_pages(pages: Sequence[dict[str, Any]], page: DailyPage) -> list[dict[str, Any]]:
    day = page.server_day.isoformat()
    matches = []
    for candidate in pages:
        v = page_values(candidate, ["Server day", "Kind"])
        if (v.get("Server day") or "")[:10] == day and v.get("Kind") == KIND_DAILY:
            matches.append(candidate)
    return matches


@dataclass(frozen=True)
class DailyPlan:
    title: str
    page_id: str | None  # None means create
    changes: Mapping[str, tuple[Any, Any]] = field(default_factory=dict)
    properties: Mapping[str, Any] = field(default_factory=dict)  # encoded
    children: tuple[dict[str, Any], ...] = ()  # a create's blocks
    body: BodyPlan = field(default_factory=BodyPlan)
    icon: str | None = None
    cover: str | None = None
    skipped: bool = False
    warnings: tuple[str, ...] = ()

    @property
    def writes(self) -> bool:
        if self.skipped:
            return False
        return (
            self.page_id is None
            or bool(self.properties)
            or self.body.writes > 0
            or bool(self.icon or self.cover)
        )


def _encode(values: Mapping[str, Any]) -> dict[str, Any]:
    return {name: encode(DAILY.property_type(name), value) for name, value in values.items()}


def plan_daily(
    page: DailyPage,
    pages: Sequence[dict[str, Any]],
    existing_blocks: Sequence[ExistingBlock] | None,
    *,
    clock: Clock,
    synced_at: str,
    map_block_id: str | None,
) -> DailyPlan:
    """What to write so the day's Daily Log page matches ``page``.

    ``pages`` are the Daily Log pages. ``existing_blocks`` are the matched
    page's top-level blocks, or None when there's no single match.
    """
    desired = daily_values(page)
    matches = find_daily_pages(pages, page)
    if len(matches) > 1:
        return DailyPlan(
            page.title,
            None,
            skipped=True,
            warnings=(
                f"{len(matches)} Daily Log pages for {page.title}. Delete the extra ones; "
                "none of them was updated.",
            ),
        )
    if not matches:
        values = {**desired, SYNCED_AT: synced_at}
        return DailyPlan(
            page.title,
            None,
            changes={name: (None, value) for name, value in values.items()},
            properties=_encode(values),
            children=tuple(encode_block(b) for b in page.blocks),
            icon=page.icon,
            cover=page.cover,
        )

    current = page_values(matches[0], list(desired))
    changes = {
        name: (current.get(name), new)
        for name, new in desired.items()
        if not _same(clock, name, current.get(name), new)
    }
    old_icon = external_url(matches[0].get("icon"))
    icon_write = page.icon if page.icon and page.icon != old_icon else None
    old_cover = external_url(matches[0].get("cover"))
    cover_write = page.cover if page.cover and page.cover != old_cover else None
    body = plan_body(page.blocks, existing_blocks or (), map_block_id)
    values = {name: new for name, (_, new) in changes.items()}
    if changes or body.writes or icon_write or cover_write:
        values[SYNCED_AT] = synced_at
    warnings = (body.warning,) if body.warning else ()
    return DailyPlan(
        page.title,
        matches[0]["id"],
        changes=changes,
        properties=_encode(values) if values else {},
        body=body,
        icon=icon_write,
        cover=cover_write,
        warnings=warnings,
    )


# Reading and writing


async def fetch_blocks(notion: AsyncClient, page_id: str) -> list[ExistingBlock]:
    raw = await call(
        "Read the daily page",
        async_collect_paginated_api(notion.blocks.children.list, block_id=page_id),
    )
    return [decode_block(block) for block in raw]


async def apply_daily(
    notion: AsyncClient,
    ds_id: str,
    plan: DailyPlan,
    *,
    sleep: Callable[[float], Awaitable[Any]],
    interval: float = WRITE_INTERVAL_SECONDS,
) -> None:
    """Make the plan's writes one at a time, paced under Notion's rate limit."""
    if not plan.writes:
        return
    if plan.page_id is None:
        create_kwargs: dict[str, Any] = {}
        if plan.icon:
            create_kwargs["icon"] = external_file(plan.icon)
        if plan.cover:
            create_kwargs["cover"] = external_file(plan.cover)
        await call(
            f"Create daily page {plan.title}",
            notion.pages.create(
                parent={"type": "data_source_id", "data_source_id": ds_id},
                properties=dict(plan.properties),
                children=list(plan.children),
                **create_kwargs,
            ),
        )
        return

    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(interval)
        first = False

    body = plan.body
    for block_id, block in body.updates:
        await pace()
        change = encode_block_update(block)
        await call("Update a daily page block", notion.blocks.update(block_id=block_id, **change))
    if body.insert:
        await pace()
        await call(
            "Rewrite the daily page",
            notion.blocks.children.append(
                block_id=plan.page_id, children=list(body.insert), after=body.insert_after
            ),
        )
    for block_id in body.trash:
        await pace()
        await call("Trash an old daily page block", notion.blocks.delete(block_id=block_id))
    if plan.properties or plan.icon or plan.cover:
        await pace()
        update_kwargs: dict[str, Any] = {}
        if plan.properties:
            update_kwargs["properties"] = dict(plan.properties)
        if plan.icon:
            update_kwargs["icon"] = external_file(plan.icon)
        if plan.cover:
            update_kwargs["cover"] = external_file(plan.cover)
        await call(
            f"Update daily page {plan.title}",
            notion.pages.update(page_id=plan.page_id, **update_kwargs),
        )
