"""Pure daily resin budgeter tests (planner/resin.py). No network."""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import (
    UNCLASSIFIED,
    AmbrArtifactSet,
    AmbrData,
    AmbrDomain,
    ArtifactDomain,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
)
from gplanner.planner.classify import ArtifactDomainMap, load_artifact_domains
from gplanner.planner.resin import (
    DEFAULT_ESTIMATED_DAILY_RESIN,
    FAIR_PASS1_CHAR_RESIN_CAP,
    NON_DOMAIN_ARTIFACT_SETS,
    RESIN_MODE_BALANCED,
    RESIN_MODE_FINISH_FIRST,
    RESIN_REGEN_SECONDS,
    compute_resin_budget,
    plan_resin_budget,
)

ROOT = Path(__file__).parent.parent
EVERY_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# Thu 26 Nov 2026 19:00 UTC -> server time Fri 03:00 (still Thursday), 1h (3600s) before reset.
THU_1H_BEFORE_RESET = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)
# Thu 26 Nov 2026 00:00 UTC -> server time Thu 08:00, 20h (72000s) before reset.
THU_20H_BEFORE_RESET = datetime(2026, 11, 26, 0, 0, tzinfo=UTC)
# Mon 30 Nov 2026 00:00 UTC -> server time Mon 08:00 (Monday), 20h before reset.
MON_MORNING = datetime(2026, 11, 30, 0, 0, tzinfo=UTC)
# Sun 29 Nov 2026 20:30 UTC -> 3:30 PM Boston -> already Monday 04:30 on server!
SUN_AFTER_RESET_MONDAY = datetime(2026, 11, 29, 20, 30, tzinfo=UTC)
# Mon 30 Nov 2026 20:30 UTC -> 3:30 PM Boston -> already Tuesday 04:30 on server!
MON_AFTER_RESET_TUESDAY = datetime(2026, 11, 30, 20, 30, tzinfo=UTC)
# Sun 29 Nov 2026 00:00 UTC -> server time Sun 08:00 (Sunday).
SUN_MORNING = datetime(2026, 11, 29, 0, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> Clock:
    return Clock(Settings.load({}))


def _notes(
    *,
    current_resin: int = 120,
    max_resin: int = 200,
    resin_full_in_seconds: int = 80 * RESIN_REGEN_SECONDS,
    weekly_discounts_left: int = 3,
) -> DailyNotes:
    return DailyNotes(
        current_resin=current_resin,
        max_resin=max_resin,
        resin_full_in_seconds=resin_full_in_seconds,
        completed_commissions=2,
        max_commissions=4,
        commission_reward_claimed=False,
        weekly_discounts_left=weekly_discounts_left,
        max_weekly_discounts=3,
        expeditions_finished=1,
        expeditions_out=3,
        max_expeditions=5,
        realm_currency=1800,
        max_realm_currency=2400,
        transformer_ready_in_seconds=None,
    )


def test_resin_module_is_pure() -> None:
    source = (ROOT / "src" / "gplanner" / "planner" / "resin.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = ("os", "sys", "pathlib", "socket", "aiohttp", "yaml", "json", "gplanner.notion")
    for mod in imported:
        assert not any(mod == bad or mod.startswith(f"{bad}.") for bad in forbidden), mod


# --- compute_resin_budget ---


def test_compute_resin_budget_without_notes_falls_back_to_estimate(clock: Clock) -> None:
    budget = compute_resin_budget(clock, THU_1H_BEFORE_RESET, None)
    assert budget.is_estimated is True
    assert budget.current_resin is None
    assert budget.regen_before_reset is None
    assert budget.max_resin == 200
    assert budget.total_available == DEFAULT_ESTIMATED_DAILY_RESIN
    assert budget.seconds_until_reset == 3600
    assert budget.capped_before_reset is False
    assert budget.overflow_resin == 0

    custom = compute_resin_budget(clock, THU_1H_BEFORE_RESET, None, estimated_daily_resin=160)
    assert custom.total_available == 160


def test_compute_resin_budget_already_full_and_overflow(clock: Clock) -> None:
    notes = _notes(current_resin=200, max_resin=200, resin_full_in_seconds=0)
    budget = compute_resin_budget(clock, THU_1H_BEFORE_RESET, notes)
    assert budget.is_estimated is False
    assert budget.current_resin == 200
    assert budget.regen_before_reset == 0
    assert budget.total_available == 200
    assert budget.capped_before_reset is True
    assert budget.overflow_resin == 3600 // 480  # 7


def test_compute_resin_budget_caps_before_reset_with_overflow(clock: Clock) -> None:
    # 20h = 72000s until reset; 50 missing resin = 24000s to fill -> 48000s overflow (100 resin)
    notes = _notes(current_resin=150, max_resin=200, resin_full_in_seconds=50 * 480)
    budget = compute_resin_budget(clock, THU_20H_BEFORE_RESET, notes)
    assert budget.regen_before_reset == 50
    assert budget.total_available == 200
    assert budget.capped_before_reset is True
    assert budget.overflow_resin == 100


def test_compute_resin_budget_partial_regen_ticks_before_reset(clock: Clock) -> None:
    # 1h = 3600s until reset. Missing 10 resin; first tick in 200s -> 1 + (3400 // 480) = 8 ticks
    notes = _notes(current_resin=190, max_resin=200, resin_full_in_seconds=9 * 480 + 200)
    budget = compute_resin_budget(clock, THU_1H_BEFORE_RESET, notes)
    assert budget.regen_before_reset == 8
    assert budget.total_available == 198
    assert budget.capped_before_reset is False
    assert budget.overflow_resin == 0

    # Just before first tick: seconds_until_reset = 120s, first_tick_in = 121s -> 0 regen
    just_before_reset = datetime(2026, 11, 26, 19, 58, 0, tzinfo=UTC)
    notes_one = _notes(current_resin=198, max_resin=200, resin_full_in_seconds=480 + 121)
    b2 = compute_resin_budget(clock, just_before_reset, notes_one)
    assert b2.regen_before_reset == 0
    assert b2.total_available == 198
    assert b2.capped_before_reset is False


def test_compute_resin_budget_defensive_fallback_and_naive_rejection(clock: Clock) -> None:
    # Synthetic mismatched resin_full_in_seconds (> missing * 480) falls back to // 480
    notes = _notes(current_resin=190, max_resin=200, resin_full_in_seconds=999_999)
    budget = compute_resin_budget(clock, THU_1H_BEFORE_RESET, notes)
    assert budget.regen_before_reset == 3600 // 480  # 7
    assert budget.capped_before_reset is False

    # resin_full_in_seconds <= 0 when current < max
    notes_zero = _notes(current_resin=100, max_resin=200, resin_full_in_seconds=0)
    b_zero = compute_resin_budget(clock, THU_1H_BEFORE_RESET, notes_zero)
    assert (b_zero.regen_before_reset, b_zero.capped_before_reset, b_zero.overflow_resin) == (
        0,
        False,
        0,
    )

    with pytest.raises(ValueError, match="timezone-aware"):
        compute_resin_budget(clock, datetime(2026, 11, 26, 19, 0), None)  # noqa: DTZ001


# --- Tier 1: Monday Weekly Bosses & Active Character Gating ---


def test_monday_weekly_bosses_schedule_up_to_three_and_defer_excess(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Nahida", priority=1, building=True),
        FarmCharacter("c2", "Furina", priority=2, building=True),
        FarmCharacter("c3", "Paused", priority=1, building=False),
    )
    mats = (
        FarmMaterial(
            "w1",
            "Puppet Strings",
            "Weekly boss drop",
            source="Scaramouche",
            farm_days=EVERY_DAY,
            short_by=4,
            icon="https://example.invalid/w1.png",
        ),
        FarmMaterial(
            "w1b",
            "Mirror of Mushin",
            "Weekly boss drop",
            source="scaramouche",
            farm_days=EVERY_DAY,
            short_by=2,
            icon="https://example.invalid/w1b.png",
        ),
        FarmMaterial(
            "w2",
            "Lightless Mass",
            "Weekly boss drop",
            source="All-Devouring Narwhal",
            farm_days=EVERY_DAY,
            short_by=3,
        ),
        FarmMaterial(
            "w3",
            "Daka's Bell",
            "Weekly boss drop",
            source="Guardian of Apep's Oasis",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
        FarmMaterial(
            "w4",
            "Mudra of the Malefic General",
            "Weekly boss drop",
            source="Raiden Shogun",
            farm_days=EVERY_DAY,
            short_by=5,
        ),
        FarmMaterial(
            "w5",
            "Paused Boss Drop",
            "Weekly boss drop",
            source="Andrius",
            farm_days=EVERY_DAY,
            short_by=8,
        ),
    )
    needs = (
        FarmNeed("c1", "w1", 4),
        FarmNeed("c1", "w1b", 2),
        FarmNeed("c1", "w3", 2),
        FarmNeed("c2", "w2", 3),
        FarmNeed("c2", "w4", 5),
        FarmNeed("c3", "w5", 8),
    )
    notes = _notes(current_resin=180, resin_full_in_seconds=20 * 480, weekly_discounts_left=3)
    plan = plan_resin_budget(
        clock, MON_MORNING, notes=notes, materials=mats, characters=chars, needs=needs
    )
    assert plan.is_server_monday is True
    assert len(plan.steps) == 3
    assert [s.key for s in plan.steps] == [
        "Weekly boss — Scaramouche",
        "Weekly boss — Guardian of Apep's Oasis",
        "Weekly boss — Raiden Shogun",  # same c2 prio as Narwhal, higher short_by (5 > 3)
    ]
    # Multiple drops from Scaramouche share 1 claim
    assert plan.steps[0].materials == ("Mirror of Mushin", "Puppet Strings")
    assert plan.steps[0].short_by_total == 6
    assert plan.steps[0].icon == "https://example.invalid/w1b.png"
    assert all(
        s.total_resin == 30 and s.condensed_runs == 0 and s.single_runs == 1 for s in plan.steps
    )
    assert all(not s.condensed_eligible for s in plan.steps)
    # 4th boss deferred (never 60 resin on Monday); paused char's Andrius is ignored completely
    assert plan.deferred_weekly_bosses == ("All-Devouring Narwhal",)
    assert plan.allocated_resin == 90
    assert plan.unallocated_resin == 110


def test_monday_boundary_discounts_zero_low_resin_and_non_monday(clock: Clock) -> None:
    chars = (FarmCharacter("c1", "Nahida", priority=1, building=True),)
    mats = (
        FarmMaterial(
            "w1",
            "Puppet Strings",
            "Weekly boss drop",
            source="Scaramouche",
            farm_days=EVERY_DAY,
            short_by=3,
        ),
        FarmMaterial(
            "w2",
            "Lightless Mass",
            "Weekly boss drop",
            source="Narwhal",
            farm_days=EVERY_DAY,
            short_by=1,
        ),
    )
    needs = (FarmNeed("c1", "w1", 3), FarmNeed("c1", "w2", 1))

    # Sunday 3:30 PM Boston is server Monday; 0 discounts left defers all needed bosses
    plan_zero = plan_resin_budget(
        clock,
        SUN_AFTER_RESET_MONDAY,
        notes=_notes(current_resin=180, resin_full_in_seconds=20 * 480, weekly_discounts_left=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert plan_zero.is_server_monday is True
    assert plan_zero.steps == ()
    assert plan_zero.deferred_weekly_bosses == ("Scaramouche", "Narwhal")

    # Remaining resin < 30 defers second boss
    plan_tight = plan_resin_budget(
        clock,
        MON_MORNING,
        notes=_notes(
            current_resin=50, max_resin=50, resin_full_in_seconds=0, weekly_discounts_left=3
        ),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert [s.source for s in plan_tight.steps] == ["Scaramouche"]
    assert plan_tight.deferred_weekly_bosses == ("Narwhal",)

    # Monday 3:30 PM Boston is already server Tuesday -> Tier 1 inactive
    plan_tue = plan_resin_budget(
        clock,
        MON_AFTER_RESET_TUESDAY,
        notes=_notes(current_resin=180, resin_full_in_seconds=20 * 480, weekly_discounts_left=3),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert plan_tue.is_server_monday is False
    assert plan_tue.steps == ()
    assert plan_tue.deferred_weekly_bosses == ()

    # notes=None on Monday assumes 3 discounts and records a note; needs=() skips weekly bosses
    plan_no_notes = plan_resin_budget(
        clock, MON_MORNING, notes=None, materials=mats, characters=chars, needs=needs
    )
    assert len(plan_no_notes.steps) == 2
    assert plan_no_notes.notes

    plan_minimal_needs = plan_resin_budget(
        clock, MON_MORNING, notes=None, materials=mats, characters=(), needs=()
    )
    assert plan_minimal_needs.steps == ()


# --- Tier 2: Day-Locked Talent Books & Weapon Materials ---


def test_tier2_talent_books_grouped_weighted_and_condensed_math(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Klee", priority=1, building=True),
        FarmCharacter("c2", "Jean", priority=2, building=True),
    )
    mats = (
        FarmMaterial(
            "t1",
            "Teachings of Freedom",
            "Talent book",
            source="Forsaken Rift",
            region="Mondstadt",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
            icon="https://example.invalid/teachings.png",
        ),
        FarmMaterial(
            "t2",
            "Guide to Freedom",
            "Talent book",
            source="Forsaken Rift",
            region="Mondstadt",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "t3",
            "Philosophies of Freedom",
            "Talent book",
            source="Forsaken Rift",
            region="Mondstadt",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=3,
        ),
        # Closed on Thursday
        FarmMaterial(
            "t4",
            "Philosophies of Ballad",
            "Talent book",
            source="Forsaken Rift",
            region="Mondstadt",
            farm_days=("Wed", "Sat", "Sun"),
            short_by=10,
        ),
        # Crown (no farm_days) & Unclassified must be skipped
        FarmMaterial("crown", "Crown of Insight", "Crown", farm_days=(), short_by=2),
        FarmMaterial("unc", "Mystery", UNCLASSIFIED, farm_days=EVERY_DAY, short_by=10),
    )
    needs = (
        FarmNeed("c1", "t1", 5),
        FarmNeed("c1", "t2", 5),
        FarmNeed("c2", "t3", 3),
        FarmNeed("c1", "t4", 10),
        FarmNeed("c1", "crown", 2),
        FarmNeed("c1", "unc", 10),
    )
    # 5*1 + 5*3 + 3*9 = 47 -> ceil(47/10) = 5 runs = 100 resin = 2 Condensed + 1 regular
    plan = plan_resin_budget(
        clock,
        THU_1H_BEFORE_RESET,
        notes=_notes(current_resin=140, max_resin=200, resin_full_in_seconds=999_999),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert len(plan.steps) == 1
    step = plan.steps[0]
    assert step.tier == 2
    assert step.category == "talent_book"
    assert step.key == "Forsaken Rift — Freedom"
    assert step.runs == 5
    assert step.total_resin == 100
    assert step.condensed_runs == 2
    assert step.single_runs == 1
    assert step.condensed_eligible is True
    assert step.icon == "https://example.invalid/teachings.png"
    assert step.characters == ("Klee", "Jean")


def test_tier2_weapon_materials_ambr_weighting_and_sunday_multi_family_keys(clock: Clock) -> None:
    ambr = AmbrData(
        version="72f1",
        avatars={},
        weapons={},
        artifact_sets={},
        domains_by_item={
            114001: AmbrDomain(
                1,
                "Cecilia Garden",
                "Weapon material",
                "Mondstadt",
                ("Mon", "Thu", "Sun"),
                (114001, 114002, 114003, 114004),
            ),
            114004: AmbrDomain(
                1,
                "Cecilia Garden",
                "Weapon material",
                "Mondstadt",
                ("Mon", "Thu", "Sun"),
                (114001, 114002, 114003, 114004),
            ),
            114005: AmbrDomain(
                2,
                "Cecilia Garden",
                "Weapon material",
                "Mondstadt",
                ("Tue", "Fri", "Sun"),
                (114005, 114006, 114007, 114008),
            ),
        },
    )
    chars = (FarmCharacter("c1", "Diluc", priority=1, building=True),)
    mats = (
        FarmMaterial(
            "wm-gold",
            "Scattered Piece of Decarabian's Dream",
            "Weapon material",
            source="Cecilia Garden",
            region="Mondstadt",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=2,
            item_id=114004,
        ),
        FarmMaterial(
            "wm-tue",
            "Boreal Wolf's Milk Tooth",
            "Weapon material",
            source="Cecilia Garden",
            region="Mondstadt",
            farm_days=("Tue", "Fri", "Sun"),
            short_by=4,
            item_id=114005,
        ),
        # Unpaired weapon mats (only Sun) share domain -> disambiguated deterministically
        FarmMaterial(
            "wm-unp1",
            "Unpaired Alpha",
            "Weapon material",
            source="Cecilia Garden",
            farm_days=("Sun",),
            short_by=2,
        ),
        FarmMaterial(
            "wm-unp2",
            "Unpaired Beta",
            "Weapon material",
            source="Cecilia Garden",
            farm_days=("Sun",),
            short_by=2,
        ),
        FarmMaterial(
            "tb-free",
            "Teachings of Freedom",
            "Talent book",
            source="Forsaken Rift",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=10,
        ),
    )
    needs = tuple(FarmNeed("c1", m.page_id, m.short_by or 1) for m in mats)
    # On Sunday, all open; Weapon material sorts before Talent book for same priority char
    # Gold mat: 2 * 3^3 = 54 -> ceil(54/17) = 4 runs
    # Tue mat: 4 * 3^0 = 4 -> ceil(4/17) = 1 run
    # Unpaired: ceil(2/2) = 1 run each
    plan = plan_resin_budget(
        clock,
        SUN_MORNING,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
        ambr_data=ambr,
    )
    keys = [s.key for s in plan.steps]
    assert keys[:4] == [
        "Cecilia Garden — Mon/Thu",
        "Cecilia Garden — Tue/Fri",
        "Cecilia Garden — Weapon",
        "Cecilia Garden — Weapon (Unpaired Beta)",
    ]
    assert keys[4] == "Forsaken Rift — Freedom"
    assert plan.steps[0].runs == 4
    assert plan.steps[1].runs == 1
    assert len(keys) == len(set(keys))


# --- Tier 3a & 3b: Normal Bosses, Ascension Gems, Ley Lines ---


def test_tier3_bosses_skip_gems_when_boss_needed_and_schedule_when_not(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Nahida", priority=1, building=True),
        FarmCharacter("c2", "Neuvillette", priority=2, building=True),
        FarmCharacter("c3", "Benched", priority=1, building=False),
    )
    mats = (
        FarmMaterial(
            "b1",
            "Quelled Creeper",
            "Boss drop",
            source="Dendro Hypostasis",
            region="Sumeru",
            farm_days=EVERY_DAY,
            short_by=6,
        ),
        # Dendro gem needed ONLY by c1 (who already needs a Boss drop) -> skip!
        FarmMaterial(
            "g1",
            "Nagadus Emerald Chunk",
            "Ascension gem",
            source="Dendro bosses",
            farm_days=EVERY_DAY,
            short_by=4,
        ),
        # Hydro gem needed by c2 (who has NO Boss drop short) -> schedule!
        FarmMaterial(
            "g2",
            "Varunada Lazurite Chunk",
            "Ascension gem",
            source="Hydro bosses",
            farm_days=EVERY_DAY,
            short_by=3,
        ),
        # Pyro gem needed ONLY by building=False character -> skip via unified gating!
        FarmMaterial(
            "g3",
            "Agnidus Agate Chunk",
            "Ascension gem",
            source="Pyro bosses",
            farm_days=EVERY_DAY,
            short_by=6,
        ),
        FarmMaterial(
            "exp",
            "Hero's Wit",
            "Character EXP",
            source="Blossom of Revelation",
            farm_days=EVERY_DAY,
            short_by=12,
        ),
        FarmMaterial(
            "mora",
            "Mora",
            "Mora",
            source="Blossom of Wealth",
            farm_days=EVERY_DAY,
            short_by=120_000,
        ),
    )
    needs = (
        FarmNeed("c1", "b1", 6),
        FarmNeed("c1", "g1", 4),
        FarmNeed("c2", "g2", 3),
        FarmNeed("c3", "g3", 6),
        FarmNeed("c2", "exp", 12),
        FarmNeed("c2", "mora", 120_000),
    )
    # 6 Quelled Creeper -> ceil(6/2.5)=3 runs (120 resin)
    # 3 Hydro gem -> ceil(3/2)=2 runs (80 resin) -> 200 total!
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert [s.key for s in plan.steps] == [
        "Boss — Dendro Hypostasis",
        "Gems — Hydro bosses",
    ]
    assert (plan.steps[0].runs, plan.steps[0].condensed_eligible) == (3, False)
    assert (plan.steps[1].runs, plan.steps[1].condensed_eligible) == (2, False)

    # With 240+ resin (or fewer boss runs), EXP sorts before Mora for same character
    mats_small_boss = (replace(mats[0], short_by=2), *mats[1:])
    plan2 = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats_small_boss,
        characters=chars,
        needs=needs,
    )
    # 1 boss (40) + 2 gem (80) + 2 Hero's Wit (40) + 2 Mora (40) = 200
    assert [s.key for s in plan2.steps] == [
        "Boss — Dendro Hypostasis",
        "Gems — Hydro bosses",
        "Ley Line — Hero's Wit",
        "Ley Line — Mora",
    ]
    assert plan2.steps[2].condensed_runs == 1
    assert plan2.steps[3].condensed_runs == 1
    assert plan2.total_condensed == 2


def test_tier3_gems_minimal_needs_empty_rule(clock: Clock) -> None:
    gem = FarmMaterial(
        "g1",
        "Varunada Lazurite Chunk",
        "Ascension gem",
        source="Hydro bosses",
        farm_days=EVERY_DAY,
        short_by=4,
    )
    boss = FarmMaterial(
        "b1",
        "Quelled Creeper",
        "Boss drop",
        source="Dendro Hypostasis",
        farm_days=EVERY_DAY,
        short_by=2,
    )
    plan_with_boss = plan_resin_budget(
        clock, THU_20H_BEFORE_RESET, notes=None, materials=(gem, boss), characters=(), needs=()
    )
    assert [s.key for s in plan_with_boss.steps] == ["Boss — Dendro Hypostasis"]

    plan_gem_only = plan_resin_budget(
        clock, THU_20H_BEFORE_RESET, notes=None, materials=(gem,), characters=(), needs=()
    )
    assert [s.key for s in plan_gem_only.steps] == ["Gems — Hydro bosses"]


# --- Tier 4: Artifact Domains ---


def test_tier4_shared_artifact_domain_beats_single_and_filters_strongbox(clock: Clock) -> None:
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    ambr = AmbrData(
        version="72f1",
        avatars={},
        weapons={},
        artifact_sets={
            15025: AmbrArtifactSet(
                15025, "Deepwood Memories", "https://example.invalid/deepwood.png"
            ),
            15020: AmbrArtifactSet(
                15020, "Emblem of Severed Fate", "https://example.invalid/emblem.png"
            ),
        },
        domains_by_item={},
    )
    chars = (
        # Priority 1 wants Golden Troupe (Denouement of Sin, 1 char)
        FarmCharacter(
            "c1",
            "Furina",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Golden Troupe",
        ),
        # Priority 2 & 3 both want Momiji-Dyed Court (2 chars -> beats 1-char Priority 1!)
        FarmCharacter(
            "c2",
            "Xiangling",
            priority=2,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Emblem of Severed Fate",
        ),
        FarmCharacter(
            "c3",
            "Xingqiu",
            priority=3,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="2pc Emblem of Severed Fate / 2pc Gladiator's Finale",
        ),
        # Ready character & strongbox-only character must be ignored
        FarmCharacter(
            "c4",
            "Nahida",
            priority=1,
            building=False,
            build_status="Ready",
            recommended_set="4pc Deepwood Memories",
        ),
        FarmCharacter(
            "c5",
            "Fischl",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="2pc Gladiator's Finale / 2pc Wanderer's Troupe",
        ),
        # Inactive team member must be ignored when active teams exist
        FarmCharacter(
            "c6",
            "Benched",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Golden Troupe",
        ),
    )
    teams = (
        FarmTeam(
            "t1", "National", "national", active=True, member_pages=("c1", "c2", "c3", "c4", "c5")
        ),
        FarmTeam("t2", "Bench", "bench", active=False, member_pages=("c6",)),
    )
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,  # 180 resin -> 9 runs = 4 Condensed + 1 regular
        materials=(),
        characters=chars,
        needs=(),
        teams=teams,
        artifact_domains=domains,
        ambr_data=ambr,
    )
    assert len(plan.steps) == 1
    step = plan.steps[0]
    assert step.tier == 4
    assert step.category == "artifact_domain"
    assert step.key == "Artifact — Momiji-Dyed Court"
    assert step.source == "Momiji-Dyed Court"
    assert step.region == "Inazuma"
    assert step.runs == 9
    assert step.condensed_runs == 4
    assert step.single_runs == 1
    assert step.characters == ("Xiangling", "Xingqiu")
    assert step.materials == ("Emblem of Severed Fate",)
    assert step.icon == "https://example.invalid/emblem.png"
    assert "gladiator's finale" in NON_DOMAIN_ARTIFACT_SETS
    assert "wanderer's troupe" in NON_DOMAIN_ARTIFACT_SETS


def test_tier4_skips_characters_whose_artifacts_only_need_levelling(clock: Clock) -> None:
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    levelling_only = FarmCharacter(
        "c1",
        "Levelling",
        building=False,
        build_status="Needs Artifacts",
        recommended_set="4pc Emblem of Severed Fate",
        farm_artifacts=False,
    )
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=(),
        characters=(levelling_only,),
        needs=(),
        artifact_domains=domains,
    )
    assert plan.steps == ()

    # Older inputs without the flag still go by build status.
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=(),
        characters=(replace(levelling_only, farm_artifacts=None),),
        needs=(),
        artifact_domains=domains,
    )
    assert [s.category for s in plan.steps] == ["artifact_domain"]


def test_tier4_unmapped_set_fallback_and_no_active_teams_fallback(clock: Clock) -> None:
    chars = (
        FarmCharacter(
            "c1",
            "NodKraiA",
            priority=2,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Future Moon Set",
        ),
        FarmCharacter(
            "c2",
            "NodKraiB",
            priority=3,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="2pc Future Moon Set / 2pc Wanderer's Troupe",
        ),
    )
    # Empty artifact_domains & no active teams -> no fake domain synthesized; warns in plan_notes
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=100, max_resin=200, resin_full_in_seconds=0),
        materials=(),
        characters=chars,
        needs=(),
        teams=(),
        artifact_domains=ArtifactDomainMap(()),
    )
    assert plan.steps == ()
    assert plan.allocated_resin == 0
    assert (
        "Unmapped artifact set 'Future Moon Set' for NodKraiA "
        "(add to data/artifact_domains.yaml); skipped in domain budgeting."
    ) in plan.notes
    assert (
        "Unmapped artifact set 'Future Moon Set' for NodKraiB "
        "(add to data/artifact_domains.yaml); skipped in domain budgeting."
    ) in plan.notes

    # Mapping[str, ArtifactDomain] input works too
    mapping = {
        "Future Moon Set": ArtifactDomain("Lunar Sanctum", "Nod-Krai", ("Future Moon Set",)),
    }
    plan_mapped = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=80, max_resin=200, resin_full_in_seconds=0),
        materials=(),
        characters=chars,
        needs=(),
        artifact_domains=mapping,
    )
    assert plan_mapped.steps[0].key == "Artifact — Lunar Sanctum"
    assert plan_mapped.steps[0].region == "Nod-Krai"
    assert not any("Unmapped artifact set" in n for n in plan_mapped.notes)

    # Mixed 2pc Mapped + 2pc Unmapped: schedules Mapped domain and warns for Unmapped set
    mixed_chars = (
        FarmCharacter(
            "c3",
            "MixedUser",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="2pc Future Moon Set / 2pc Unknown Mystery Set",
        ),
    )
    plan_mixed = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=80, max_resin=200, resin_full_in_seconds=0),
        materials=(),
        characters=mixed_chars,
        needs=(),
        artifact_domains=mapping,
    )
    assert [s.key for s in plan_mixed.steps] == ["Artifact — Lunar Sanctum"]
    assert plan_mixed.steps[0].materials == ("Future Moon Set",)
    assert (
        "Unmapped artifact set 'Unknown Mystery Set' for MixedUser "
        "(add to data/artifact_domains.yaml); skipped in domain budgeting."
    ) in plan_mixed.notes


