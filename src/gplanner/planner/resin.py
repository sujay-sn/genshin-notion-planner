"""Pure daily resin budgeter and priority allocator (DESIGN.md section 6.3).

Zero network, filesystem, environment, or Notion calls. All date/time logic
goes through ``Clock`` and ``gplanner.clock`` helpers.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from gplanner.clock import Clock, weekday_short
from gplanner.models import (
    UNCLASSIFIED,
    AmbrData,
    ArtifactDomain,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
)
from gplanner.planner.classify import (
    DAYS,
    LOCAL_SPECIALTY,
    SUNDAY,
    TALENT_BOOK,
    WEAPON_MATERIAL,
    ArtifactDomainMap,
)

RESIN_REGEN_SECONDS = 480  # 1 Original Resin every 8 minutes
CONDENSED_RESIN_COST = 40  # 1 Condensed = 2 x 20-resin runs
DOMAIN_RESIN = 20  # Talent book, Weapon material, Ley Line, Artifact domain
WORLD_BOSS_RESIN = 40  # Normal boss (cannot use Condensed)
WEEKLY_BOSS_DISCOUNT_RESIN = 30  # First 3 weekly bosses per server week
WEEKLY_BOSS_FULL_RESIN = 60  # 4th+ weekly boss (deferred on Monday)
MAX_WEEKLY_DISCOUNTS = 3
DEFAULT_ESTIMATED_DAILY_RESIN = 180
FAIR_PASS1_CHAR_RESIN_CAP = 80  # 2 boss runs or 4 domain/ley-line runs (2 Condensed)

# How resin is split between the building teams, chosen in the app.
RESIN_MODE_BALANCED = "balanced"  # every building character gets some, then priority order
RESIN_MODE_FINISH_FIRST = "finish_first"  # one team at a time, main DPS first
RESIN_MODES: tuple[str, ...] = (RESIN_MODE_BALANCED, RESIN_MODE_FINISH_FIRST)

NON_DOMAIN_ARTIFACT_SETS: frozenset[str] = frozenset({"gladiator's finale", "wanderer's troupe"})

_WEEKLY_BOSS_DROP = "Weekly boss drop"
_BOSS_DROP = "Boss drop"
_ASCENSION_GEM = "Ascension gem"
_COMMON_ENEMY_DROP = "Common enemy drop"
_CHARACTER_EXP = "Character EXP"
_MORA = "Mora"

_TALENT_PREFIX_WEIGHTS: tuple[tuple[str, int], ...] = (
    ("Teachings of ", 1),
    ("Guide to ", 3),
    ("Philosophies of ", 9),
)
_EXP_PER_RUN: dict[str, int] = {
    "hero's wit": 6,
    "adventurer's experience": 24,
    "wanderer's advice": 120,
}
_PIECE_PREFIX_RE = re.compile(r"^\d+pc\s+", re.IGNORECASE)
_STATIC_DAILY_TODO_KEYS: frozenset[str] = frozenset(
    {
        "commissions",
        "spend resin",
        "expeditions",
        "teapot",
        "weekly bosses",
        "reputation bounties",
        "parametric transformer",
    }
)


@dataclass(frozen=True)
class ResinBudget:
    current_resin: int | None  # None when notes is None
    max_resin: int
    regen_before_reset: int | None  # None when notes is None
    total_available: int  # current + regen (or DEFAULT_ESTIMATED_DAILY_RESIN when estimated)
    seconds_until_reset: int
    capped_before_reset: bool
    overflow_resin: int  # wasted regen if unspent before reset
    is_estimated: bool  # True when notes is None


@dataclass(frozen=True)
class ResinStep:
    tier: int  # 1=weekly_boss, 2=day_domain, 3=world_boss/ley_line, 4=artifact_domain
    category: (
        str  # weekly_boss|talent_book|weapon_material|boss|ascension_gem|ley_line|artifact_domain
    )
    key: str  # Unique to-do prefix before ":" (matches PageBlock.key)
    source: str  # Boss name, Domain name, or Ley Line name
    region: str | None
    runs: int  # Total clears / claims
    resin_per_run: int  # 30, 20, or 40
    total_resin: int  # runs * resin_per_run
    condensed_runs: int  # total_resin // 40 if condensed_eligible else 0
    single_runs: int  # (total_resin % 40) // 20 if condensed_eligible else runs
    condensed_eligible: bool
    materials: tuple[str, ...] = ()
    short_by_total: int | None = None
    characters: tuple[str, ...] = ()
    icon: str | None = None
    notes: str = ""


@dataclass(frozen=True)
class OverworldTask:
    material: FarmMaterial
    characters: tuple[FarmCharacter, ...]
    back_at: datetime | None  # aware UTC/local instant only while > clock.now_utc(now)


@dataclass(frozen=True)
class _ResinCandidate:
    priority_key: tuple[int, int, str]
    sub_tier_order: int
    intra_tie_breaker: tuple[Any, ...]
    tier: int
    category: str
    key: str
    source: str
    region: str | None
    runs_needed: int
    resin_per_run: int
    condensed_eligible: bool
    materials: tuple[str, ...]
    short_by_total: int | None
    chars: tuple[FarmCharacter, ...]
    icon: str | None


@dataclass(frozen=True)
class ResinPlan:
    server_day: date
    is_server_monday: bool
    budget: ResinBudget
    steps: tuple[ResinStep, ...]
    overworld_tasks: tuple[OverworldTask, ...]
    allocated_resin: int
    unallocated_resin: int
    total_condensed: int  # sum(step.condensed_runs for step in steps)
    deferred_weekly_bosses: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    mode: str = RESIN_MODE_BALANCED


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _sanitize_key(raw: str) -> str:
    cleaned = " ".join(raw.replace(":", " - ").split()).strip(" -")
    return cleaned or "Step"


def _priority_key(character: FarmCharacter) -> tuple[bool, int, str]:
    return (character.priority is None, character.priority or 0, character.name)


def _best_char_priority_key(characters: Sequence[FarmCharacter]) -> tuple[int, int, str]:
    if not characters:
        return (2, 0, "")
    best = min(characters, key=_priority_key)
    return (1 if best.priority is None else 0, best.priority or 0, best.name)


def _wants_artifact_resin(char: FarmCharacter) -> bool:
    """Done levelling and still short of artifacts that resin can get.

    Levelling a piece to +20 and stat targets don't need resin, so they don't count.
    """
    if char.build_status != "Needs Artifacts" or not char.recommended_set.strip():
        return False
    return char.farm_artifacts is not False


def _merge_characters(
    mats: Sequence[FarmMaterial],
    users_by_material: Mapping[str, tuple[FarmCharacter, ...]],
) -> tuple[FarmCharacter, ...]:
    seen: dict[str, FarmCharacter] = {}
    for mat in mats:
        for char in users_by_material.get(mat.page_id, ()):
            seen.setdefault(char.page_id, char)
    return tuple(sorted(seen.values(), key=_priority_key))


def _first_icon(mats: Sequence[FarmMaterial]) -> str | None:
    for mat in mats:
        if mat.icon:
            return mat.icon
    return None


def _first_region(mats: Sequence[FarmMaterial]) -> str | None:
    for mat in mats:
        if mat.region:
            return mat.region
    return None


def _dedup_names(mats: Sequence[FarmMaterial]) -> tuple[str, ...]:
    seen: set[str] = set()
    names: list[str] = []
    for mat in mats:
        if mat.name not in seen:
            seen.add(mat.name)
            names.append(mat.name)
    return tuple(names)


def _talent_family_and_weight(name: str) -> tuple[str, int]:
    stripped = name.strip()
    folded = stripped.casefold()
    for prefix, weight in _TALENT_PREFIX_WEIGHTS:
        if folded.startswith(prefix.casefold()):
            return stripped[len(prefix) :].strip(), weight
    return "", 1


def _find_artifact_domain(
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
    set_name: str,
) -> ArtifactDomain | None:
    if artifact_domains is None:
        return None
    if isinstance(artifact_domains, ArtifactDomainMap):
        return artifact_domains.find(set_name)
    target = _norm(set_name)
    if not target:
        return None
    direct = artifact_domains.get(set_name)
    if direct is not None:
        return direct
    for key, domain in artifact_domains.items():
        if _norm(key) == target:
            return domain
    for domain in artifact_domains.values():
        if any(_norm(s) == target for s in domain.sets):
            return domain
    return None


def _parse_recommended_sets(recommended_set: str) -> list[str]:
    remaining: list[str] = []
    seen: set[str] = set()
    for part in recommended_set.split(" / "):
        cleaned = _PIECE_PREFIX_RE.sub("", part.strip()).strip()
        if not cleaned:
            continue
        folded = _norm(cleaned)
        if folded in NON_DOMAIN_ARTIFACT_SETS or folded in seen:
            continue
        seen.add(folded)
        remaining.append(cleaned)
    return remaining


def _artifact_set_icon(
    ambr_data: AmbrData | None,
    wanted_sets: Sequence[str],
    domain: ArtifactDomain | None,
) -> str | None:
    if ambr_data is None:
        return None
    by_name: dict[str, str] = {}
    for entry in ambr_data.artifact_sets.values():
        if entry.icon_url:
            by_name.setdefault(_norm(entry.name), entry.icon_url)
    for name in wanted_sets:
        icon = by_name.get(_norm(name))
        if icon:
            return icon
    if domain is not None:
        for name in domain.sets:
            icon = by_name.get(_norm(name))
            if icon:
                return icon
    return None


def _unique_step_key(
    base_key: str,
    step: ResinStep,
    used_keys: set[str],
) -> str:
    candidate = _sanitize_key(base_key)
    if _norm(candidate) not in used_keys:
        used_keys.add(_norm(candidate))
        return candidate

    if step.materials:
        mat_hint = _sanitize_key(step.materials[0])
        if mat_hint and _norm(mat_hint) not in _norm(candidate):
            with_mat = _sanitize_key(f"{candidate} ({mat_hint})")
            if _norm(with_mat) not in used_keys:
                used_keys.add(_norm(with_mat))
                return with_mat

    idx = 2
    while True:
        numbered = _sanitize_key(f"{candidate} ({idx})")
        if _norm(numbered) not in used_keys:
            used_keys.add(_norm(numbered))
            return numbered
        idx += 1


def _candidate_step(cand: _ResinCandidate, runs: int) -> ResinStep:
    spent = runs * cand.resin_per_run
    return ResinStep(
        tier=cand.tier,
        category=cand.category,
        key=cand.key,
        source=cand.source,
        region=cand.region,
        runs=runs,
        resin_per_run=cand.resin_per_run,
        total_resin=spent,
        condensed_runs=runs // 2 if cand.condensed_eligible else 0,
        single_runs=runs % 2 if cand.condensed_eligible else runs,
        condensed_eligible=cand.condensed_eligible,
        materials=cand.materials,
        short_by_total=cand.short_by_total,
        characters=tuple(c.name for c in cand.chars),
        icon=cand.icon,
    )


def _artifact_domain_step(
    eligible: Sequence[FarmCharacter],
    remaining_resin: int,
    *,
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
    ambr_data: AmbrData | None,
    plan_notes: list[str],
    order: Mapping[str, int] | None = None,
) -> ResinStep | None:
    """One artifact domain taking all ``remaining_resin``, or None when there's nothing to farm.

    Without ``order``, the domain most characters share wins, then the top priority. With it
    (the Finish first team cascade), the domain of the character earliest in ``order`` wins.
    """
    if remaining_resin < DOMAIN_RESIN:
        return None
    # domain key -> (name, region, domain, characters by page, wanted sets)
    found: dict[
        str, tuple[str, str | None, ArtifactDomain | None, dict[str, FarmCharacter], list[str]]
    ] = {}
    for char in eligible:
        for set_name in _parse_recommended_sets(char.recommended_set):
            dom = _find_artifact_domain(artifact_domains, set_name)
            if dom is None:
                note = (
                    f"Unmapped artifact set '{set_name}' for {char.name} "
                    "(add to data/artifact_domains.yaml); skipped in domain budgeting."
                )
                if note not in plan_notes:
                    plan_notes.append(note)
                continue
            entry = found.setdefault(_norm(dom.domain), (dom.domain, dom.region, dom, {}, []))
            entry[3][char.page_id] = char
            if all(_norm(existing) != _norm(set_name) for existing in entry[4]):
                entry[4].append(set_name)
    if not found:
        return None

    def rank(
        entry: tuple[str, str | None, ArtifactDomain | None, dict[str, FarmCharacter], list[str]],
    ) -> tuple[Any, ...]:
        chars = list(entry[3].values())
        if order is None:
            return (-len(chars), _priority_key(min(chars, key=_priority_key)), entry[0])
        first = min(order.get(c.page_id, len(order)) for c in chars)
        return (first, -len(chars), entry[0])

    domain_name, region, domain_obj, chars_map, wanted = min(found.values(), key=rank)
    if order is None:
        sorted_chars = tuple(sorted(chars_map.values(), key=_priority_key))
    else:
        sorted_chars = tuple(
            sorted(chars_map.values(), key=lambda c: (order.get(c.page_id, len(order)), c.name))
        )
    wanted_sets = tuple(wanted)
    runs = remaining_resin // DOMAIN_RESIN
    return ResinStep(
        tier=4,
        category="artifact_domain",
        key=f"Artifact — {domain_name}",
        source=domain_name,
        region=region,
        runs=runs,
        resin_per_run=DOMAIN_RESIN,
        total_resin=runs * DOMAIN_RESIN,
        condensed_runs=runs // 2,
        single_runs=runs % 2,
        condensed_eligible=True,
        materials=wanted_sets,
        short_by_total=None,
        characters=tuple(c.name for c in sorted_chars),
        icon=_artifact_set_icon(ambr_data, wanted_sets, domain_obj),
    )


def _allocate_balanced(
    candidates: Sequence[_ResinCandidate],
    remaining_resin: int,
    *,
    characters: Sequence[FarmCharacter],
    teams: Sequence[FarmTeam],
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
    ambr_data: AmbrData | None,
    plan_notes: list[str],
) -> tuple[list[ResinStep], int]:
    """Balanced: every building character gets some resin, then the rest in priority order.

    Pass 1 caps each lead character at FAIR_PASS1_CHAR_RESIN_CAP, pass 2 tops up in exact
    priority order, and whatever is left goes to one shared artifact domain.
    """
    ordered = sorted(
        candidates, key=lambda c: (c.priority_key, c.sub_tier_order, c.intra_tie_breaker)
    )
    allocated_runs = [0] * len(ordered)
    pass1_spent_by_lead_char: dict[str | tuple[str, int], int] = {}

    # Pass 1: Bounded fairness pass (cap per lead character at FAIR_PASS1_CHAR_RESIN_CAP)
    for idx, cand in enumerate(ordered):
        if remaining_resin < DOMAIN_RESIN:
            break
        lead_key: str | tuple[str, int] = cand.chars[0].page_id if cand.chars else ("__anon__", idx)
        spent_by_lead = pass1_spent_by_lead_char.get(lead_key, 0)
        cap_runs = max(0, FAIR_PASS1_CHAR_RESIN_CAP - spent_by_lead) // cand.resin_per_run
        runs = min(cand.runs_needed, remaining_resin // cand.resin_per_run, cap_runs)
        if runs > 0:
            allocated_runs[idx] = runs
            spent = runs * cand.resin_per_run
            pass1_spent_by_lead_char[lead_key] = spent_by_lead + spent
            remaining_resin -= spent

    # Pass 2: Top-up pass in exact priority order
    for idx, cand in enumerate(ordered):
        if remaining_resin < DOMAIN_RESIN:
            break
        needed_left = cand.runs_needed - allocated_runs[idx]
        if needed_left <= 0:
            continue
        add_runs = min(needed_left, remaining_resin // cand.resin_per_run)
        if add_runs > 0:
            allocated_runs[idx] += add_runs
            remaining_resin -= add_runs * cand.resin_per_run

    steps = [
        _candidate_step(cand, runs)
        for cand, runs in zip(ordered, allocated_runs, strict=True)
        if runs > 0
    ]

    # Tier 4: one artifact domain takes the rest, for active team members done levelling.
    active_teams = [t for t in teams if t.active]
    if active_teams:
        active_member_ids = {pid for t in active_teams for pid in t.member_pages}
        artifact_pool = [c for c in characters if c.page_id in active_member_ids]
    else:
        artifact_pool = list(characters)
    eligible: dict[str, FarmCharacter] = {}
    for char in artifact_pool:
        if _wants_artifact_resin(char):
            eligible[char.page_id] = char
    art_step = _artifact_domain_step(
        list(eligible.values()),
        remaining_resin,
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
        plan_notes=plan_notes,
    )
    if art_step is not None:
        steps.append(art_step)
        remaining_resin -= art_step.total_resin
    return steps, remaining_resin


def _needs_artifact_farming(char: FarmCharacter) -> bool:
    """For the cascade: artifacts resin can still get, whether or not levelling is done."""
    if not char.recommended_set.strip():
        return False
    if char.farm_artifacts is not None:
        return char.farm_artifacts
    return char.build_status == "Needs Artifacts"


def _allocate_finish_first(
    candidates: Sequence[_ResinCandidate],
    remaining_resin: int,
    *,
    characters: Sequence[FarmCharacter],
    teams: Sequence[FarmTeam],
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
    ambr_data: AmbrData | None,
    plan_notes: list[str],
) -> tuple[list[ResinStep], int]:
    """Finish first team: a strict cascade, one building team at a time.

    The first active team gets all the resin it can use, members in the order the team lists
    them (main DPS first, then by role). Round 1 is guaranteed materials (level, talents,
    weapon); round 2 is one artifact domain for the team. What the team can't use today falls
    through to the next team, then to anyone not on a building team. Resin is never held back.
    """
    active_teams = [t for t in teams if t.active]
    position: dict[str, tuple[int, int]] = {}
    for t_idx, team in enumerate(active_teams):
        for m_idx, page in enumerate(team.member_pages):
            position.setdefault(page, (t_idx, m_idx))
    outside = (len(active_teams), 0)

    def place(cand: _ResinCandidate) -> tuple[int, int]:
        return min((position.get(c.page_id, outside) for c in cand.chars), default=outside)

    ordered = sorted(
        candidates,
        key=lambda c: (place(c), c.priority_key, c.sub_tier_order, c.intra_tie_breaker),
    )
    chars_by_page = {c.page_id: c for c in characters}
    steps: list[ResinStep] = []
    for t_idx in range(len(active_teams) + 1):
        # Round 1: guaranteed materials, in cascade order.
        for cand in ordered:
            if place(cand)[0] != t_idx or remaining_resin < DOMAIN_RESIN:
                continue
            runs = min(cand.runs_needed, remaining_resin // cand.resin_per_run)
            if runs > 0:
                steps.append(_candidate_step(cand, runs))
                remaining_resin -= runs * cand.resin_per_run
        if t_idx == len(active_teams):
            break
        # Round 2: the team's artifacts, its earliest member first.
        team = active_teams[t_idx]
        eligible = [
            chars_by_page[page]
            for page in team.member_pages
            if page in chars_by_page and _needs_artifact_farming(chars_by_page[page])
        ]
        art_step = _artifact_domain_step(
            eligible,
            remaining_resin,
            artifact_domains=artifact_domains,
            ambr_data=ambr_data,
            plan_notes=plan_notes,
            order={page: m_idx for m_idx, page in enumerate(team.member_pages)},
        )
        if art_step is not None:
            steps.append(art_step)
            remaining_resin -= art_step.total_resin
    if active_teams:
        plan_notes.append(
            f"Finish first team: resin goes to {active_teams[0].name} first, main DPS first; "
            "what it can't use today falls through to the next team."
        )
    return steps, remaining_resin


def compute_resin_budget(
    clock: Clock,
    now: datetime,
    notes: DailyNotes | None,
    *,
    estimated_daily_resin: int = DEFAULT_ESTIMATED_DAILY_RESIN,
) -> ResinBudget:
    """Compute today's dynamic resin budget from ``now`` until the next server reset."""
    seconds_until_reset = clock.seconds_until_reset(now)
    if notes is None:
        return ResinBudget(
            current_resin=None,
            max_resin=200,
            regen_before_reset=None,
            total_available=estimated_daily_resin,
            seconds_until_reset=seconds_until_reset,
            capped_before_reset=False,
            overflow_resin=0,
            is_estimated=True,
        )

    current = max(notes.current_resin, 0)
    cap = max(notes.max_resin, 1)
    missing = max(cap - current, 0)

    if missing == 0 or notes.resin_full_in_seconds <= 0:
        regen = 0
        capped = current >= cap
        overflow = (seconds_until_reset // RESIN_REGEN_SECONDS) if capped else 0
    elif seconds_until_reset >= notes.resin_full_in_seconds:
        regen = missing
        capped = True
        overflow = (seconds_until_reset - notes.resin_full_in_seconds) // RESIN_REGEN_SECONDS
    else:
        first_tick_in = notes.resin_full_in_seconds - (missing - 1) * RESIN_REGEN_SECONDS
        if 1 <= first_tick_in <= RESIN_REGEN_SECONDS:
            if seconds_until_reset < first_tick_in:
                regen = 0
            else:
                regen = 1 + (seconds_until_reset - first_tick_in) // RESIN_REGEN_SECONDS
        else:
            regen = seconds_until_reset // RESIN_REGEN_SECONDS
        regen = min(regen, missing)
        capped = False
        overflow = 0

    return ResinBudget(
        current_resin=current,
        max_resin=cap,
        regen_before_reset=regen,
        total_available=current + regen,
        seconds_until_reset=seconds_until_reset,
        capped_before_reset=capped,
        overflow_resin=overflow,
        is_estimated=False,
    )


def plan_resin_budget(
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
    resin_mode: str = RESIN_MODE_BALANCED,
) -> ResinPlan:
    """Allocate today's resin across Tiers 1-4 and collect 0-resin overworld tasks.

    Monday's discounted weekly bosses always go first. ``resin_mode`` decides the rest:
    Balanced spreads it over the building characters, Finish first team cascades through
    the building teams in order (see ``_allocate_finish_first``).
    """
    if resin_mode not in RESIN_MODES:
        resin_mode = RESIN_MODE_BALANCED
    server_day = clock.server_day(now)
    is_monday = clock.is_server_monday(now)
    today = weekday_short(server_day)
    now_utc = clock.now_utc(now)

    budget = compute_resin_budget(clock, now, notes)
    remaining_resin = budget.total_available
    plan_notes: list[str] = []
    if notes is None:
        if is_monday:
            plan_notes.append(
                "Real-Time Notes unavailable; using estimated daily resin budget and "
                "assuming up to 3 weekly boss discounts."
            )
        else:
            plan_notes.append("Real-Time Notes unavailable; using estimated daily resin budget.")

    # Step 1: Character & Need Resolution (Unified Active-Character Gating)
    char_by_id: dict[str, FarmCharacter] = {c.page_id: c for c in characters}
    all_need_material_ids: set[str] = {n.material_page for n in needs if n.quantity > 0}
    raw_users: dict[str, dict[str, FarmCharacter]] = {}
    for need in needs:
        if need.quantity <= 0:
            continue
        char = char_by_id.get(need.character_page)
        if char is None or not char.building:
            continue
        raw_users.setdefault(need.material_page, {})[char.page_id] = char

    users_by_material: dict[str, tuple[FarmCharacter, ...]] = {
        mat_id: tuple(sorted(chars.values(), key=_priority_key))
        for mat_id, chars in raw_users.items()
    }

    def is_eligible_standard(mat: FarmMaterial) -> bool:
        if mat.type == UNCLASSIFIED or mat.short_by is None or mat.short_by <= 0:
            return False
        if not mat.farm_days:
            return False
        if mat.page_id in all_need_material_ids:
            return len(users_by_material.get(mat.page_id, ())) > 0
        return True

    steps: list[ResinStep] = []
    deferred_weekly_bosses: list[str] = []

    # Step 2: Priority Tier 1 — Monday Weekly Boss Discounts (30 resin each)
    if is_monday:
        discounts_left = (
            min(max(notes.weekly_discounts_left, 0), MAX_WEEKLY_DISCOUNTS)
            if notes is not None
            else MAX_WEEKLY_DISCOUNTS
        )
        weekly_groups: dict[str, tuple[str, list[FarmMaterial]]] = {}
        for mat in materials:
            if (
                mat.type != _WEEKLY_BOSS_DROP
                or mat.short_by is None
                or mat.short_by <= 0
                or not mat.farm_days
                or not users_by_material.get(mat.page_id)
            ):
                continue
            boss = mat.source.strip() or mat.name
            boss_key = _norm(boss)
            if boss_key not in weekly_groups:
                weekly_groups[boss_key] = (boss, [])
            weekly_groups[boss_key][1].append(mat)

        ranked_weekly: list[
            tuple[
                tuple[int, int, str], int, str, list[FarmMaterial], tuple[FarmCharacter, ...], int
            ]
        ] = []
        for boss, mats in weekly_groups.values():
            sorted_mats = sorted(mats, key=lambda m: (m.name, m.page_id))
            chars = _merge_characters(sorted_mats, users_by_material)
            sum_short = sum(m.short_by for m in sorted_mats if m.short_by is not None)
            ranked_weekly.append(
                (_best_char_priority_key(chars), -sum_short, boss, sorted_mats, chars, sum_short)
            )
        ranked_weekly.sort(key=lambda item: (item[0], item[1], item[2]))

        scheduled_weekly = 0
        for _, _, boss, sorted_mats, chars, sum_short in ranked_weekly:
            if scheduled_weekly < discounts_left and remaining_resin >= WEEKLY_BOSS_DISCOUNT_RESIN:
                steps.append(
                    ResinStep(
                        tier=1,
                        category="weekly_boss",
                        key=f"Weekly boss — {boss}",
                        source=boss,
                        region=_first_region(sorted_mats),
                        runs=1,
                        resin_per_run=WEEKLY_BOSS_DISCOUNT_RESIN,
                        total_resin=WEEKLY_BOSS_DISCOUNT_RESIN,
                        condensed_runs=0,
                        single_runs=1,
                        condensed_eligible=False,
                        materials=_dedup_names(sorted_mats),
                        short_by_total=sum_short,
                        characters=tuple(c.name for c in chars),
                        icon=_first_icon(sorted_mats),
                    )
                )
                remaining_resin -= WEEKLY_BOSS_DISCOUNT_RESIN
                scheduled_weekly += 1
            else:
                deferred_weekly_bosses.append(boss)

    # Step 3 & Step 4: Unified Priority Tiers 2-3 (Day-Locked Domains, Bosses, Gems, Ley Lines)
    unified_candidates: list[_ResinCandidate] = []

    # Tier 2: Day-Locked Guaranteed Upgrades Open Today
    tier2_groups: dict[
        tuple[str, str, tuple[str, ...]],
        tuple[str, str, tuple[str, ...], list[FarmMaterial]],
    ] = {}
    for mat in materials:
        if mat.type not in {TALENT_BOOK, WEAPON_MATERIAL}:
            continue
        if not is_eligible_standard(mat) or today not in mat.farm_days:
            continue
        domain_name = mat.source.strip() or mat.name
        if mat.type == TALENT_BOOK:
            family_label, _ = _talent_family_and_weight(mat.name)
            family_sort_key: tuple[str, ...] = (
                (family_label.casefold(),) if family_label else (_norm(mat.name),)
            )
            group_id = (domain_name.casefold(), mat.type, family_sort_key)
            label_parts = (family_label,) if family_label else ()
        else:
            weekday_pair = tuple(
                sorted((d for d in mat.farm_days if d != SUNDAY and d in DAYS), key=DAYS.index)
            )
            family_sort_key = weekday_pair or (_norm(mat.name),)
            group_id = (domain_name.casefold(), mat.type, family_sort_key)
            label_parts = weekday_pair

        if group_id not in tier2_groups:
            tier2_groups[group_id] = (domain_name, mat.type, label_parts, [])
        tier2_groups[group_id][3].append(mat)

    for (
        _,
        _,
        family_sort_key,
    ), (domain_name, mat_type, label_parts, mats) in tier2_groups.items():
        sorted_mats = sorted(mats, key=lambda m: (m.name, m.page_id))
        chars = _merge_characters(sorted_mats, users_by_material)
        sum_short = sum(m.short_by for m in sorted_mats if m.short_by is not None)

        if mat_type == TALENT_BOOK:
            weighted_sum = 0
            for m in sorted_mats:
                assert m.short_by is not None
                _, weight = _talent_family_and_weight(m.name)
                weighted_sum += m.short_by * weight
            runs_needed = max(1, math.ceil(weighted_sum / 10))
            step_key = f"{domain_name} — {label_parts[0]}" if label_parts else domain_name
            category = "talent_book"
            sub_tier_order = 1
        else:
            ambr_resolved = False
            if ambr_data is not None and all(
                m.item_id is not None
                and (dom := ambr_data.domains_by_item.get(m.item_id)) is not None
                and m.item_id in dom.reward_ids
                for m in sorted_mats
            ):
                ambr_resolved = True
            if ambr_resolved and ambr_data is not None:
                weighted_sum = 0
                for m in sorted_mats:
                    assert m.item_id is not None and m.short_by is not None
                    dom = ambr_data.domains_by_item[m.item_id]
                    tier_idx = min(dom.reward_ids.index(m.item_id), 3)
                    weighted_sum += m.short_by * (3**tier_idx)
                runs_needed = max(1, math.ceil(weighted_sum / 17))
            else:
                runs_needed = max(1, math.ceil(sum_short / 2))
            step_key = (
                f"{domain_name} — {'/'.join(label_parts)}"
                if label_parts
                else f"{domain_name} — Weapon"
            )
            category = "weapon_material"
            sub_tier_order = 0

        unified_candidates.append(
            _ResinCandidate(
                priority_key=_best_char_priority_key(chars),
                sub_tier_order=sub_tier_order,
                intra_tie_breaker=(domain_name, family_sort_key),
                tier=2,
                category=category,
                key=step_key,
                source=domain_name,
                region=_first_region(sorted_mats),
                runs_needed=runs_needed,
                resin_per_run=DOMAIN_RESIN,
                condensed_eligible=True,
                materials=_dedup_names(sorted_mats),
                short_by_total=sum_short,
                chars=chars,
                icon=_first_icon(sorted_mats),
            )
        )

    # Tier 3a: Normal Bosses (Boss drop / Ascension gem, 40 resin/run)
    boss_groups: dict[str, tuple[str, list[FarmMaterial]]] = {}
    chars_with_boss_need: set[str] = set()
    any_boss_drop_short = False

    for mat in materials:
        if mat.type != _BOSS_DROP or not is_eligible_standard(mat):
            continue
        any_boss_drop_short = True
        for char in users_by_material.get(mat.page_id, ()):
            chars_with_boss_need.add(char.page_id)
        boss = mat.source.strip() or mat.name
        boss_key = _norm(boss)
        if boss_key not in boss_groups:
            boss_groups[boss_key] = (boss, [])
        boss_groups[boss_key][1].append(mat)

    for boss, mats in boss_groups.values():
        sorted_mats = sorted(mats, key=lambda m: (m.name, m.page_id))
        chars = _merge_characters(sorted_mats, users_by_material)
        sum_short = sum(m.short_by for m in sorted_mats if m.short_by is not None)
        runs_needed = max(1, math.ceil(sum_short / 2.5))
        unified_candidates.append(
            _ResinCandidate(
                priority_key=_best_char_priority_key(chars),
                sub_tier_order=2,
                intra_tie_breaker=(-sum_short, boss),
                tier=3,
                category="boss",
                key=f"Boss — {boss}",
                source=boss,
                region=_first_region(sorted_mats),
                runs_needed=runs_needed,
                resin_per_run=WORLD_BOSS_RESIN,
                condensed_eligible=False,
                materials=_dedup_names(sorted_mats),
                short_by_total=sum_short,
                chars=chars,
                icon=_first_icon(sorted_mats),
            )
        )

    for mat in materials:
        if mat.type != _ASCENSION_GEM or not is_eligible_standard(mat):
            continue
        mat_users = users_by_material.get(mat.page_id, ())
        if mat_users:
            if not any(c.page_id not in chars_with_boss_need for c in mat_users):
                continue
        elif any_boss_drop_short:
            continue
        assert mat.short_by is not None
        source = mat.source.strip() or mat.name
        runs_needed = max(1, math.ceil(mat.short_by / 2))
        unified_candidates.append(
            _ResinCandidate(
                priority_key=_best_char_priority_key(mat_users),
                sub_tier_order=3,
                intra_tie_breaker=(-mat.short_by, mat.name),
                tier=3,
                category="ascension_gem",
                key=f"Gems — {source}",
                source=source,
                region=mat.region,
                runs_needed=runs_needed,
                resin_per_run=WORLD_BOSS_RESIN,
                condensed_eligible=False,
                materials=(mat.name,),
                short_by_total=mat.short_by,
                chars=mat_users,
                icon=mat.icon or None,
            )
        )

    # Tier 3b: Ley Lines (Character EXP, Mora, 20 resin/run, Condensed-eligible)
    for mat in materials:
        if mat.type not in {_CHARACTER_EXP, _MORA} or not is_eligible_standard(mat):
            continue
        assert mat.short_by is not None
        mat_users = users_by_material.get(mat.page_id, ())
        if mat.type == _MORA:
            runs_needed = max(1, math.ceil(mat.short_by / 60_000))
            sub_tier_order = 5
        else:
            exp_per_run = _EXP_PER_RUN.get(_norm(mat.name), 6)
            runs_needed = max(1, math.ceil(mat.short_by / exp_per_run))
            sub_tier_order = 4
        source = mat.source.strip() or mat.name
        unified_candidates.append(
            _ResinCandidate(
                priority_key=_best_char_priority_key(mat_users),
                sub_tier_order=sub_tier_order,
                intra_tie_breaker=(mat.name,),
                tier=3,
                category="ley_line",
                key=f"Ley Line — {mat.name}",
                source=source,
                region=mat.region,
                runs_needed=runs_needed,
                resin_per_run=DOMAIN_RESIN,
                condensed_eligible=True,
                materials=(mat.name,),
                short_by_total=mat.short_by,
                chars=mat_users,
                icon=mat.icon or None,
            )
        )

    if resin_mode == RESIN_MODE_FINISH_FIRST:
        cascade_steps, remaining_resin = _allocate_finish_first(
            unified_candidates,
            remaining_resin,
            characters=characters,
            teams=teams,
            artifact_domains=artifact_domains,
            ambr_data=ambr_data,
            plan_notes=plan_notes,
        )
        steps.extend(cascade_steps)
    else:
        balanced_steps, remaining_resin = _allocate_balanced(
            unified_candidates,
            remaining_resin,
            characters=characters,
            teams=teams,
            artifact_domains=artifact_domains,
            ambr_data=ambr_data,
            plan_notes=plan_notes,
        )
        steps.extend(balanced_steps)

    # Step 6: 0-Resin Overworld Tasks
    overworld_candidates: list[tuple[tuple[int, int, str], bool, int, str, OverworldTask]] = []
    for mat in materials:
        if not is_eligible_standard(mat) or today not in mat.farm_days:
            continue
        if not (mat.resin_cost == 0 or mat.type in {LOCAL_SPECIALTY, _COMMON_ENEMY_DROP}):
            continue
        back_at: datetime | None = None
        if mat.back_at:
            parsed = clock.parse(mat.back_at)
            if parsed > now_utc:
                back_at = parsed
        mat_users = users_by_material.get(mat.page_id, ())
        task = OverworldTask(material=mat, characters=mat_users, back_at=back_at)
        overworld_candidates.append(
            (
                _best_char_priority_key(mat_users),
                back_at is not None,
                0 if mat.type == LOCAL_SPECIALTY else 1,
                mat.name,
                task,
            )
        )
    overworld_candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    overworld_tasks = tuple(item[4] for item in overworld_candidates)

    # Step 7: Key Uniqueness & Leftover Accounting
    used_keys: set[str] = set(_STATIC_DAILY_TODO_KEYS) | {
        _norm(task.material.name.split(":", 1)[0]) for task in overworld_tasks
    }
    unique_steps: list[ResinStep] = []
    for step in steps:
        unique_key = _unique_step_key(step.key, step, used_keys)
        unique_steps.append(replace(step, key=unique_key) if unique_key != step.key else step)

    final_steps = tuple(unique_steps)
    allocated_resin = sum(s.total_resin for s in final_steps)
    unallocated_resin = budget.total_available - allocated_resin
    total_condensed = sum(s.condensed_runs for s in final_steps)

    return ResinPlan(
        server_day=server_day,
        is_server_monday=is_monday,
        budget=budget,
        steps=final_steps,
        overworld_tasks=overworld_tasks,
        allocated_resin=allocated_resin,
        unallocated_resin=unallocated_resin,
        total_condensed=total_condensed,
        deferred_weekly_bosses=tuple(deferred_weekly_bosses),
        notes=tuple(plan_notes),
        mode=resin_mode,
    )
