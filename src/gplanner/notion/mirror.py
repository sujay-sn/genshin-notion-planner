"""Notion as a copy of the plan (DESIGN.md sections 6.2 and 8).

After ``run`` has planned the day and written ``snapshot.json``, this writes the
same plan into the five Notion databases: Characters (with Build Cards), Teams,
Materials, Needs and the day's Daily Log page. Notion is read only to find the
pages to update. Every property is written from the run, so an edit made in
Notion is overwritten next time; change things in the app instead. A second run
with nothing new makes no writes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

import httpx

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.meta.schema import MetaData
from gplanner.models import (
    AmbrData,
    AppSettings,
    BuildTarget,
    CharacterSnapshot,
    Material,
    MaterialCost,
    PageBlock,
    Segment,
    TalentTargets,
)
from gplanner.notion.build_card import CardPlan, apply_build_cards, plan_build_card
from gplanner.notion.client import NotionError, make_client
from gplanner.notion.daily import apply_daily, fetch_blocks, find_daily_pages, plan_daily
from gplanner.notion.needs import (
    NeedRow,
    apply_needs_plan,
    fetch_all,
    material_items,
    plan_materials,
    plan_needs,
)
from gplanner.notion.recommend import (
    TeamsPlan,
    apply_recommendations,
    fetch_teams,
    pages_by_hoyo_id,
    plan_characters,
    plan_teams,
)
from gplanner.notion.repo import apply_plan, fetch_pages, plan_roster
from gplanner.notion.schema import CHARACTERS, DAILY, MATERIALS, NEEDS, TEAMS, require_schema
from gplanner.planner import classify
from gplanner.planner.build_card import build_character_card
from gplanner.planner.daily import DailyPage
from gplanner.planner.recommend import RecommendationPlan, _resolve_meta_character

# The wait between Notion writes. Tests swap it for one that doesn't sleep.
pace_writes = asyncio.sleep

COPY_NOTE = (
    "Copy of the plan in the web app — make changes there; anything edited here "
    "is overwritten on the next run."
)
_REQUIRED = (CHARACTERS, MATERIALS, NEEDS, DAILY)


def configured(settings: Settings) -> tuple[bool, str | None]:
    """Whether to mirror, and why not when there's something to fix.

    Off without ``NOTION_TOKEN`` (nothing to say). With a token but missing
    database IDs, off with a note to run init-notion.
    """
    if not settings.notion_token:
        return False, None
    missing = [spec.env_key for spec in _REQUIRED if not getattr(settings, spec.settings_attr)]
    if missing:
        return False, f"Notion copy skipped: {', '.join(missing)} not set. Run init-notion."
    return True, None


@dataclass(frozen=True)
class MirrorInputs:
    roster: Sequence[CharacterSnapshot]
    plan: RecommendationPlan | None
    targets: Sequence[BuildTarget]
    app: AppSettings
    materials: Mapping[int, Material]
    # Character key (``char:<HoYo ID>``) -> that character's costs.
    costs: Mapping[str, Sequence[MaterialCost]]
    # Character keys whose calculator request failed; their Needs rows are kept.
    failed: Set[str]
    page: DailyPage
    # Tick keys done in the app today, or None when they couldn't be read.
    done_ticks: frozenset[str] | None
    meta: MetaData | None = None
    ambr_data: AmbrData | None = None
    artifact_domains: classify.ArtifactDomainMap | None = None


@dataclass
class MirrorResult:
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def character_values(inputs: MirrorInputs) -> dict[int, dict[str, Any]]:
    """Each character's plan properties: the recommendation, the build and your settings."""
    evaluations = {ev.hoyo_id: ev for ev in inputs.plan.characters} if inputs.plan else {}
    targets = {t.hoyo_id: t for t in inputs.targets}
    rows = {row.hoyo_id: row for row in inputs.app.characters}
    result: dict[int, dict[str, Any]] = {}
    for char in inputs.roster:
        ev = evaluations.get(char.hoyo_id)
        target = targets.get(char.hoyo_id)
        row = rows.get(char.hoyo_id)
        values: dict[str, Any] = {}
        if ev is not None:
            values.update(
                {
                    "Meta role": ev.meta_role,
                    "Meta tier": ev.meta_tier,
                    "Build status": ev.build_status,
                    "Build check": ev.build_check,
                    "Recommended set": ev.recommended_set,
                    "Weapon target": ev.weapon_target,
                }
            )
        if target is not None:
            level, talents = target.target_level, target.target_talents
        elif ev is not None:
            level, talents = ev.target_level, ev.target_talents
        else:
            level, talents = None, TalentTargets()
        values.update(
            {
                "Building": target is not None,
                "Priority": target.priority if target is not None else None,
                "Target level": level,
                "Target Normal": talents.normal,
                "Target Skill": talents.skill,
                "Target Burst": talents.burst,
                "Manual override": bool(row and row.manual_override),
                "Ascended at cap": bool(row and row.ascended_at_cap),
            }
        )
        result[char.hoyo_id] = values
    return result