def test_tier4_active_team_with_no_needing_members_does_not_leak_to_benched(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "ReadyCarry", priority=1, building=False, build_status="Ready"),
        FarmCharacter(
            "c2",
            "BenchedNeedsArt",
            priority=1,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Deepwood Memories",
        ),
    )
    teams = (FarmTeam("t1", "Main", "main", active=True, member_pages=("c1",)),)
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=(),
        characters=chars,
        needs=(),
        teams=teams,
    )
    assert plan.steps == ()
    assert plan.allocated_resin == 0
    assert plan.unallocated_resin == DEFAULT_ESTIMATED_DAILY_RESIN


# --- 0-Resin Overworld Tasks & Key Uniqueness ---


def test_overworld_tasks_sorting_back_at_and_key_uniqueness(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Nahida", priority=1, building=True),
        FarmCharacter("c2", "Tighnari", priority=2, building=True),
        FarmCharacter("c3", "Paused", priority=1, building=False),
    )
    mats = (
        FarmMaterial(
            "ov-wait",
            "Kalpalata Lotus",
            "Local specialty",
            region="Sumeru",
            farm_days=EVERY_DAY,
            short_by=12,
            # future relative to THU_1H_BEFORE_RESET (19:00 UTC)
            back_at="2026-11-26T20:00:00-05:00",
        ),
        FarmMaterial(
            "ov-ready",
            "Nilotpala Lotus",
            "Local specialty",
            region="Sumeru",
            farm_days=EVERY_DAY,
            short_by=8,
            back_at="2026-11-25",  # already past -> back_at=None
        ),
        FarmMaterial(
            "ov-enemy",
            "Fungal Spores",
            "Common enemy drop",
            source="Fungi",
            farm_days=EVERY_DAY,
            short_by=15,
            resin_cost=0,
        ),
        FarmMaterial(
            "ov-paused",
            "Rukkhashava Mushrooms",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=20,
        ),
        # Step with colon in source must be sanitized; duplicate gem sources must disambiguate
        FarmMaterial(
            "tb-colon",
            "Teachings of Freedom",
            "Talent book",
            source="Domain: Forsaken Rift",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "gem-1",
            "Agnidus Agate Fragment",
            "Ascension gem",
            source="Pyro bosses",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
        FarmMaterial(
            "gem-2",
            "Agnidus Agate Chunk",
            "Ascension gem",
            source="Pyro bosses",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
    )
    needs = (
        FarmNeed("c1", "ov-wait", 12),
        FarmNeed("c1", "ov-enemy", 15),
        FarmNeed("c2", "ov-ready", 8),
        FarmNeed("c3", "ov-paused", 20),
        FarmNeed("c1", "tb-colon", 5),
        FarmNeed("c1", "gem-1", 2),
        FarmNeed("c1", "gem-2", 2),
    )
    plan = plan_resin_budget(
        clock,
        THU_1H_BEFORE_RESET,
        notes=_notes(current_resin=180, max_resin=200, resin_full_in_seconds=999_999),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert plan.server_day == date(2026, 11, 26)
    assert [t.material.name for t in plan.overworld_tasks] == [
        "Fungal Spores",  # c1 (prio 1), ready (back_at=None)
        "Kalpalata Lotus",  # c1 (prio 1), waiting (back_at!=None)
        "Nilotpala Lotus",  # c2 (prio 2), ready (back_at=None)
    ]
    assert plan.overworld_tasks[0].back_at is None
    assert plan.overworld_tasks[1].back_at == datetime(2026, 11, 27, 1, 0, tzinfo=UTC)
    assert plan.overworld_tasks[2].back_at is None

    all_keys = [s.key for s in plan.steps] + [t.material.name for t in plan.overworld_tasks]
    assert all(":" not in k for k in all_keys)
    assert len(all_keys) == len(set(all_keys))
    assert plan.allocated_resin == sum(s.total_resin for s in plan.steps)
    assert plan.unallocated_resin == plan.budget.total_available - plan.allocated_resin
    assert plan.total_condensed == sum(s.condensed_runs for s in plan.steps)


def test_tier2_fallback_and_tier3_exp_book_variants(clock: Clock) -> None:
    mats = (
        FarmMaterial(
            "tb-unp",
            "Custom Book",
            "Talent book",
            source="Custom Domain",
            farm_days=("Thu", "Sun"),
            short_by=11,
        ),
        FarmMaterial(
            "wm-no-ambr",
            "Tile of Decarabian's Tower",
            "Weapon material",
            source="Cecilia Garden",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=3,
        ),
        FarmMaterial(
            "exp-adv",
            "Adventurer's Experience",
            "Character EXP",
            source="Blossom of Revelation",
            farm_days=EVERY_DAY,
            short_by=25,
        ),
        FarmMaterial(
            "exp-wan",
            "Wanderer's Advice",
            "Character EXP",
            source="Blossom of Revelation",
            farm_days=EVERY_DAY,
            short_by=120,
        ),
    )
    # 200 resin: wm-no-ambr ceil(3/2)=2 (40), tb-unp ceil(11/10)=2 (40),
    # exp-adv ceil(25/24)=2 (40), exp-wan ceil(120/120)=1 (20) -> 140 resin
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=(),
        needs=(),
    )
    assert [(s.key, s.runs) for s in plan.steps] == [
        ("Cecilia Garden — Mon/Thu", 2),
        ("Custom Domain", 2),
        ("Ley Line — Adventurer's Experience", 2),
        ("Ley Line — Wanderer's Advice", 1),
    ]
    assert plan.allocated_resin == 140
    assert plan.unallocated_resin == 60


def test_tier4_split_2pc_prefers_shared_domain_and_tie_breaks_by_priority(clock: Clock) -> None:
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    chars = (
        FarmCharacter(
            "c1",
            "CharA",
            priority=2,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="2pc Deepwood Memories / 2pc Emblem of Severed Fate",
        ),
        FarmCharacter(
            "c2",
            "CharB",
            priority=3,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Deepwood Memories",
        ),
    )
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=(),
        characters=chars,
        needs=(),
        artifact_domains=domains,
    )
    assert len(plan.steps) == 1
    assert plan.steps[0].key == "Artifact — Spire of Solitary Enlightenment"
    assert plan.steps[0].characters == ("CharA", "CharB")

    # Tie-breaker: equal character count (1 each) picks higher priority (priority=1 over 2)
    tie_chars = (
        replace(chars[0], priority=2, recommended_set="4pc Emblem of Severed Fate"),
        replace(chars[1], priority=1, recommended_set="4pc Deepwood Memories"),
    )
    plan_tie = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=(),
        characters=tie_chars,
        needs=(),
        artifact_domains=domains,
    )
    assert plan_tie.steps[0].key == "Artifact — Spire of Solitary Enlightenment"
    assert plan_tie.steps[0].characters == ("CharB",)


