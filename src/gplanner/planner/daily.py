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
    AmbrData,
    ArtifactDomain,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
    PageBlock,
    Segment,
)
from gplanner.planner.classify import (
    LOCAL_SPECIALTY,
    TALENT_BOOK,
    WEAPON_MATERIAL,
    ArtifactDomainMap,
)
from gplanner.planner.resin import (
    CONDENSED_RESIN_COST,
    OverworldTask,
    ResinBudget,
    ResinPlan,
    ResinStep,
    plan_resin_budget,
)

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
MAX_DAILY_BLOCKS = 95
MAX_WARNINGS = 20

CHECKLIST_HEADING = "Checklist"
FARM_HEADING = "Farm list"
RESIN_PLAN_HEADING = "Today's Resin Plan"
OVERWORLD_HEADING = "0-Resin Overworld Tasks"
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
    resin_plan: ResinPlan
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


def farm_block(item: FarmItem | OverworldTask, clock: Clock, now: datetime) -> PageBlock:
    """A farm to-do, like "Glaze Lily: 18 short, for Zibai. Liyue. route"."""
    m = item.material
    short_text = f"{m.short_by:,} short" if m.short_by is not None else "0 short"
    text = f"{m.name}: {short_text}"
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


def _format_runs_summary(
    runs: int,
    total_resin: int,
    condensed_runs: int,
    single_runs: int,
    condensed_eligible: bool,
) -> str:
    runs_label = f"{runs} run" if runs == 1 else f"{runs} runs"
    if not condensed_eligible:
        return f"{runs_label} ({total_resin} resin)"
    parts: list[str] = []
    if condensed_runs > 0:
        parts.append(f"{condensed_runs} Condensed")
    if single_runs > 0:
        parts.append(f"{single_runs} regular")
    breakdown = f", {' + '.join(parts)}" if parts else ""
    return f"{runs_label} ({total_resin} resin{breakdown})"


def _budget_summary_block(budget: ResinBudget) -> PageBlock:
    avail_condensed = budget.total_available // CONDENSED_RESIN_COST
    avail_rem = budget.total_available % CONDENSED_RESIN_COST
    remainder_text = f" + {avail_rem} resin" if avail_rem else ""
    if not budget.is_estimated:
        text = (
            f"Budget: {budget.total_available} resin ({budget.current_resin} now + "
            f"{budget.regen_before_reset} regen before reset; "
            f"{avail_condensed} Condensed{remainder_text})."
        )
        if budget.capped_before_reset and budget.overflow_resin > 0:
            text += f" Caps before reset (~{budget.overflow_resin} overflow if unspent)."
    else:
        text = (
            f"Budget: ~{budget.total_available} resin estimated "
            f"(Real-Time Notes unavailable; {avail_condensed} Condensed{remainder_text})."
        )
    return _paragraph(text)


def _resin_domain_banners(steps: Sequence[ResinStep]) -> list[PageBlock]:
    """One callout banner per (source, region) with an icon URL, aggregated across steps."""
    grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
    for step in steps:
        key = (step.source, step.region)
        entry = grouped.get(key)
        if entry is None:
            entry = {
                "icon": step.icon,
                "materials": [],
                "runs": 0,
                "total_resin": 0,
                "condensed_runs": 0,
                "single_runs": 0,
                "condensed_eligible": step.condensed_eligible,
                "characters": [],
            }
            grouped[key] = entry
        elif entry["icon"] is None and step.icon is not None:
            entry["icon"] = step.icon
        for mat_name in step.materials:
            if mat_name not in entry["materials"]:
                entry["materials"].append(mat_name)
        entry["runs"] += step.runs
        entry["total_resin"] += step.total_resin
        entry["condensed_runs"] += step.condensed_runs
        entry["single_runs"] += step.single_runs
        entry["condensed_eligible"] = entry["condensed_eligible"] and step.condensed_eligible
        for char_name in step.characters:
            if char_name not in entry["characters"]:
                entry["characters"].append(char_name)

    banners: list[PageBlock] = []
    for (source, region), entry in grouped.items():
        if not entry["icon"]:
            continue
        where = f"{source} ({region})" if region else source
        summary = _format_runs_summary(
            entry["runs"],
            entry["total_resin"],
            entry["condensed_runs"],
            entry["single_runs"],
            entry["condensed_eligible"],
        )
        mats = ", ".join(entry["materials"])
        detail = f"{mats} · {summary}" if mats else summary
        text = f"{where} — {detail}"
        if entry["characters"]:
            text += f" · for {', '.join(entry['characters'])}"
        banners.append(PageBlock("callout", (Segment(text),), icon=entry["icon"]))
    return banners