def daily_ticks(page: DailyPage, done: frozenset[str] | None) -> dict[str, bool] | None:
    """To-do key -> ticked, for the to-dos the app also has."""
    if done is None:
        return None
    return {block_key: tick_key in done for block_key, tick_key in page.app_ticks}


def with_copy_note(page: DailyPage) -> DailyPage:
    note = PageBlock("callout", (Segment(COPY_NOTE),))
    return replace(page, blocks=(note, *page.blocks))


def _collected_by_item(app: AppSettings) -> dict[int, str]:
    result: dict[int, str] = {}
    for row in app.collections:
        prefix, _, rest = row.item_key.partition(":")
        if prefix == "item" and rest.isdigit():
            result[int(rest)] = row.collected_at
    return result


def _counts(label: str, created: int, updated: int, dry_run: bool, extra: str = "") -> str:
    made, changed = ("to create", "to update") if dry_run else ("created", "updated")
    return f"{label}: {created} {made}, {updated} {changed}{extra}."


async def _cards(
    notion: Any,
    inputs: MirrorInputs,
    pages: Mapping[int, Mapping[str, Any]],
) -> list[CardPlan]:
    evaluations = {ev.hoyo_id: ev for ev in inputs.plan.characters} if inputs.plan else {}
    roster = {c.hoyo_id: c for c in inputs.roster}
    plans: list[CardPlan] = []
    for target in inputs.targets:
        page = pages.get(target.hoyo_id)
        character = roster.get(target.hoyo_id)
        if page is None or character is None:
            continue
        ev = evaluations.get(target.hoyo_id)
        meta_char = (
            _resolve_meta_character(character, inputs.meta.characters)
            if inputs.meta is not None
            else None
        )
        desired = build_character_card(
            character,
            target_level=target.target_level,
            target_talents=target.target_talents,
            meta_char=meta_char,
            valid_weapons=ev.valid_weapons if ev is not None else (),
            build_check=ev.build_check if ev is not None else "",
            ambr_data=inputs.ambr_data,
            artifact_domains=inputs.artifact_domains,
        )
        existing = await fetch_blocks(notion, page["id"])
        plans.append(plan_build_card(character.name, page["id"], desired, existing))
    return plans