def test_step_key_disambiguates_against_overworld_material_name(clock: Clock) -> None:
    mats = (
        FarmMaterial(
            "tb",
            "Glaze Lily",
            "Talent book",
            source="",  # key falls back to m.name -> collides with overworld task!
            farm_days=("Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "ov",
            "Glaze Lily",
            "Local specialty",
            farm_days=EVERY_DAY,
            short_by=10,
        ),
    )
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=mats,
        characters=(),
        needs=(),
    )
    assert len(plan.steps) == 1
    assert len(plan.overworld_tasks) == 1
    assert plan.steps[0].key != "Glaze Lily"
    assert ":" not in plan.steps[0].key


def test_step_keys_sanitize_colons_and_avoid_static_daily_todo_keys(clock: Clock) -> None:
    chars = (FarmCharacter("c1", "Nahida", priority=1, building=True),)
    mats = (
        FarmMaterial(
            "wb",
            "Boss: Drop",
            "Weekly boss drop",
            source="Lord of Arcane: Wisdom",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
        FarmMaterial(
            "tb-static-1",
            "Custom Book A",
            "Talent book",
            source="Commissions:",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "tb-static-2",
            "Weekly bosses",
            "Talent book",
            source="",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "tb-colon",
            "Teachings of A:B",
            "Talent book",
            source="Domain: Mastery",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=5,
        ),
        FarmMaterial(
            "boss-colon",
            "Core: Alpha",
            "Boss drop",
            source="Hypostasis: Dendro",
            farm_days=EVERY_DAY,
            short_by=2,
        ),
    )
    needs = tuple(FarmNeed("c1", m.page_id, m.short_by or 1) for m in mats)
    plan = plan_resin_budget(
        clock,
        MON_MORNING,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    static_keys = {
        "commissions",
        "spend resin",
        "expeditions",
        "teapot",
        "weekly bosses",
        "reputation bounties",
        "parametric transformer",
    }
    step_keys = [s.key for s in plan.steps]
    assert len(step_keys) == len(mats)
    assert all(":" not in k for k in step_keys)
    assert len(step_keys) == len({k.casefold() for k in step_keys})
    assert all(k.casefold() not in static_keys for k in step_keys)
    assert "Weekly boss — Lord of Arcane - Wisdom" in step_keys
    assert "Domain - Mastery — A - B" in step_keys
    assert "Boss — Hypostasis - Dendro" in step_keys


def test_d19_fair_two_pass_allocator_prevents_starvation_and_respects_priority(
    clock: Clock,
) -> None:
    assert FAIR_PASS1_CHAR_RESIN_CAP == 80

    # Case 1: Prio 1 needs 5 boss runs (200 resin), Prio 2 needs 2 boss runs (80 resin).
    # With 200 resin: Pass 1 caps Prio 1 at 80 resin (2 runs), gives Prio 2 80 resin (2 runs),
    # Pass 2 tops up Prio 1 with remaining 40 resin (1 run -> 3 runs total).
    chars = (
        FarmCharacter("c1", "Carry", priority=1, building=True),
        FarmCharacter("c2", "SubDps", priority=2, building=True),
    )
    mats = (
        FarmMaterial(
            "b1",
            "Carry Boss Drop",
            "Boss drop",
            source="Alpha Boss",
            farm_days=EVERY_DAY,
            short_by=12,  # ceil(12/2.5) = 5 runs
        ),
        FarmMaterial(
            "b2",
            "Sub Boss Drop",
            "Boss drop",
            source="Beta Boss",
            farm_days=EVERY_DAY,
            short_by=5,  # ceil(5/2.5) = 2 runs
        ),
    )
    needs = (FarmNeed("c1", "b1", 12), FarmNeed("c2", "b2", 5))
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=200, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert [(s.key, s.runs, s.total_resin) for s in plan.steps] == [
        ("Boss — Alpha Boss", 3, 120),
        ("Boss — Beta Boss", 2, 80),
    ]
    assert plan.allocated_resin == 200

    # Case 2: Prio 1 boss precedes Prio 5 day-locked talent book!
    # Also test intra-char cap across multiple categories:
    # Prio 1 has talent_book (40 resin) + boss (3 runs = 120 resin);
    # Prio 5 has talent_book (40 resin).
    # With 180 resin:
    # Pass 1: Prio 1 talent_book (40) + Prio 1 boss (1 run = 40, hits 80 cap) + Prio 5 book (40).
    # Pass 2 (60 left): Prio 1 boss gets 1 run (40), leaving 20 resin unallocated (boss needs 40).
    chars_cross = (
        FarmCharacter("c1", "Carry", priority=1, building=True),
        FarmCharacter("c5", "Fifth", priority=5, building=True),
    )
    mats_cross = (
        FarmMaterial(
            "tb5",
            "Philosophies of Freedom",
            "Talent book",
            source="Forsaken Rift",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=2,  # 2*9=18 -> 2 runs (40 resin)
        ),
        FarmMaterial(
            "tb1",
            "Teachings of Resistance",
            "Talent book",
            source="Forsaken Rift",
            farm_days=("Tue", "Fri", "Sun"),
            short_by=15,  # 2 runs (40 resin)
        ),
        FarmMaterial(
            "b1",
            "Carry Boss Drop",
            "Boss drop",
            source="Alpha Boss",
            farm_days=EVERY_DAY,
            short_by=7,  # ceil(7/2.5)=3 runs (120 resin)
        ),
    )
    needs_cross = (
        FarmNeed("c5", "tb5", 2),
        FarmNeed("c1", "tb1", 15),
        FarmNeed("c1", "b1", 7),
    )
    plan_cross = plan_resin_budget(
        clock,
        SUN_MORNING,
        notes=_notes(current_resin=180, max_resin=200, resin_full_in_seconds=0),
        materials=mats_cross,
        characters=chars_cross,
        needs=needs_cross,
    )
    assert [(s.key, s.tier, s.runs) for s in plan_cross.steps] == [
        ("Forsaken Rift — Resistance", 2, 2),
        ("Boss — Alpha Boss", 3, 2),
        ("Forsaken Rift — Freedom", 2, 2),
    ]
    assert plan_cross.allocated_resin == 160
    assert plan_cross.unallocated_resin == 20


def test_d19_zero_resin_and_20_resin_leftover_uses_domain_over_boss(clock: Clock) -> None:
    chars = (
        FarmCharacter("c1", "Carry", priority=1, building=True),
        FarmCharacter("c2", "SubDps", priority=2, building=True),
    )
    mats = (
        FarmMaterial(
            "b1",
            "Boss Drop",
            "Boss drop",
            source="Alpha Boss",
            farm_days=EVERY_DAY,
            short_by=8,  # 4 runs (160 resin)
        ),
        FarmMaterial(
            "mora",
            "Mora",
            "Mora",
            source="Blossom of Wealth",
            farm_days=EVERY_DAY,
            short_by=120_000,  # 2 runs (40 resin)
        ),
    )
    needs = (FarmNeed("c1", "b1", 8), FarmNeed("c2", "mora", 120_000))

    # Zero resin -> no steps allocated
    plan_zero = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=0, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert plan_zero.steps == ()
    assert plan_zero.allocated_resin == 0
    assert plan_zero.unallocated_resin == 0

    # 100 resin -> Pass 1: boss 2 runs (80), ley line 1 run (20); Pass 2: 0 left -> 100 allocated!
    plan_100 = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=100, max_resin=200, resin_full_in_seconds=0),
        materials=mats,
        characters=chars,
        needs=needs,
    )
    assert [(s.key, s.runs, s.total_resin) for s in plan_100.steps] == [
        ("Boss — Alpha Boss", 2, 80),
        ("Ley Line — Mora", 1, 20),
    ]
    assert plan_100.allocated_resin == 100
    assert plan_100.unallocated_resin == 0

    # 140 resin -> Pass 1: boss 2 (80), ley line 2 (40); 20 left -> Pass 2 skips 40-resin boss
    # Wait: here Pass 1 already satisfied Mora (2 runs), leaving 20 unallocated since boss needs 40.
    # If c2 also has a 20-resin talent book, Pass 2 spends that leftover 20 resin on it!
    mats_with_book = (
        *mats,
        FarmMaterial(
            "tb2",
            "Teachings of Freedom",
            "Talent book",
            source="Forsaken Rift",
            farm_days=("Mon", "Thu", "Sun"),
            short_by=20,  # 2 runs (40 resin)
        ),
    )
    needs_with_book = (*needs, FarmNeed("c2", "tb2", 20))
    # 140 resin:
    # Pass 1: c1 boss (2 runs = 80), c2 book (2 runs = 40), c2 mora (1 run = 20, hits c2 80 cap?
    # Wait: c2 spent 40 + 20 = 60 <= 80, total spent = 80 + 40 + 20 = 140 -> 0 left).
    # With 180 resin:
    # Pass 1: c1 boss (2 = 80), c2 book (2 = 40), c2 mora (2 = 40) -> 160 spent, 20 left.
    # Pass 2: 20 left < 40 -> boss skipped, all c2 needs already full -> 20 unallocated.
    # With 140 resin and c2 book needing 4 runs (80):
    # Pass 1: c1 boss (2 = 80), c2 book (2 = 40 -> remaining 20), c2 mora (1 = 20) -> 140 spent.
    plan_140 = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=_notes(current_resin=140, max_resin=200, resin_full_in_seconds=0),
        materials=mats_with_book,
        characters=chars,
        needs=needs_with_book,
    )
    assert plan_140.allocated_resin == 140
    assert [(s.key, s.runs) for s in plan_140.steps] == [
        ("Boss — Alpha Boss", 2),
        ("Forsaken Rift — Freedom", 2),
        ("Ley Line — Mora", 1),
    ]


