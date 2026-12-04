"""The daily page's content (DESIGN.md section 6.3).

Pure: given the server day, Real-Time Notes and what Notion holds for
Characters, Materials and Needs, work out the Daily Log properties and the
page's blocks. No network calls. Date math goes through ``Clock``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from gplanner.clock import Clock, day_title, duration_text, weekday_name, weekday_short
from gplanner.models import (
    UNCLASSIFIED,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    PageBlock,
    Segment,
)
from gplanner.planner.classify import LOCAL_SPECIALTY, TALENT_BOOK, WEAPON_MATERIAL

MAP_URL = (
    "https://act.hoyolab.com/ys/app/interactive-map/index.html"
    "?bbs_presentation_style=no_header&lang=en-us#/map/2"
)
# Materials tied to a domain day go first (section 6.3).
DAY_BOUND = frozenset({TALENT_BOOK, WEAPON_MATERIAL})
# The Type data/material_overrides.yaml gives weekly boss drops.
WEEKLY_BOSS_DROP = "Weekly boss drop"
# Keeps the page under Notion's 100 blocks per request.
MAX_FARM_ITEMS = 50
MAX_WARNINGS = 20

CHECKLIST_HEADING = "Checklist"
FARM_HEADING = "Farm list"
MAP_HEADING = "Map"
WARNINGS_HEADING = "Warnings"
WEEKLY_HEADING = "Weekly"


@dataclass(frozen=True)
class FarmItem:
    material: FarmMaterial
    characters: tuple[FarmCharacter, ...]
    back_at: datetime | None  # set only while a specialty hasn't respawned yet


@dataclass(frozen=True)
class DailyPage:
    """One Daily Log page: its script-owned values and its blocks."""

    server_day: date
    title: str
    has_notes: bool
    # Only meaningful when has_notes. resin_full_at None means already full.
    resin_at_sync: int | None
    resin_full_at: str | None
    commissions: str | None
    weekly_discounts_left: int | None
    blocks: tuple[PageBlock, ...]
    farm: tuple[FarmItem, ...]
    icon: str | None = None
    cover: str | None = None
    warnings: tuple[str, ...] = ()


def _priority_key(character: FarmCharacter) -> tuple[bool, int, str]:
    return (character.priority is None, character.priority or 0, character.name)


def _users(
    needs: Iterable[FarmNeed], characters: Mapping[str, FarmCharacter]
) -> dict[str, tuple[FarmCharacter, ...]]:
    """Material page ID -> characters needing it, highest priority first."""
    by_material: dict[str, list[FarmCharacter]] = {}
    for need in needs:
        character = characters.get(need.character_page)
        if character is None or need.quantity <= 0:
            continue
        users = by_material.setdefault(need.material_page, [])
        if character not in users:
            users.append(character)
    return {page: tuple(sorted(users, key=_priority_key)) for page, users in by_material.items()}


def farm_list(
    clock: Clock,
    now: datetime,
    materials: Iterable[FarmMaterial],
    characters: Iterable[FarmCharacter],
    needs: Iterable[FarmNeed],
) -> tuple[FarmItem, ...]:
    """Materials you're short on that are farmable on today's server day, in order."""
    today = weekday_short(clock.server_day(now))
    users = _users(needs, {c.page_id: c for c in characters})
    items: list[FarmItem] = []
    for material in materials:
        if material.type == UNCLASSIFIED or today not in material.farm_days:
            continue
        if not material.short_by or material.short_by <= 0:
            continue
        back_at = None
        if material.back_at:
            parsed = clock.parse(material.back_at)
            if parsed > clock.now_utc(now):
                back_at = parsed
        items.append(FarmItem(material, users.get(material.page_id, ()), back_at))

    def order(item: FarmItem) -> tuple[int, bool, int, str]:
        first = item.characters[0] if item.characters else None
        return (
            0 if item.material.type in DAY_BOUND else 1,
            first is None or first.priority is None,
            (first.priority or 0) if first else 0,
            item.material.name,
        )

    return tuple(sorted(items, key=order))


def unclassified_warnings(
    materials: Iterable[FarmMaterial],
    characters: Iterable[FarmCharacter],
    needs: Iterable[FarmNeed],
) -> list[str]:
    """One warning per Unclassified material someone still needs."""
    users = _users(needs, {c.page_id: c for c in characters})
    warnings = []
    for material in sorted(materials, key=lambda m: m.name):
        if material.type != UNCLASSIFIED or not material.short_by or material.short_by <= 0:
            continue
        names = ", ".join(c.name for c in users.get(material.page_id, ()))
        needed_by = f", needed by {names}" if names else ""
        warnings.append(
            f"Unclassified: {material.name}{needed_by}. Add it to data/material_overrides.yaml."
        )
    return warnings


def _where(material: FarmMaterial) -> str:
    if material.type == LOCAL_SPECIALTY:
        return material.region or ""
    return material.source


def farm_block(item: FarmItem, clock: Clock, now: datetime) -> PageBlock:
    """A farm to-do, like "Glaze Lily: 18 short, for Zibai. Liyue. route"."""
    m = item.material
    text = f"{m.name}: {m.short_by:,} short"
    if item.characters:
        text += f", for {', '.join(c.name for c in item.characters)}"
    text += "."
    where = _where(m)
    if where:
        text += f" {where}."
    if item.back_at is not None:
        text += f" Back {clock.display_time(item.back_at, now)}."
    segments = [Segment(text)]
    if m.map_link:
        segments = [Segment(text + " "), Segment("route", m.map_link)]
    return PageBlock("to_do", tuple(segments))


def _paragraph(text: str) -> PageBlock:
    return PageBlock("paragraph", (Segment(text),))


def _heading(text: str) -> PageBlock:
    return PageBlock("heading_2", (Segment(text),))


def _todo(text: str) -> PageBlock:
    return PageBlock("to_do", (Segment(text),))


def _checklist(notes: DailyNotes | None) -> list[PageBlock]:
    if notes is None:
        return [_todo(label) for label in ("Commissions", "Spend resin", "Expeditions", "Teapot")]
    commissions = f"Commissions: {notes.completed_commissions}/{notes.max_commissions} done"
    if notes.commission_reward_claimed:
        commissions += ", reward claimed"
    if notes.expeditions_out:
        expeditions = (
            f"Expeditions: {notes.expeditions_finished} of {notes.expeditions_out} back, "
            f"{notes.max_expeditions} slots"
        )
    else:
        expeditions = f"Expeditions: none out, {notes.max_expeditions} slots"
    return [
        _todo(commissions),
        _todo(f"Spend resin: {notes.current_resin}/{notes.max_resin}"),
        _todo(expeditions),
        _todo(f"Teapot: {notes.realm_currency}/{notes.max_realm_currency} realm currency"),
    ]


def weekly_blocks(notes: DailyNotes | None, materials: Iterable[FarmMaterial]) -> list[PageBlock]:
    """The weekly block for server Mondays (section 6.3).

    Weekly bosses with discounts left and the drops you're short on, the
    reputation bounties, and the Parametric Transformer if you have one.
    """
    bosses = "Weekly bosses"
    if notes is not None:
        bosses += f": {notes.weekly_discounts_left} of {notes.max_weekly_discounts} discounts left"
    drops = sorted(
        (m for m in materials if m.type == WEEKLY_BOSS_DROP and m.short_by and m.short_by > 0),
        key=lambda m: m.name,
    )
    if drops:
        listed = ", ".join(f"{m.name} ({m.source})" if m.source else m.name for m in drops)
        bosses += f"{'.' if notes is not None else ':'} Short on {listed}"
    blocks = [_heading(WEEKLY_HEADING), _todo(bosses), _todo("Reputation bounties")]
    if notes is None:
        blocks.append(_todo("Parametric Transformer"))
    elif notes.transformer_ready_in_seconds is not None:
        wait = notes.transformer_ready_in_seconds
        state = "ready" if wait == 0 else f"back in {duration_text(wait)}"
        blocks.append(_todo(f"Parametric Transformer: {state}"))
    return blocks


def map_block(map_block_id: str | None) -> PageBlock:
    """A synced copy of your sized map block if you set one up, else a plain embed."""
    if map_block_id:
        return PageBlock("synced_block", synced_from=map_block_id)
    return PageBlock("embed", url=MAP_URL)


def _domain_banners(farm: Sequence[FarmItem]) -> list[PageBlock]:
    """One callout banner per day-bound domain that has an icon URL."""
    grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
    for item in farm:
        m = item.material
        if m.type not in DAY_BOUND or not m.source or not m.icon:
            continue
        key = (m.source, m.region)
        entry = grouped.setdefault(key, {"icon": m.icon, "materials": [], "characters": []})
        if m.name not in entry["materials"]:
            entry["materials"].append(m.name)
        for char in item.characters:
            if char.name not in entry["characters"]:
                entry["characters"].append(char.name)

    banners: list[PageBlock] = []
    for (source, region), entry in grouped.items():
        where = f"{source} ({region})" if region else source
        text = f"{where} — {', '.join(entry['materials'])}"
        if entry["characters"]:
            text += f" · for {', '.join(entry['characters'])}"
        banners.append(PageBlock("callout", (Segment(text),), icon=entry["icon"]))
    return banners


def _page_visuals(
    farm: Sequence[FarmItem], characters: Sequence[FarmCharacter]
) -> tuple[str | None, str | None]:
    """Pick Daily Log icon and cover from the top-priority character being farmed."""
    candidates = [
        *(c for item in farm for c in item.characters),
        *sorted(characters, key=_priority_key),
    ]
    icon = next((c.icon for c in candidates if c.icon), None)
    cover = next((c.cover for c in candidates if c.cover), None)
    return icon, cover


def build_daily(
    clock: Clock,
    now: datetime,
    *,
    notes: DailyNotes | None,
    materials: Sequence[FarmMaterial],
    characters: Sequence[FarmCharacter],
    needs: Sequence[FarmNeed],
    warnings: Sequence[str] = (),
    map_block_id: str | None = None,
) -> DailyPage:
    """The whole page for the server day ``now`` falls in."""
    day = clock.server_day(now)
    farm = farm_list(clock, now, materials, characters, needs)
    all_warnings = [*warnings, *unclassified_warnings(materials, characters, needs)]

    reset = clock.display_time(clock.next_reset_utc(now), now)
    blocks: list[PageBlock] = [_paragraph(f"Server: {weekday_name(day)}. Next reset {reset}.")]
    resin_full_at = None
    if notes is None:
        blocks.append(_paragraph("Resin and commissions unavailable this run. See warnings."))
    else:
        if notes.resin_full_in_seconds > 0:
            full = clock.in_seconds(notes.resin_full_in_seconds, now)
            resin_full_at = clock.to_local(full).isoformat()
            resin = f"full at {clock.display_time(full, now)}"
        else:
            resin = "full now"
        blocks.append(
            _paragraph(
                f"Resin {notes.current_resin}/{notes.max_resin}, {resin}. "
                f"Commissions {notes.completed_commissions}/{notes.max_commissions}."
            )
        )

    if all_warnings:
        blocks.append(_heading(WARNINGS_HEADING))
        shown = all_warnings[:MAX_WARNINGS]
        blocks.extend(PageBlock("bulleted_list_item", (Segment(w),)) for w in shown)
        if len(all_warnings) > len(shown):
            blocks.append(_paragraph(f"And {len(all_warnings) - len(shown)} more."))

    blocks.append(_heading(CHECKLIST_HEADING))
    blocks.extend(_checklist(notes))

    blocks.append(_heading(FARM_HEADING))
    if not farm:
        blocks.append(_paragraph("Nothing you're short on is farmable today."))
    else:
        shown_farm = farm[:MAX_FARM_ITEMS]
        blocks.extend(_domain_banners(shown_farm))
        blocks.extend(farm_block(item, clock, now) for item in shown_farm)
    if len(farm) > MAX_FARM_ITEMS:
        blocks.append(_paragraph(f"And {len(farm) - MAX_FARM_ITEMS} more in Materials."))

    if clock.is_server_monday(now):
        blocks.extend(weekly_blocks(notes, materials))

    blocks.append(_heading(MAP_HEADING))
    blocks.append(map_block(map_block_id))

    page_icon, page_cover = _page_visuals(farm, characters)
    return DailyPage(
        server_day=day,
        title=day_title(day),
        has_notes=notes is not None,
        resin_at_sync=notes.current_resin if notes else None,
        resin_full_at=resin_full_at,
        commissions=f"{notes.completed_commissions}/{notes.max_commissions}" if notes else None,
        weekly_discounts_left=notes.weekly_discounts_left if notes else None,
        blocks=tuple(blocks),
        farm=farm,
        icon=page_icon,
        cover=page_cover,
        warnings=tuple(all_warnings),
    )