async def mirror(
    settings: Settings,
    inputs: MirrorInputs,
    *,
    clock: Clock,
    now: datetime,
    dry_run: bool,
) -> MirrorResult:
    """Write the plan into Notion. Raises NotionError (or NotionSchemaError) on failure."""
    result = MirrorResult()
    synced_at = clock.now_utc(now).isoformat(timespec="seconds")
    notion = make_client(settings)
    try:
        chars_ds = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        materials_ds = await require_schema(notion, MATERIALS, settings.notion_ds_materials)
        needs_ds = await require_schema(notion, NEEDS, settings.notion_ds_needs)
        daily_ds = await require_schema(notion, DAILY, settings.notion_ds_daily)
        teams_ds = (
            await require_schema(notion, TEAMS, settings.notion_ds_teams)
            if settings.notion_ds_teams
            else None
        )

        # Characters: the roster first, so new characters have pages for the rest.
        pages = await fetch_pages(notion, chars_ds)
        roster_plan = plan_roster(inputs.roster, pages, synced_at, ambr_data=inputs.ambr_data)
        result.warnings.extend(roster_plan.warnings)
        if not dry_run and roster_plan.writes:
            await apply_plan(notion, chars_ds, roster_plan, sleep=pace_writes)
            pages = await fetch_pages(notion, chars_ds)
        by_id, duplicates = pages_by_hoyo_id(pages)
        result.warnings.extend(duplicates)

        names = {c.hoyo_id: c.name for c in inputs.roster}
        char_plan = plan_characters(character_values(inputs), names, by_id, synced_at)
        result.lines.append(
            _counts(
                "Characters",
                len(roster_plan.creates),
                len({w.page_id for w in (*roster_plan.updates, *char_plan.updates)}),
                dry_run,
            )
        )

        if teams_ds is not None:
            team_pages = await fetch_teams(notion, teams_ds)
            pinned = {row.team_key for row in inputs.app.teams if row.manual_override}
            teams_plan = plan_teams(
                inputs.plan.teams if inputs.plan is not None else (),
                team_pages,
                by_id,
                pinned=pinned,
            )
            result.lines.append(
                _counts("Teams", len(teams_plan.creates), len(teams_plan.updates), dry_run)
            )
            result.warnings.extend(teams_plan.warnings)
        else:
            teams_plan = TeamsPlan()
            result.lines.append("Teams: skipped, NOTION_DS_TEAMS isn't set.")
        if not dry_run:
            await apply_recommendations(
                notion, teams_ds or "", char_plan, teams_plan, sleep=pace_writes
            )

        cards = await _cards(notion, inputs, by_id)
        changed_cards = sum(1 for c in cards if c.body.writes)
        verb = "to update" if dry_run else "updated"
        result.lines.append(f"Build cards: {changed_cards} {verb}.")
        result.warnings.extend(c.body.warning for c in cards if c.body.warning)
        if not dry_run and cards:
            await apply_build_cards(notion, cards, sleep=pace_writes)

        # Materials and Needs.
        material_pages = await fetch_all(notion, materials_ds, "Materials")
        needs_pages = await fetch_all(notion, needs_ds, "Needs")
        materials_plan = plan_materials(
            inputs.materials.values(),
            material_pages,
            collected=_collected_by_item(inputs.app),
            clock=clock,
        )
        desired_needs: dict[str, list[NeedRow]] = {}
        keep: set[str] = set()
        for target in inputs.targets:
            page = by_id.get(target.hoyo_id)
            if page is None:
                continue
            if target.page_id in inputs.failed:
                keep.add(page["id"])
                continue
            desired_needs[page["id"]] = [
                NeedRow(page["id"], target.name, cost.item_id, cost.name, cost.quantity)
                for cost in inputs.costs.get(target.page_id, ())
            ]
        needs_plan = plan_needs(desired_needs, keep, needs_pages, material_items(material_pages))
        result.lines.append(
            _counts("Materials", len(materials_plan.creates), len(materials_plan.updates), dry_run)
        )
        removed = "to remove" if dry_run else "removed"
        result.lines.append(
            _counts(
                "Needs",
                len(needs_plan.creates),
                len(needs_plan.updates),
                dry_run,
                f", {len(needs_plan.removals)} {removed}",
            )
        )
        result.warnings.extend([*materials_plan.warnings, *needs_plan.warnings])
        if not dry_run:
            await apply_needs_plan(
                notion, materials_ds, needs_ds, materials_plan, needs_plan, sleep=pace_writes
            )

        # The day's page.
        page = with_copy_note(inputs.page)
        daily_pages = await fetch_all(notion, daily_ds, "Daily Log")
        matches = find_daily_pages(daily_pages, page)
        blocks = await fetch_blocks(notion, matches[0]["id"]) if len(matches) == 1 else None
        daily_plan = plan_daily(
            page,
            daily_pages,
            blocks,
            clock=clock,
            synced_at=synced_at,
            map_block_id=settings.notion_map_block_id,
            ticks=daily_ticks(inputs.page, inputs.done_ticks),
        )
        result.warnings.extend(daily_plan.warnings)
        if daily_plan.skipped:
            state = "skipped"
        elif daily_plan.page_id is None:
            state = "to create" if dry_run else "created"
        elif not daily_plan.writes:
            state = "unchanged"
        else:
            state = "to update" if dry_run else "updated"
        result.lines.append(f"Daily page {page.title}: {state}.")
        if not dry_run:
            await apply_daily(notion, daily_ds, daily_plan, sleep=pace_writes)
        return result
    except httpx.HTTPError as exc:
        # notion-client maps timeouts and API answers; a dropped connection comes through raw.
        raise NotionError(f"Couldn't reach Notion: {exc}") from None
    finally:
        await notion.aclose()
