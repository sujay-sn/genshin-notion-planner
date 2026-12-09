"""Command line entry point: ``gplanner <command>``."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from gplanner.ambr import client as ambr_client
from gplanner.ambr.client import AmbrApi, AmbrError, AmbrResult, load_ambr
from gplanner.clock import Clock, day_title
from gplanner.config import ConfigError, Settings, project_root, save_env_values
from gplanner.hoyolab import cost_cache
from gplanner.hoyolab import map as hoyomap
from gplanner.hoyolab.client import HoyolabAuthError, HoyolabClient, HoyolabError
from gplanner.hoyolab.map import MapApi, MapError, MapResult, load_map
from gplanner.meta import client as meta_client
from gplanner.meta.client import MetaError, MetaResult, load_meta_from_settings
from gplanner.meta.schema import MetaData, validate_meta_semantics
from gplanner.models import (
    AmbrData,
    BatchCostResult,
    BatchMaterialSource,
    BuildTarget,
    CharacterSnapshot,
    FarmTeam,
    Material,
    MaterialCost,
    RosterResult,
    TalentTargets,
)
from gplanner.notion.build_card import CardPlan, apply_build_cards, plan_build_card
from gplanner.notion.client import NotionError, NotionSchemaError, make_client
from gplanner.notion.daily import (
    DailyPlan,
    apply_daily,
    fetch_blocks,
    find_daily_pages,
    plan_daily,
    read_farm,
    read_teams,
)
from gplanner.notion.needs import (
    MaterialsPlan,
    NeedRow,
    NeedsPlan,
    apply_needs_plan,
    fetch_all,
    material_items,
    plan_materials,
    plan_needs,
    read_build_targets,
)
from gplanner.notion.props import page_values
from gplanner.notion.recommend import (
    CharacterRecommendPlan,
    TeamsPlan,
    apply_recommendations,
    fetch_teams,
    plan_character_recommendations,
    plan_teams,
    read_character_overrides,
    read_team_overrides,
)
from gplanner.notion.repo import RosterPlan, apply_plan, fetch_pages, plan_roster
from gplanner.notion.schema import (
    CHARACTERS,
    DAILY,
    MATERIALS,
    NEEDS,
    TEAMS,
    check_workspace,
    init_workspace,
    require_schema,
)
from gplanner.planner import classify
from gplanner.planner.build_card import build_character_card
from gplanner.planner.daily import (
    CHECKLIST_HEADING,
    OVERWORLD_HEADING,
    RESIN_PLAN_HEADING,
    DailyPage,
    build_daily,
)
from gplanner.planner.needs import cost_request
from gplanner.planner.recommend import RecommendationPlan, _resolve_meta_character
from gplanner.planner.recommend import recommend as build_recommendations
from gplanner.planner.snapshot import build_snapshot
from gplanner.web import (
    WebIngestError,
    load_snapshot_file,
    push_snapshot,
    resolve_ingest_url,
)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

# The wait between Notion writes. Tests swap it for one that doesn't sleep.
pace_writes = asyncio.sleep

_COLUMNS = ("Name", "Element", "Weapon type", "Rarity", "Lv", "Asc", "C", "N/S/B", "Weapon")


def _row(c: CharacterSnapshot) -> tuple[str, ...]:
    talents = f"{c.talents.normal}/{c.talents.skill}/{c.talents.burst}" if c.talents else "-"
    return (
        c.name,
        c.element,
        c.weapon_type,
        str(c.rarity),
        str(c.level),
        f"{c.ascension}?" if c.ascension_ambiguous else str(c.ascension),
        str(c.constellation),
        talents,
        c.weapon.label,
    )


def format_roster(result: RosterResult) -> str:
    """The roster as a plain-text table, five-stars and high levels first."""
    ordered = sorted(result.characters, key=lambda c: (-c.rarity, -c.level, c.name))
    rows = [_COLUMNS, *(_row(c) for c in ordered)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(_COLUMNS))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]
    lines.insert(1, "  ".join("-" * width for width in widths))
    lines.append("")
    lines.append(f"{len(ordered)} characters.")
    if any(c.ascension_ambiguous for c in ordered):
        lines.append(
            "Asc with ?: HoYoLAB doesn't report ascension. At a level cap the character "
            "may already have ascended, so the lower value is shown."
        )
    return "\n".join(lines)


def _show(value: Any) -> str:
    return "blank" if value in (None, "") else str(value)


def format_plan(plan: RosterPlan, *, dry_run: bool) -> str:
    """Creates and updates, one line per page, with what changed."""
    lines = []
    for write in plan.creates:
        lines.append(f"+ {write.name}")
    for write in plan.updates:
        changed = ", ".join(
            f"{name} {_show(old)} -> {_show(new)}" for name, (old, new) in write.changes.items()
        )
        lines.append(f"~ {write.name}: {changed}")
    verb = "to create" if dry_run else "created"
    verb_update = "to update" if dry_run else "updated"
    lines.append(
        f"Characters: {len(plan.creates)} {verb}, {len(plan.updates)} {verb_update}, "
        f"{plan.unchanged} unchanged."
    )
    return "\n".join(lines)


def _report(problems: Sequence[str], label: str) -> None:
    for line in problems:
        print(f"{label}: {line}", file=sys.stderr)


@dataclass
class RosterRun:
    roster: RosterResult
    plan: RosterPlan
    cards: tuple[CardPlan, ...] = ()
    warnings: tuple[str, ...] = ()
    ambr_data: AmbrData | None = None
    ambr_warnings: tuple[str, ...] = ()


def _whole_int(value: Any) -> int | None:
    if isinstance(value, int | float) and float(value).is_integer():
        return int(value)
    return None


def format_cards_summary(cards: Sequence[CardPlan], *, dry_run: bool) -> str | None:
    if not cards:
        return None
    changed = sum(1 for c in cards if c.body.writes > 0)
    unchanged = sum(1 for c in cards if c.body.writes == 0 and not c.body.warning)
    verb = "to update" if dry_run else "updated"
    return f"Build cards: {changed} {verb}, {unchanged} unchanged."


def _load_artifact_domains_best_effort() -> classify.ArtifactDomainMap:
    path = classify.default_data_dir() / "artifact_domains.yaml"
    if path.is_file():
        return classify.load_artifact_domains(path)
    return classify.ArtifactDomainMap(())


async def _plan_build_cards(
    notion: Any,
    pages: Sequence[dict[str, Any]],
    roster_characters: Sequence[CharacterSnapshot],
    *,
    all_cards: bool = False,
    meta_data: MetaData | None = None,
    recommendation_plan: RecommendationPlan | None = None,
    ambr_data: AmbrData | None = None,
    artifact_domains: classify.ArtifactDomainMap | None = None,
) -> tuple[CardPlan, ...]:
    by_hoyo: dict[int, list[dict[str, Any]]] = {}
    for page in pages:
        hid = _whole_int(page_values(page, ["HoYo ID"]).get("HoYo ID"))
        if hid is not None:
            by_hoyo.setdefault(hid, []).append(page)

    eval_by_id = (
        {ev.hoyo_id: ev for ev in recommendation_plan.characters}
        if recommendation_plan is not None
        else {}
    )

    card_plans: list[CardPlan] = []
    for character in roster_characters:
        matches = by_hoyo.get(character.hoyo_id, [])
        if len(matches) != 1:
            continue
        page = matches[0]
        v = page_values(
            page,
            ["Building", "Target level", "Target Normal", "Target Skill", "Target Burst"],
        )
        if not (all_cards or v.get("Building")):
            continue
        ev = eval_by_id.get(character.hoyo_id)
        meta_char = (
            _resolve_meta_character(character, meta_data.characters)
            if meta_data is not None
            else None
        )
        desired_blocks = build_character_card(
            character,
            target_level=_whole_int(v.get("Target level")),
            target_talents=TalentTargets(
                normal=_whole_int(v.get("Target Normal")),
                skill=_whole_int(v.get("Target Skill")),
                burst=_whole_int(v.get("Target Burst")),
            ),
            meta_char=meta_char,
            valid_weapons=ev.valid_weapons if ev is not None else (),
            build_check=ev.build_check if ev is not None else "",
            ambr_data=ambr_data,
            artifact_domains=artifact_domains,
        )
        existing_blocks = await fetch_blocks(notion, page["id"])
        card_plans.append(
            plan_build_card(character.name, page["id"], desired_blocks, existing_blocks)
        )
    return tuple(card_plans)


async def _sync_build_cards(
    settings: Settings,
    *,
    dry_run: bool,
    roster_characters: Sequence[CharacterSnapshot],
    meta_data: MetaData | None = None,
    recommendation_plan: RecommendationPlan | None = None,
    ambr_data: AmbrData | None = None,
) -> tuple[tuple[CardPlan, ...], tuple[str, ...]]:
    artifact_domains = classify.load_artifact_domains(
        classify.default_data_dir() / "artifact_domains.yaml"
    )
    notion = make_client(settings)
    try:
        ds_id = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        pages = await fetch_pages(notion, ds_id)
        card_plans = await _plan_build_cards(
            notion,
            pages,
            roster_characters,
            all_cards=False,
            meta_data=meta_data,
            recommendation_plan=recommendation_plan,
            ambr_data=ambr_data,
            artifact_domains=artifact_domains,
        )
        if not dry_run and card_plans:
            await apply_build_cards(notion, card_plans, sleep=pace_writes)
        warnings = tuple(c.body.warning for c in card_plans if c.body.warning)
        return card_plans, warnings
    finally:
        await notion.aclose()


async def _sync_roster(
    settings: Settings,
    *,
    dry_run: bool,
    all_cards: bool = False,
    write_cards: bool = True,
) -> RosterRun:
    notion = make_client(settings)
    try:
        # Check Notion first: it's cheap, and a broken schema should stop the run
        # before any HoYoLAB requests.
        ds_id = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        roster = await HoyolabClient.from_settings(settings).fetch_roster()
        async with AmbrApi() as fetch:
            ambr_result = await load_ambr(fetch, ambr_client.default_cache_dir())
        pages = await fetch_pages(notion, ds_id)
        synced_at = Clock(settings).now_utc().isoformat(timespec="seconds")
        plan = plan_roster(roster.characters, pages, synced_at, ambr_data=ambr_result.data)

        card_plans: tuple[CardPlan, ...] = ()
        extra_warnings: list[str] = []
        if write_cards:
            by_hoyo: dict[int, list[dict[str, Any]]] = {}
            for page in pages:
                hid = _whole_int(page_values(page, ["HoYo ID"]).get("HoYo ID"))
                if hid is not None:
                    by_hoyo.setdefault(hid, []).append(page)
            has_card_targets = any(
                len(by_hoyo.get(c.hoyo_id, [])) == 1
                and (all_cards or page_values(by_hoyo[c.hoyo_id][0], ["Building"]).get("Building"))
                for c in roster.characters
            )
            meta_data: MetaData | None = None
            rec_plan: RecommendationPlan | None = None
            artifact_domains: classify.ArtifactDomainMap | None = None
            if has_card_targets:
                artifact_domains = _load_artifact_domains_best_effort()
                meta_result = await load_meta_from_settings(
                    settings, meta_client.default_cache_dir(), dry_run=dry_run
                )
                meta_data = meta_result.data
                if (
                    settings.meta_file is not None or settings.meta_url is not None
                ) and meta_result.warnings:
                    extra_warnings.extend(meta_result.warnings)
                if meta_data is not None:
                    rec_plan = build_recommendations(
                        roster.characters, meta_data, ambr_data=ambr_result.data
                    )
            card_plans = await _plan_build_cards(
                notion,
                pages,
                roster.characters,
                all_cards=all_cards,
                meta_data=meta_data,
                recommendation_plan=rec_plan,
                ambr_data=ambr_result.data,
                artifact_domains=artifact_domains,
            )

        if not dry_run:
            await apply_plan(notion, ds_id, plan, sleep=pace_writes)
            if card_plans:
                await apply_build_cards(notion, card_plans, sleep=pace_writes)

        warnings = (
            *ambr_result.warnings,
            *roster.warnings,
            *plan.warnings,
            *extra_warnings,
            *(c.body.warning for c in card_plans if c.body.warning),
        )
        return RosterRun(
            roster=roster,
            plan=plan,
            cards=card_plans,
            warnings=warnings,
            ambr_data=ambr_result.data,
            ambr_warnings=ambr_result.warnings,
        )
    finally:
        await notion.aclose()


def cmd_sync_roster(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        result = asyncio.run(_sync_roster(settings, dry_run=args.dry_run, all_cards=args.all_cards))
    except (ConfigError, HoyolabError, NotionError, classify.DataFileError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    print(format_plan(result.plan, dry_run=args.dry_run))
    if summary := format_cards_summary(result.cards, dry_run=args.dry_run):
        print(summary)
    if args.dry_run:
        print("Dry run: nothing was written.")
    for note in result.roster.notes:
        print(f"note: {note}")
    _report(result.warnings, "warning")
    return EXIT_OK


async def _init_notion(settings: Settings, *, check: bool, dry_run: bool) -> list[str]:
    notion = make_client(settings)
    try:
        if check:
            return await check_workspace(notion, settings)
        for line in await init_workspace(notion, settings, save_env_values, dry_run=dry_run):
            print(line)
        if dry_run:
            return []
        # Re-read .env for the IDs just written, then confirm the result.
        return await check_workspace(notion, Settings.load())
    finally:
        await notion.aclose()


def cmd_init_notion(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        problems = asyncio.run(_init_notion(settings, check=args.check, dry_run=args.dry_run))
    except (ConfigError, NotionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    if problems:
        _report(problems, "problem")
        print(
            "Fix each property in Notion (rename it back or recreate it with that type), "
            "or run init-notion to add anything missing from Materials.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    if args.dry_run:
        print("Dry run: nothing was written.")
    else:
        print("All five databases match the expected schema.")
    return EXIT_OK


# sync-needs


@dataclass
class NeedsRun:
    materials: MaterialsPlan = field(default_factory=MaterialsPlan)
    needs: NeedsPlan = field(default_factory=NeedsPlan)
    map_line: str = ""
    ambr_line: str = ""
    calculator_line: str = ""
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ambr_data: AmbrData | None = None
    ambr_warnings: list[str] = field(default_factory=list)


async def _costs(
    settings: Settings,
    targets: Sequence[BuildTarget],
    run: NeedsRun,
    *,
    hoyolab: Any = None,
) -> tuple[dict[str, tuple[MaterialCost, ...]], set[str]]:
    """Each character's materials, from the cache when their request hasn't changed.

    Returns costs by character page ID, and the page IDs whose request failed.
    The HoYoLAB client is only built if the calculator is actually needed.
    """
    cache = cost_cache.CostCache(cost_cache.default_cache_dir())
    costs: dict[str, tuple[MaterialCost, ...]] = {}
    failed: set[str] = set()
    asked = cached = at_target = 0
    for target in targets:
        plan = cost_request(target)
        run.warnings.extend(plan.warnings)
        run.notes.extend(plan.notes)
        request = plan.request
        if request.is_empty:
            at_target += 1
            costs[target.page_id] = ()
            run.notes.append(
                f"{target.name}: no target above the current levels, so nothing is needed. "
                "Set Target level or Target Normal/Skill/Burst in Characters."
            )
            continue
        hit = cache.get(request)
        if hit is not None:
            cached += 1
            costs[target.page_id] = hit
            continue
        if hoyolab is None:
            hoyolab = HoyolabClient.from_settings(settings)
        try:
            result = await hoyolab.fetch_cost(request)
        except HoyolabAuthError:
            raise
        except HoyolabError as exc:
            run.warnings.append(
                f"{target.name}: calculator failed ({exc}). Their Needs rows are left as they are."
            )
            failed.add(target.page_id)
            continue
        asked += 1
        cache.put(request, result)
        costs[target.page_id] = result
    run.calculator_line = (
        f"Calculator: {len(targets)} building, {asked} asked, {cached} unchanged since last "
        f"time, {at_target} at target, {len(failed)} failed."
    )
    return costs, failed


async def _resolve_costs(
    settings: Settings, targets: Sequence[BuildTarget], run: NeedsRun
) -> tuple[
    dict[str, tuple[MaterialCost, ...]],
    set[str],
    Mapping[int, BatchMaterialSource] | None,
    Mapping[int, int] | None,
]:
    """Use v3/batch_compute when available for live inventory, falling back to v2/compute."""
    active = []
    costs: dict[str, tuple[MaterialCost, ...]] = {}
    notes: list[str] = []
    warnings: list[str] = []
    at_target = 0
    for target in targets:
        plan = cost_request(target)
        warnings.extend(plan.warnings)
        notes.extend(plan.notes)
        if plan.request.is_empty:
            at_target += 1
            costs[target.page_id] = ()
            notes.append(
                f"{target.name}: no target above the current levels, so nothing is needed. "
                "Set Target level or Target Normal/Skill/Burst in Characters."
            )
        else:
            active.append((target, plan.request))

    if not active:
        run.warnings.extend(warnings)
        run.notes.extend(notes)
        run.calculator_line = (
            f"Calculator: {len(targets)} building, 0 asked, 0 unchanged since last time, "
            f"{at_target} at target, 0 failed."
        )
        return costs, set(), None, None

    hoyolab = HoyolabClient.from_settings(settings)
    fetch_batch = getattr(hoyolab, "fetch_batch_costs", None)
    if fetch_batch is not None:
        try:
            batch: BatchCostResult = await fetch_batch([req for _, req in active])
        except HoyolabAuthError:
            raise
        except HoyolabError as exc:
            run.warnings.append(
                f"Batch calculator failed ({exc}); falling back to per-character costs without "
                "live inventory."
            )
        else:
            run.warnings.extend(warnings)
            run.notes.extend(notes)
            for target, req in active:
                costs[target.page_id] = batch.per_character.get(req.hoyo_id, ())
            owned_by_item: dict[int, int] | None = None
            if batch.has_user_info:
                owned_by_item = {
                    c.item_id: max(c.quantity - c.lacking, 0)
                    for c in batch.overall
                    if c.lacking is not None
                }
            inv_note = "live inventory synced" if batch.has_user_info else "no live inventory"
            run.calculator_line = (
                f"Calculator: {len(targets)} building, {len(active)} in batch ({inv_note}), "
                f"{at_target} at target."
            )
            return costs, set(), batch.sources, owned_by_item

    fallback_costs, failed = await _costs(settings, targets, run, hoyolab=hoyolab)
    return fallback_costs, failed, None, None


def _map_line(result: MapResult) -> str:
    if result.data is None:
        return "Map: no data."
    return f"Map: version {result.data.version} ({result.source})."


def _ambr_line(result: AmbrResult) -> str:
    if result.data is None:
        return "Ambr: no data."
    return f"Ambr: version {result.data.version} ({result.source})."


def _unclassified_warnings(
    materials: Mapping[int, Material],
    targets: Sequence[BuildTarget],
    costs: Mapping[str, tuple[MaterialCost, ...]],
    map_result: MapResult,
) -> list[str]:
    warnings = []
    for material in materials.values():
        if material.classified:
            continue
        users = [
            t
            for t in targets
            if any(cost.item_id == material.item_id for cost in costs.get(t.page_id, ()))
        ]
        names = ", ".join(t.name for t in users)
        line = (
            f"Unclassified: {material.name} (item {material.item_id}), needed by {names}. "
            "Add it to data/material_overrides.yaml."
        )
        hint = classify.map_hint(map_result.data, [t.hoyo_id for t in users])
        if hint:
            line += f" The map links {names} to: {hint}."
        warnings.append(line)
    return warnings


async def _sync_needs(
    settings: Settings,
    *,
    dry_run: bool,
    ambr_data: AmbrData | None = None,
    roster_characters: Sequence[CharacterSnapshot] = (),
) -> NeedsRun:
    run = NeedsRun()
    # Bad data files stop the run before any request.
    data_dir = classify.default_data_dir()
    schedule = classify.load_domain_schedule(data_dir / "domain_schedule.yaml")
    overrides = classify.load_overrides(data_dir / "material_overrides.yaml")
    notion = make_client(settings)
    try:
        characters_ds = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        materials_ds = await require_schema(notion, MATERIALS, settings.notion_ds_materials)
        needs_ds = await require_schema(notion, NEEDS, settings.notion_ds_needs)

        if ambr_data is None:
            async with AmbrApi() as fetch:
                ambr_result = await load_ambr(fetch, ambr_client.default_cache_dir())
            run.ambr_line = _ambr_line(ambr_result)
            run.warnings.extend(ambr_result.warnings)
            run.ambr_warnings.extend(ambr_result.warnings)
            ambr_data = ambr_result.data
        else:
            run.ambr_line = f"Ambr: version {ambr_data.version} (cached)."
        run.ambr_data = ambr_data

        pages = await fetch_all(notion, characters_ds, "Characters")
        targets, warnings = read_build_targets(pages, ambr_data=ambr_data, roster=roster_characters)
        run.warnings.extend(warnings)
        costs, failed, batch_sources, owned_by_item = await _resolve_costs(settings, targets, run)

        async with MapApi() as fetch:
            map_result = await load_map(fetch, hoyomap.default_cache_dir())
        run.map_line = _map_line(map_result)
        run.warnings.extend(map_result.warnings)

        all_costs = [cost for page_costs in costs.values() for cost in page_costs]
        materials = classify.classify_all(
            all_costs,
            schedule,
            map_result.data,
            overrides,
            batch_sources=batch_sources,
            ambr_data=ambr_data,
            owned_by_item=owned_by_item,
        )
        run.warnings.extend(_unclassified_warnings(materials, targets, costs, map_result))

        material_pages = await fetch_all(notion, materials_ds, "Materials")
        needs_pages = await fetch_all(notion, needs_ds, "Needs")
        run.materials = plan_materials(materials.values(), material_pages)
        desired = {
            target.page_id: [
                NeedRow(target.page_id, target.name, cost.item_id, cost.name, cost.quantity)
                for cost in costs[target.page_id]
            ]
            for target in targets
            if target.page_id in costs
        }
        run.needs = plan_needs(desired, failed, needs_pages, material_items(material_pages))
        run.warnings.extend(run.materials.warnings)
        run.warnings.extend(run.needs.warnings)
        if not dry_run:
            await apply_needs_plan(
                notion, materials_ds, needs_ds, run.materials, run.needs, sleep=pace_writes
            )
        return run
    finally:
        await notion.aclose()


def _changes(changes: Mapping[str, tuple[Any, Any]]) -> str:
    return ", ".join(f"{name} {_show(old)} -> {_show(new)}" for name, (old, new) in changes.items())


def format_needs_run(run: NeedsRun, *, dry_run: bool) -> str:
    lines = [run.calculator_line, run.map_line, run.ambr_line]
    for write in run.materials.creates:
        lines.append(f"+ material {write.name} ({write.changes['Type'][1]})")
    for write in run.materials.updates:
        lines.append(f"~ material {write.name}: {_changes(write.changes)}")
    for need in run.needs.creates:
        lines.append(f"+ need {need.key} x{need.changes['Quantity'][1]}")
    for need in run.needs.updates:
        lines.append(f"~ need {need.key}: {_changes(need.changes)}")
    for removal in run.needs.removals:
        lines.append(f"- need {removal.key} ({removal.reason})")
    if dry_run:
        create, update, remove = "to create", "to update", "to remove"
    else:
        create, update, remove = "created", "updated", "removed"
    m, n = run.materials, run.needs
    lines.append(
        f"Materials: {len(m.creates)} {create}, {len(m.updates)} {update}, {m.unchanged} unchanged."
    )
    lines.append(
        f"Needs: {len(n.creates)} {create}, {len(n.updates)} {update}, "
        f"{len(n.removals)} {remove}, {n.unchanged} unchanged."
    )
    return "\n".join(line for line in lines if line)


def cmd_sync_needs(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        run = asyncio.run(_sync_needs(settings, dry_run=args.dry_run))
    except (ConfigError, HoyolabError, NotionError, classify.DataFileError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    print(format_needs_run(run, dry_run=args.dry_run))
    if args.dry_run:
        print("Dry run: nothing was written to Notion.")
    for note in run.notes:
        print(f"note: {note}")
    _report(run.warnings, "warning")
    return EXIT_OK


# daily


def default_snapshot_file() -> Path:
    return project_root() / "out" / "snapshot.json"


def _resolve_snapshot_path(
    settings: Settings, *, snapshot_file: Path | None, no_snapshot: bool
) -> Path | None:
    if no_snapshot:
        return None
    if snapshot_file is not None:
        return snapshot_file.expanduser().resolve()
    if settings.snapshot_file is not None:
        raw = Path(settings.snapshot_file).expanduser()
        return raw if raw.is_absolute() else project_root() / raw
    return default_snapshot_file()


def _write_snapshot(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".snapshot-", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


@dataclass
class DailyRun:
    page: DailyPage
    plan: DailyPlan
    map_line: str
    warnings: list[str]
    cookies_expired: bool
    snapshot_path: Path | None = None
    snapshot_written: bool = False
    ingest_status: str | None = None
    ingest_snapshot_id: str | None = None


async def _daily(
    settings: Settings,
    *,
    dry_run: bool,
    run_warnings: Sequence[str] = (),
    cookies_expired: bool = False,
    snapshot_path: Path | None = None,
    no_ingest: bool = False,
    roster_characters: Sequence[CharacterSnapshot] = (),
    recommendation_plan: RecommendationPlan | None = None,
    meta_data: MetaData | None = None,
    ambr_data: AmbrData | None = None,
) -> DailyRun:
    """Build and write the day's page.

    ``run_warnings`` are problems from earlier steps of ``run``, shown on the
    page. With ``cookies_expired`` already known, Real-Time Notes aren't asked
    for again.
    """
    # Bad data files stop the run before any request.
    artifact_domains = classify.load_artifact_domains(
        classify.default_data_dir() / "artifact_domains.yaml"
    )
    clock = Clock(settings)
    now = clock.now_utc()
    notion = make_client(settings)
    try:
        characters_ds = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        materials_ds = await require_schema(notion, MATERIALS, settings.notion_ds_materials)
        needs_ds = await require_schema(notion, NEEDS, settings.notion_ds_needs)
        daily_ds = await require_schema(notion, DAILY, settings.notion_ds_daily)
        teams_ds = (
            await require_schema(notion, TEAMS, settings.notion_ds_teams)
            if settings.notion_ds_teams
            else None
        )

        # The page gets written even when HoYoLAB or the map fail (DESIGN.md section 11).
        page_warnings: list[str] = list(run_warnings)
        notes = None
        if not cookies_expired:
            hoyolab = HoyolabClient.from_settings(settings)
            try:
                notes = await hoyolab.fetch_notes()
            except HoyolabAuthError as exc:
                cookies_expired = True
                page_warnings.append(str(exc))
            except HoyolabError as exc:
                page_warnings.append(str(exc))

        async with MapApi() as fetch:
            map_result = await load_map(fetch, hoyomap.default_cache_dir())
        if map_result.source not in ("fetched", "cached"):
            page_warnings.extend(map_result.warnings)

        if ambr_data is None:
            try:
                async with AmbrApi() as fetch:
                    ambr_result = await load_ambr(fetch, ambr_client.default_cache_dir())
                ambr_data = ambr_result.data
                if ambr_result.source not in ("fetched", "cached"):
                    for warning in ambr_result.warnings:
                        if warning not in page_warnings:
                            page_warnings.append(warning)
            except AmbrError as exc:
                msg = f"Ambr: {exc}"
                if msg not in page_warnings:
                    page_warnings.append(msg)

        characters, materials, needs = read_farm(
            await fetch_all(notion, characters_ds, "Characters"),
            await fetch_all(notion, materials_ds, "Materials"),
            await fetch_all(notion, needs_ds, "Needs"),
        )
        teams: list[FarmTeam] = (
            read_teams(await fetch_all(notion, teams_ds, "Teams")) if teams_ds is not None else []
        )
        page = build_daily(
            clock,
            now,
            notes=notes,
            materials=materials,
            characters=characters,
            needs=needs,
            teams=teams,
            artifact_domains=artifact_domains,
            ambr_data=ambr_data,
            warnings=page_warnings,
            map_block_id=settings.notion_map_block_id,
        )
        pages = await fetch_all(notion, daily_ds, "Daily Log")
        matches = find_daily_pages(pages, page)
        blocks = await fetch_blocks(notion, matches[0]["id"]) if len(matches) == 1 else None
        plan = plan_daily(
            page,
            pages,
            blocks,
            clock=clock,
            synced_at=now.isoformat(timespec="seconds"),
            map_block_id=settings.notion_map_block_id,
        )
        if not dry_run:
            await apply_daily(notion, daily_ds, plan, sleep=pace_writes)

        warnings = [*page.warnings, *plan.warnings]
        snapshot_written = False
        ingest_status: str | None = None
        ingest_snapshot_id: str | None = None
        if snapshot_path is not None:
            snapshot_payload = build_snapshot(
                clock,
                now,
                local_tz=settings.local_tz,
                notes=notes,
                page=page,
                resin_plan=page.resin_plan,
                characters=characters,
                materials=materials,
                teams=teams,
                roster=roster_characters,
                recommendations=recommendation_plan,
                meta=meta_data,
                warnings=warnings,
                needs=needs,
                respawn_hours=settings.specialty_respawn_hours,
            )
            if dry_run:
                if settings.web_ingest_url is not None and not no_ingest:
                    ingest_status = "dry_run"
            else:
                _write_snapshot(snapshot_path, snapshot_payload)
                snapshot_written = True
                if settings.web_ingest_url is not None:
                    if no_ingest:
                        ingest_status = "skipped"
                    elif not settings.web_ingest_token or not settings.web_ingest_token.strip():
                        warnings.append("Web ingest skipped: WEB_INGEST_TOKEN is not set.")
                        ingest_status = "failed"
                    else:
                        try:
                            ingest_result = await push_snapshot(settings, snapshot_payload)
                        except WebIngestError as exc:
                            warnings.append(f"Web ingest failed: {exc}")
                            ingest_status = "failed"
                        else:
                            ingest_status = "pushed"
                            ingest_snapshot_id = ingest_result.snapshot_id
                            warnings.extend(
                                f"Web ingest: {item}" for item in ingest_result.warnings
                            )

        return DailyRun(
            page=page,
            plan=plan,
            map_line=_map_line(map_result),
            warnings=warnings,
            cookies_expired=cookies_expired,
            snapshot_path=snapshot_path,
            snapshot_written=snapshot_written,
            ingest_status=ingest_status,
            ingest_snapshot_id=ingest_snapshot_id,
        )
    finally:
        await notion.aclose()


def format_daily_run(run: DailyRun, *, dry_run: bool) -> str:
    page, plan = run.page, run.plan
    lines = [f"Server day: {page.title}.", run.map_line]
    heading = ""
    for block in page.blocks:
        if block.kind == "heading_2":
            heading = block.text
            if heading == CHECKLIST_HEADING:
                lines.append(f"{CHECKLIST_HEADING}:")
            elif heading == RESIN_PLAN_HEADING:
                steps_count = len(page.resin_plan.steps)
                step_word = "step" if steps_count == 1 else "steps"
                lines.append(
                    f"{RESIN_PLAN_HEADING}: {steps_count} {step_word} "
                    f"({page.resin_plan.allocated_resin}/"
                    f"{page.resin_plan.budget.total_available} resin)."
                )
            elif heading == OVERWORLD_HEADING:
                tasks_count = len(page.resin_plan.overworld_tasks)
                task_word = "task" if tasks_count == 1 else "tasks"
                lines.append(f"{OVERWORLD_HEADING}: {tasks_count} {task_word}.")
        elif block.kind == "to_do" and heading in (
            CHECKLIST_HEADING,
            RESIN_PLAN_HEADING,
            OVERWORLD_HEADING,
        ):
            lines.append(f"  {block.text}")
    if plan.skipped:
        lines.append(f"Daily page {page.title}: skipped.")
    elif plan.page_id is None:
        lines.append(f"Daily page {page.title}: {'to create' if dry_run else 'created'}.")
    elif not plan.writes:
        lines.append(f"Daily page {page.title}: unchanged.")
    else:
        parts = []
        if plan.changes:
            parts.append(_changes(plan.changes))
        body = plan.body
        if body.updates:
            parts.append(f"{len(body.updates)} blocks edited")
        if body.insert:
            parts.append(f"body rewritten ({len(body.insert)} blocks, {len(body.trash)} trashed)")
        verb = "to update" if dry_run else "updated"
        lines.append(f"Daily page {page.title} {verb}: {'; '.join(parts)}.")
    if run.snapshot_path is not None:
        if dry_run:
            lines.append(f"Snapshot: {run.snapshot_path} (dry run, not written).")
        else:
            lines.append(f"Snapshot: {run.snapshot_path}.")
    if run.ingest_status == "dry_run":
        lines.append("Web ingest: dry run, not pushed.")
    elif run.ingest_status == "pushed":
        if run.ingest_snapshot_id:
            lines.append(f"Web ingest: pushed (snapshot {run.ingest_snapshot_id}).")
        else:
            lines.append("Web ingest: pushed.")
    return "\n".join(line for line in lines if line)


def cmd_daily(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        snapshot_path = _resolve_snapshot_path(
            settings, snapshot_file=args.snapshot_file, no_snapshot=args.no_snapshot
        )
        run = asyncio.run(
            _daily(
                settings,
                dry_run=args.dry_run,
                snapshot_path=snapshot_path,
                no_ingest=args.no_ingest,
            )
        )
    except (ConfigError, NotionError, classify.DataFileError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    print(format_daily_run(run, dry_run=args.dry_run))
    if args.dry_run:
        print("Dry run: nothing was written to Notion.")
    _report(run.warnings, "warning")
    return EXIT_FAILED if run.cookies_expired else EXIT_OK


# push-web


async def _push_web(
    settings: Settings,
    *,
    snapshot_path: Path,
    dry_run: bool,
) -> tuple[str, tuple[str, ...]]:
    if settings.web_ingest_url is None:
        raise WebIngestError("WEB_INGEST_URL is not set.")
    resolved_url = resolve_ingest_url(settings.web_ingest_url)
    if not settings.web_ingest_token or not settings.web_ingest_token.strip():
        raise WebIngestError("WEB_INGEST_TOKEN is not set.")
    payload = load_snapshot_file(snapshot_path)
    if dry_run:
        return (
            f"Web ingest: {snapshot_path} -> {resolved_url} "
            f"(server day {payload['server_day']}, dry run, not pushed).",
            (),
        )
    result = await push_snapshot(settings, payload)
    if result.snapshot_id:
        summary = (
            f"Web ingest: pushed {snapshot_path} -> {resolved_url} "
            f"(snapshot {result.snapshot_id}, {result.server_day})."
        )
    else:
        summary = f"Web ingest: pushed {snapshot_path} -> {resolved_url} ({result.server_day})."
    return summary, result.warnings


def cmd_push_web(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        snapshot_path = _resolve_snapshot_path(settings, snapshot_file=args.file, no_snapshot=False)
        assert snapshot_path is not None
        line, warnings = asyncio.run(
            _push_web(settings, snapshot_path=snapshot_path, dry_run=args.dry_run)
        )
    except (ConfigError, WebIngestError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print(line)
    if args.dry_run:
        print("Dry run: nothing was pushed.")
    _report(warnings, "warning")
    return EXIT_OK


# refresh-map


async def _refresh_map(*, dry_run: bool) -> tuple[list[str], list[str]]:
    cache_dir = hoyomap.default_cache_dir()
    async with MapApi() as fetch:
        if dry_run:
            version = await hoyomap.current_version(fetch)
            state = "already cached" if (cache_dir / version).is_dir() else "would be fetched"
            return [f"Map: version {version}, {state}."], []
        result = await load_map(fetch, cache_dir)
    lines = [_map_line(result)]
    if result.data is not None:
        lines.append(f"{len(result.data.labels)} map categories.")
    return lines, list(result.warnings)


def cmd_refresh_map(args: argparse.Namespace) -> int:
    try:
        lines, warnings = asyncio.run(_refresh_map(dry_run=args.dry_run))
    except MapError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print("\n".join(lines))
    if args.dry_run:
        print("Dry run: nothing was fetched or cached beyond the version check.")
    _report(warnings, "warning")
    return EXIT_OK


# refresh-ambr


async def _refresh_ambr(*, dry_run: bool) -> tuple[list[str], list[str]]:
    cache_dir = ambr_client.default_cache_dir()
    async with AmbrApi() as fetch:
        if dry_run:
            version = await ambr_client.current_version(fetch)
            state = "already cached" if (cache_dir / version).is_dir() else "would be fetched"
            return [f"Ambr: version {version}, {state}."], []
        result = await load_ambr(fetch, cache_dir)
    lines = [_ambr_line(result)]
    if result.data is not None:
        lines.append(
            f"{len(result.data.avatars)} characters, {len(result.data.weapons)} weapons, "
            f"{len(result.data.domains_by_item)} domain items."
        )
    return lines, list(result.warnings)


def cmd_refresh_ambr(args: argparse.Namespace) -> int:
    try:
        lines, warnings = asyncio.run(_refresh_ambr(dry_run=args.dry_run))
    except AmbrError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print("\n".join(lines))
    if args.dry_run:
        print("Dry run: nothing was fetched or cached beyond the version check.")
    _report(warnings, "warning")
    return EXIT_OK


# sync-meta


def _meta_line(result: MetaResult) -> str:
    if result.data is None:
        return "Meta: no data."
    return (
        f"Meta: version {result.data.version} (game {result.data.game_version}, {result.source})."
    )


async def _load_ambr_for_strict(*, dry_run: bool) -> tuple[AmbrData | None, list[str]]:
    cache_dir = ambr_client.default_cache_dir()
    for folder in ambr_client.cached_versions(cache_dir):
        try:
            return ambr_client._read_cached(folder), []
        except AmbrError:
            continue
    if dry_run:
        return None, [
            "Ambr: no cached Project Amber data available for --dry-run --strict; "
            "skipping AmbrData cross-checks."
        ]
    async with AmbrApi() as fetch:
        ambr_result = await load_ambr(fetch, cache_dir)
    return ambr_result.data, list(ambr_result.warnings)


async def _sync_meta(
    settings: Settings,
    *,
    dry_run: bool,
    file_override: Path | None = None,
    strict: bool = False,
) -> tuple[list[str], list[str], bool]:
    cache_dir = meta_client.default_cache_dir()
    result = await load_meta_from_settings(
        settings, cache_dir, file_override=file_override, dry_run=dry_run
    )
    lines = [_meta_line(result)]
    warnings = list(result.warnings)
    ok = result.data is not None
    if result.data is not None:
        lines.append(
            f"{len(result.data.characters)} characters, {len(result.data.teams)} teams, "
            f"{len(result.data.sources)} sources."
        )
        if dry_run and result.source in ("file", "fetched", "cached"):
            state = (
                "already cached"
                if (cache_dir / result.data.version / "meta.json").is_file()
                else "would be cached"
            )
            lines.append(f"Meta cache: {state}.")
        if strict:
            ambr_data, ambr_warnings = await _load_ambr_for_strict(dry_run=dry_run)
            warnings.extend(ambr_warnings)
            issues = validate_meta_semantics(result.data, ambr_data)
            if issues:
                warnings.extend(issues)
                ok = False
    return lines, warnings, ok


def cmd_sync_meta(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        lines, warnings, ok = asyncio.run(
            _sync_meta(
                settings,
                dry_run=args.dry_run,
                file_override=args.file,
                strict=args.strict,
            )
        )
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print("\n".join(lines))
    if args.dry_run:
        print("Dry run: nothing was cached.")
    _report(warnings, "warning")
    return EXIT_OK if ok else EXIT_FAILED


# recommend


@dataclass
class RecommendRun:
    meta: MetaResult
    plan: RecommendationPlan | None = None
    characters: CharacterRecommendPlan = field(default_factory=CharacterRecommendPlan)
    teams: TeamsPlan = field(default_factory=TeamsPlan)
    warnings: list[str] = field(default_factory=list)
    ambr_data: AmbrData | None = None
    ambr_warnings: tuple[str, ...] = ()


async def _recommend(
    settings: Settings,
    *,
    dry_run: bool,
    file_override: Path | None = None,
    roster_characters: Sequence[CharacterSnapshot] | None = None,
    ambr_data: AmbrData | None = None,
) -> RecommendRun:
    notion = make_client(settings)
    try:
        characters_ds = await require_schema(notion, CHARACTERS, settings.notion_ds_characters)
        teams_ds = await require_schema(notion, TEAMS, settings.notion_ds_teams)

        meta_result = await load_meta_from_settings(
            settings, meta_client.default_cache_dir(), file_override=file_override, dry_run=dry_run
        )
        if meta_result.data is None:
            return RecommendRun(
                meta=meta_result, warnings=list(meta_result.warnings), ambr_data=ambr_data
            )

        roster_warnings: tuple[str, ...] = ()
        if roster_characters is None:
            roster = await HoyolabClient.from_settings(settings).fetch_roster()
            roster_characters = roster.characters
            roster_warnings = roster.warnings

        ambr_warnings: tuple[str, ...] = ()
        if ambr_data is None:
            async with AmbrApi() as fetch:
                ambr_result = await load_ambr(fetch, ambr_client.default_cache_dir())
            ambr_data = ambr_result.data
            ambr_warnings = ambr_result.warnings

        character_pages = await fetch_pages(notion, characters_ds)
        team_pages = await fetch_teams(notion, teams_ds)
        char_pages_by_id, manual_overrides, char_override_warnings = read_character_overrides(
            character_pages
        )
        _, forced_active, forced_inactive, team_override_warnings = read_team_overrides(team_pages)

        rec_plan = build_recommendations(
            roster_characters,
            meta_result.data,
            ambr_data=ambr_data,
            manual_overrides=manual_overrides,
            forced_active_team_keys=forced_active,
            forced_inactive_team_keys=forced_inactive,
        )

        synced_at = Clock(settings).now_utc().isoformat(timespec="seconds")
        char_plan = plan_character_recommendations(rec_plan.characters, character_pages, synced_at)
        teams_plan = plan_teams(rec_plan.teams, team_pages, char_pages_by_id)

        if not dry_run:
            await apply_recommendations(notion, teams_ds, char_plan, teams_plan, sleep=pace_writes)

        warnings = [
            *meta_result.warnings,
            *ambr_warnings,
            *roster_warnings,
            *char_override_warnings,
            *team_override_warnings,
            *rec_plan.warnings,
            *char_plan.warnings,
            *teams_plan.warnings,
        ]
        return RecommendRun(
            meta=meta_result,
            plan=rec_plan,
            characters=char_plan,
            teams=teams_plan,
            warnings=warnings,
            ambr_data=ambr_data,
            ambr_warnings=ambr_warnings,
        )
    finally:
        await notion.aclose()


def format_recommend_run(run: RecommendRun, *, dry_run: bool) -> str:
    lines = [_meta_line(run.meta)]
    if run.plan is None:
        return lines[0]

    create_verb = "to create" if dry_run else "created"
    update_verb = "to update" if dry_run else "updated"

    for write in run.teams.creates:
        lines.append(f"+ team {write.name}")
    for write in run.teams.updates:
        lines.append(f"~ team {write.name}: {_changes(write.changes)}")
    t = run.teams
    lines.append(
        f"Teams: {len(t.creates)} {create_verb}, {len(t.updates)} {update_verb}, "
        f"{t.unchanged} unchanged."
    )

    active_names = [team.name for team in run.plan.teams if team.active]
    active_text = ", ".join(active_names) if active_names else "none"
    if run.plan.expanded_to_three:
        active_text += " (expanded to 3)"
    lines.append(f"Active teams: {active_text}.")

    c = run.characters
    lines.append(
        f"Characters (auto-pilot): {len(c.updates)} {update_verb}, {c.unchanged} unchanged."
    )
    return "\n".join(lines)


def cmd_recommend(args: argparse.Namespace) -> int:
    try:
        settings = Settings.load()
        run = asyncio.run(_recommend(settings, dry_run=args.dry_run, file_override=args.file))
    except (ConfigError, HoyolabError, NotionError, MetaError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILED

    print(format_recommend_run(run, dry_run=args.dry_run))
    if args.dry_run:
        print("Dry run: nothing was written to Notion.")
    if run.plan is not None:
        for note in run.plan.notes:
            print(f"note: {note}")
    _report(run.warnings, "warning")
    return EXIT_OK if run.meta.data is not None else EXIT_FAILED


# run


def default_log_file() -> Path:
    return project_root() / "logs" / "run.log"


class _Tee(io.TextIOBase):
    """Writes to every stream given. A missing console (pythonw) is skipped."""

    def __init__(self, *streams: TextIO | None) -> None:
        self._streams = [s for s in streams if s is not None]

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        for stream in self._streams:
            stream.write(text)
        return len(text)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()


@contextlib.contextmanager
def _logging_to(path: Path | None) -> Iterator[None]:
    """Copy stdout and stderr into ``path``, appending. None logs nothing."""
    if path is None:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with (
        path.open("a", encoding="utf-8", errors="replace") as log,
        contextlib.redirect_stdout(_Tee(sys.stdout, log)),
        contextlib.redirect_stderr(_Tee(sys.stderr, log)),
    ):
        yield


@dataclass
class RunResult:
    # Steps that failed or were skipped, worded for the daily page's warnings.
    failures: list[str] = field(default_factory=list)
    cookies_expired: bool = False
    daily: DailyRun | None = None


def _section(name: str) -> None:
    print(f"-- {name}")


async def _run(
    settings: Settings,
    *,
    dry_run: bool,
    snapshot_path: Path | None = None,
    no_ingest: bool = False,
) -> RunResult:
    """refresh-map, sync-roster, recommend, sync-needs, then daily (DESIGN.md sections 8 and 11).

    A failed step is reported and the run goes on, so the daily page still
    gets written with a warning saying what's missing. Expired cookies skip
    roster, recommend, and needs. A broken Notion schema stops everything.
    """
    result = RunResult()
    roster_run: RosterRun | None = None
    rec_run: RecommendRun | None = None
    ambr_data: AmbrData | None = None
    ambr_warnings: list[str] = []
    meta_warnings: list[str] = []

    def _collect_ambr_warnings(items: Sequence[str]) -> None:
        for item in items:
            if item not in ambr_warnings:
                ambr_warnings.append(item)

    _section("refresh-map")
    try:
        lines, warnings = await _refresh_map(dry_run=dry_run)
    except MapError as exc:
        lines, warnings = [], [f"Map: {exc}"]
    if lines:
        print("\n".join(lines))
    _report(warnings, "warning")

    _section("sync-roster")
    try:
        roster_run = await _sync_roster(settings, dry_run=dry_run, write_cards=False)
    except NotionSchemaError:
        raise
    except HoyolabAuthError as exc:
        result.cookies_expired = True
        result.failures.append(f"Roster and needs not synced: {exc}")
        print(f"Skipped: {exc}")
    except (ConfigError, HoyolabError, NotionError) as exc:
        result.failures.append(f"Roster not synced: {exc}")
        print(f"Failed: {exc}")
    else:
        ambr_data = roster_run.ambr_data
        _collect_ambr_warnings(roster_run.ambr_warnings)
        print(format_plan(roster_run.plan, dry_run=dry_run))
        if summary := format_cards_summary(roster_run.cards, dry_run=dry_run):
            print(summary)
        for note in roster_run.roster.notes:
            print(f"note: {note}")
        _report(roster_run.warnings, "warning")

    _section("recommend")
    if result.cookies_expired:
        print("Skipped: the cookies were rejected.")
    elif roster_run is None:
        print("Skipped: roster unavailable.")
    else:
        try:
            rec_run = await _recommend(
                settings,
                dry_run=dry_run,
                roster_characters=roster_run.roster.characters,
                ambr_data=ambr_data,
            )
        except NotionSchemaError:
            raise
        except (ConfigError, NotionError, MetaError) as exc:
            result.failures.append(f"Recommendations not synced: {exc}")
            print(f"Failed: {exc}")
        else:
            if ambr_data is None and rec_run.ambr_data is not None:
                ambr_data = rec_run.ambr_data
            _collect_ambr_warnings(rec_run.ambr_warnings)
            if rec_run.meta.data is None:
                if (
                    settings.meta_file is None
                    and settings.meta_url is None
                    and not (project_root() / meta_client.DEFAULT_LOCAL_META_REL).is_file()
                ):
                    print("Skipped: no meta data configured.")
                else:
                    detail = (
                        "; ".join(rec_run.meta.warnings)
                        if rec_run.meta.warnings
                        else "no meta data available"
                    )
                    result.failures.append(f"Recommendations not synced: {detail}")
                    print(f"Failed: {detail}")
            else:
                print(format_recommend_run(rec_run, dry_run=dry_run))
                if rec_run.plan is not None:
                    for note in rec_run.plan.notes:
                        print(f"note: {note}")
                _report(rec_run.warnings, "warning")
                if rec_run.meta.source == "old cache" or rec_run.meta.warnings:
                    meta_warnings.extend(rec_run.meta.warnings)

    if roster_run is not None and not result.cookies_expired:
        try:
            card_plans, card_warnings = await _sync_build_cards(
                settings,
                dry_run=dry_run,
                roster_characters=roster_run.roster.characters,
                meta_data=rec_run.meta.data if rec_run is not None else None,
                recommendation_plan=rec_run.plan if rec_run is not None else None,
                ambr_data=ambr_data,
            )
        except (NotionSchemaError, classify.DataFileError):
            raise
        except NotionError as exc:
            result.failures.append(f"Build cards not synced: {exc}")
            print(f"Build cards failed: {exc}")
        else:
            if summary := format_cards_summary(card_plans, dry_run=dry_run):
                print(summary)
            _report(card_warnings, "warning")

    _section("sync-needs")
    if result.cookies_expired:
        print("Skipped: the cookies were rejected.")
    else:
        try:
            needs = await _sync_needs(
                settings,
                dry_run=dry_run,
                ambr_data=ambr_data,
                roster_characters=roster_run.roster.characters if roster_run is not None else (),
            )
        except NotionSchemaError:
            raise
        except HoyolabAuthError as exc:
            result.cookies_expired = True
            result.failures.append(f"Needs not synced: {exc}")
            print(f"Skipped: {exc}")
        except (ConfigError, HoyolabError, NotionError, classify.DataFileError) as exc:
            result.failures.append(f"Needs not synced: {exc}")
            print(f"Failed: {exc}")
        else:
            if ambr_data is None and needs.ambr_data is not None:
                ambr_data = needs.ambr_data
            _collect_ambr_warnings(needs.ambr_warnings)
            print(format_needs_run(needs, dry_run=dry_run))
            for note in needs.notes:
                print(f"note: {note}")
            _report(needs.warnings, "warning")

    _section("daily")
    result.daily = await _daily(
        settings,
        dry_run=dry_run,
        run_warnings=[*result.failures, *ambr_warnings, *meta_warnings],
        cookies_expired=result.cookies_expired,
        snapshot_path=snapshot_path,
        no_ingest=no_ingest,
        roster_characters=roster_run.roster.characters if roster_run is not None else (),
        recommendation_plan=rec_run.plan if rec_run is not None else None,
        meta_data=rec_run.meta.data if rec_run is not None else None,
        ambr_data=ambr_data,
    )
    result.cookies_expired = result.cookies_expired or result.daily.cookies_expired
    print(format_daily_run(result.daily, dry_run=dry_run))
    _report(result.daily.warnings, "warning")
    return result


def cmd_run(args: argparse.Namespace) -> int:
    log_file = None if args.no_log else (args.log_file or default_log_file())
    with _logging_to(log_file):
        try:
            settings = Settings.load()
            snapshot_path = _resolve_snapshot_path(
                settings, snapshot_file=args.snapshot_file, no_snapshot=args.no_snapshot
            )
            clock = Clock(settings)
            now = clock.now_utc()
            mode = ", dry run" if args.dry_run else ""
            print(
                f"== run at {clock.to_local(now).isoformat(timespec='minutes')} "
                f"({now.isoformat(timespec='minutes')}), "
                f"server day {day_title(clock.server_day(now))}{mode}"
            )
            result = asyncio.run(
                _run(
                    settings,
                    dry_run=args.dry_run,
                    snapshot_path=snapshot_path,
                    no_ingest=args.no_ingest,
                )
            )
        except (ConfigError, NotionError, classify.DataFileError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            print("== run failed: the daily page was not written.")
            return EXIT_FAILED

        if args.dry_run:
            print("Dry run: nothing was written to Notion.")
        if result.failures or result.cookies_expired:
            print(f"== run finished with problems: {len(result.failures)} failed or skipped.")
            return EXIT_FAILED
        print("== run finished.")
        return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gplanner", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser(
        "init-notion", help="Create the five Notion databases under NOTION_PARENT_PAGE_ID."
    )
    mode = init.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="Only check the databases' properties. No writes."
    )
    mode.add_argument(
        "--dry-run", action="store_true", help="Print what would be created and write nothing."
    )
    init.set_defaults(func=cmd_init_notion)

    roster = commands.add_parser(
        "sync-roster", help="Sync the character roster from HoYoLAB into Notion."
    )
    roster.add_argument(
        "--dry-run", action="store_true", help="Print what would change and write nothing."
    )
    roster.add_argument(
        "--all-cards",
        action="store_true",
        help="Build or refresh Build Card bodies for every character, not only Building ones.",
    )
    roster.set_defaults(func=cmd_sync_roster)

    needs = commands.add_parser(
        "sync-needs",
        help="Work out what the characters you're building need, into Materials and Needs.",
    )
    needs.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would change and write nothing to Notion.",
    )
    needs.set_defaults(func=cmd_sync_needs)

    daily = commands.add_parser(
        "daily",
        help="Create or update today's Daily Log page: resin plan, tasks, checklist, map.",
    )
    daily.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would change and write nothing to Notion.",
    )
    daily_snapshot = daily.add_mutually_exclusive_group()
    daily_snapshot.add_argument(
        "--snapshot-file",
        type=Path,
        help=(
            "Write the structured JSON snapshot here. "
            "Default: out/snapshot.json in the project folder."
        ),
    )
    daily_snapshot.add_argument(
        "--no-snapshot", action="store_true", help="Skip writing snapshot.json."
    )
    daily.add_argument(
        "--no-ingest",
        action="store_true",
        help="Skip pushing snapshot.json to WEB_INGEST_URL.",
    )
    daily.set_defaults(func=cmd_daily)

    push_web = commands.add_parser(
        "push-web",
        help="Push snapshot.json to WEB_INGEST_URL.",
    )
    push_web.add_argument(
        "--file",
        "--snapshot-file",
        type=Path,
        dest="file",
        default=None,
        help=(
            "Path to snapshot JSON. Default: SNAPSHOT_FILE or out/snapshot.json "
            "in the project folder."
        ),
    )
    push_web.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate snapshot.json, WEB_INGEST_URL, and WEB_INGEST_TOKEN without pushing.",
    )
    push_web.set_defaults(func=cmd_push_web)

    refresh = commands.add_parser(
        "refresh-map", help="Fetch the interactive map's data if its version changed."
    )
    refresh.add_argument(
        "--dry-run", action="store_true", help="Only check the map version. Fetch nothing else."
    )
    refresh.set_defaults(func=cmd_refresh_map)

    refresh_ambr = commands.add_parser(
        "refresh-ambr", help="Fetch Project Amber static game data if its version changed."
    )
    refresh_ambr.add_argument(
        "--dry-run", action="store_true", help="Only check the Project Amber version."
    )
    refresh_ambr.set_defaults(func=cmd_refresh_ambr)

    sync_meta = commands.add_parser(
        "sync-meta",
        help="Fetch, validate, and cache weekly meta.json from META_URL or META_FILE.",
    )
    sync_meta.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate meta.json and print a summary without writing to .cache/meta/.",
    )
    sync_meta.add_argument(
        "--file",
        type=Path,
        help="Read meta.json from a local file instead of META_FILE / META_URL.",
    )
    sync_meta.add_argument(
        "--strict",
        action="store_true",
        help="Run semantic and Project Amber cross-checks on meta.json.",
    )
    sync_meta.set_defaults(func=cmd_sync_meta)

    recommend_cmd = commands.add_parser(
        "recommend",
        help="Match weekly meta.json against your roster and sync Teams & auto-pilot targets.",
    )
    recommend_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute recommendations and diff against Notion without writing.",
    )
    recommend_cmd.add_argument(
        "--file",
        type=Path,
        help="Read meta.json from a local file instead of META_FILE / META_URL.",
    )
    recommend_cmd.set_defaults(func=cmd_recommend)

    run = commands.add_parser(
        "run",
        help=(
            "refresh-map, sync-roster, recommend, sync-needs, then daily. What the scheduler calls."
        ),
    )
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would change and write nothing to Notion.",
    )
    log = run.add_mutually_exclusive_group()
    log.add_argument(
        "--log-file",
        type=Path,
        help="Append the output here. Default: logs/run.log in the project folder.",
    )
    log.add_argument("--no-log", action="store_true", help="Only print. Keep no log file.")
    run_snapshot = run.add_mutually_exclusive_group()
    run_snapshot.add_argument(
        "--snapshot-file",
        type=Path,
        help=(
            "Write the structured JSON snapshot here. "
            "Default: out/snapshot.json in the project folder."
        ),
    )
    run_snapshot.add_argument(
        "--no-snapshot", action="store_true", help="Skip writing snapshot.json."
    )
    run.add_argument(
        "--no-ingest",
        action="store_true",
        help="Skip pushing snapshot.json to WEB_INGEST_URL.",
    )
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    # Weapon and character names can fall outside a Windows console's code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")

    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