def _resin_step_block(step: ResinStep) -> PageBlock:
    safe_key = step.key.replace(":", " -")
    summary = _format_runs_summary(
        step.runs,
        step.total_resin,
        step.condensed_runs,
        step.single_runs,
        step.condensed_eligible,
    )
    text = f"{safe_key}: {summary}"
    if step.materials:
        mats = ", ".join(step.materials)
        if step.short_by_total is not None:
            text += f" — {mats} ({step.short_by_total:,} short)"
        else:
            text += f" — {mats}"
    if step.characters:
        text += f", for {', '.join(step.characters)}"
    if step.notes:
        text += f" ({step.notes})"
    text += "."
    return PageBlock("to_do", (Segment(text),))


def _page_visuals(
    farm: Sequence[FarmItem],
    resin_plan: ResinPlan,
    characters: Sequence[FarmCharacter],
) -> tuple[str | None, str | None]:
    """Pick Daily Log icon and cover from the top-priority character being farmed."""
    ordered_chars = sorted(characters, key=_priority_key)
    char_by_name = {c.name: c for c in ordered_chars}
    step_chars = [
        char_by_name[name]
        for step in resin_plan.steps
        for name in step.characters
        if name in char_by_name
    ]
    candidates = [
        *(c for item in farm for c in item.characters),
        *(c for task in resin_plan.overworld_tasks for c in task.characters),
        *step_chars,
        *ordered_chars,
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
    teams: Sequence[FarmTeam] = (),
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None = None,
    ambr_data: AmbrData | None = None,
    warnings: Sequence[str] = (),
    map_block_id: str | None = None,
) -> DailyPage:
    """The whole page for the server day ``now`` falls in."""
    day = clock.server_day(now)
    farm = farm_list(clock, now, materials, characters, needs)
    resin_plan = plan_resin_budget(
        clock,
        now,
        notes=notes,
        materials=materials,
        characters=characters,
        needs=needs,
        teams=teams,
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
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

    blocks.append(_heading(RESIN_PLAN_HEADING))
    blocks.append(_budget_summary_block(resin_plan.budget))
    if not resin_plan.steps:
        blocks.append(_paragraph("Nothing you're short on needs resin today."))
    else:
        blocks.extend(_resin_domain_banners(resin_plan.steps))
        blocks.extend(_resin_step_block(step) for step in resin_plan.steps)
    if resin_plan.deferred_weekly_bosses:
        blocks.append(
            _paragraph(
                "Deferred weekly bosses (not scheduled in 30-resin discounts): "
                f"{', '.join(resin_plan.deferred_weekly_bosses)}."
            )
        )
    if resin_plan.unallocated_resin >= 20:
        blocks.append(
            _paragraph(
                f"Leftover: {resin_plan.unallocated_resin} resin "
                "(save or craft Condensed for tomorrow)."
            )
        )

    weekly_tail = weekly_blocks(notes, materials) if clock.is_server_monday(now) else []
    map_tail = [_heading(MAP_HEADING), map_block(map_block_id)]

    blocks.append(_heading(OVERWORLD_HEADING))
    if not resin_plan.overworld_tasks:
        blocks.append(_paragraph("No 0-resin overworld materials short today."))
    else:
        tail_len = len(weekly_tail) + len(map_tail)
        available_slots = MAX_DAILY_BLOCKS - len(blocks) - tail_len
        if len(resin_plan.overworld_tasks) <= available_slots:
            blocks.extend(farm_block(task, clock, now) for task in resin_plan.overworld_tasks)
        else:
            cap = max(MAX_DAILY_BLOCKS - len(blocks) - tail_len - 1, 0)
            shown_tasks = resin_plan.overworld_tasks[:cap]
            blocks.extend(farm_block(task, clock, now) for task in shown_tasks)
            hidden = len(resin_plan.overworld_tasks) - len(shown_tasks)
            blocks.append(_paragraph(f"And {hidden} more in Materials."))

    blocks.extend(weekly_tail)
    blocks.extend(map_tail)

    page_icon, page_cover = _page_visuals(farm, resin_plan, characters)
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
        resin_plan=resin_plan,
        icon=page_icon,
        cover=page_cover,
        warnings=tuple(all_warnings),
    )