# --- Resin modes: Balanced vs Finish first team ---


def _two_team_setup() -> tuple[
    tuple[FarmCharacter, ...], tuple[FarmMaterial, ...], tuple[FarmNeed, ...], tuple[FarmTeam, ...]
]:
    chars = (
        FarmCharacter("a1", "TeamOneDps", priority=1),
        FarmCharacter(
            "a2",
            "TeamOneSupport",
            priority=None,
            building=False,
            build_status="Building",
            recommended_set="4pc Emblem of Severed Fate",
            farm_artifacts=True,
        ),
        FarmCharacter("b1", "TeamTwoDps", priority=3),
    )
    mats = (
        FarmMaterial(
            "boss-a",
            "Quelled Creeper",
            "Boss drop",
            source="Dendro Hypostasis",
            farm_days=EVERY_DAY,
            short_by=20,
        ),
        FarmMaterial(
            "boss-b",
            "Hurricane Seed",
            "Boss drop",
            source="Anemo Hypostasis",
            farm_days=EVERY_DAY,
            short_by=10,
        ),
    )
    needs = (FarmNeed("a1", "boss-a", 20), FarmNeed("b1", "boss-b", 10))
    teams = (
        FarmTeam("t1", "Team One", "team-one", active=True, member_pages=("a1", "a2")),
        FarmTeam("t2", "Team Two", "team-two", active=True, member_pages=("b1",)),
    )
    return chars, mats, needs, teams


def test_balanced_mode_spreads_resin_over_both_teams(clock: Clock) -> None:
    chars, mats, needs, teams = _two_team_setup()
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,  # 180 resin
        materials=mats,
        characters=chars,
        needs=needs,
        teams=teams,
        resin_mode=RESIN_MODE_BALANCED,
    )
    assert plan.mode == RESIN_MODE_BALANCED
    runs = {s.source: s.runs for s in plan.steps}
    # Each lead character is capped at 80 resin in pass 1, so both teams get bosses.
    assert runs == {"Dendro Hypostasis": 2, "Anemo Hypostasis": 2}


def test_finish_first_team_cascades_main_dps_then_artifacts_then_next_team(clock: Clock) -> None:
    chars, mats, needs, teams = _two_team_setup()
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,  # 180 resin
        materials=mats,
        characters=chars,
        needs=needs,
        teams=teams,
        artifact_domains=domains,
        resin_mode=RESIN_MODE_FINISH_FIRST,
    )
    assert plan.mode == RESIN_MODE_FINISH_FIRST
    # Team One's DPS takes every boss run it needs (4 x 40), its artifacts get the last 20,
    # even though that support is still levelling, and Team Two gets nothing today.
    assert [(s.source, s.runs) for s in plan.steps] == [
        ("Dendro Hypostasis", 4),
        ("Momiji-Dyed Court", 1),
    ]
    assert plan.steps[1].characters == ("TeamOneSupport",)
    assert any("Finish first team" in note for note in plan.notes)


def test_finish_first_team_falls_through_when_the_first_team_is_done(clock: Clock) -> None:
    chars, mats, needs, teams = _two_team_setup()
    # Team One needs nothing today: its resin falls through to Team Two.
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=mats,
        characters=chars[2:],
        needs=needs[1:],
        teams=teams,
        resin_mode=RESIN_MODE_FINISH_FIRST,
    )
    assert [(s.source, s.runs) for s in plan.steps] == [("Anemo Hypostasis", 4)]


def test_unknown_resin_mode_plans_balanced(clock: Clock) -> None:
    chars, mats, needs, teams = _two_team_setup()
    plan = plan_resin_budget(
        clock,
        THU_20H_BEFORE_RESET,
        notes=None,
        materials=mats,
        characters=chars,
        needs=needs,
        teams=teams,
        resin_mode="hoard",
    )
    assert plan.mode == RESIN_MODE_BALANCED
