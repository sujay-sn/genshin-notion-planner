"""Pure snapshot builder tests (planner/snapshot.py). No network."""

from __future__ import annotations

import ast
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.meta.schema import load_meta_file
from gplanner.models import (
    ArtifactSnapshot,
    ArtifactStat,
    CharacterSnapshot,
    CharacterStat,
    CostPurpose,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    FarmTeam,
    Talents,
    TalentTargets,
    WeaponSnapshot,
)
from gplanner.planner.classify import load_artifact_domains
from gplanner.planner.daily import build_daily
from gplanner.planner.recommend import recommend
from gplanner.planner.snapshot import SNAPSHOT_SCHEMA_VERSION, build_snapshot, material_key

ROOT = Path(__file__).parent.parent
EVERY_DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
NOW = datetime(2026, 11, 26, 19, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> Clock:
    return Clock(Settings.load({}))


def _notes(*, resin_full_in_seconds: int = 38400) -> DailyNotes:
    return DailyNotes(
        current_resin=120,
        max_resin=200,
        resin_full_in_seconds=resin_full_in_seconds,
        completed_commissions=2,
        max_commissions=4,
        commission_reward_claimed=False,
        weekly_discounts_left=2,
        max_weekly_discounts=3,
        expeditions_finished=1,
        expeditions_out=3,
        max_expeditions=5,
        realm_currency=1800,
        max_realm_currency=2400,
        transformer_ready_in_seconds=0,
    )


def test_snapshot_module_is_pure() -> None:
    source = (ROOT / "src" / "gplanner" / "planner" / "snapshot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = (
        "os",
        "sys",
        "pathlib",
        "socket",
        "aiohttp",
        "yaml",
        "json",
        "gplanner.notion",
        "gplanner.config",
        "gplanner.hoyolab",
        "gplanner.ambr",
        "gplanner.meta.client",
    )
    for mod in imported:
        assert not any(mod == bad or mod.startswith(f"{bad}.") for bad in forbidden), mod


def test_snapshot_rejects_naive_datetime(clock: Clock) -> None:
    page = build_daily(clock, NOW, notes=None, materials=(), characters=(), needs=())
    with pytest.raises(ValueError, match="timezone-aware"):
        build_snapshot(
            clock,
            datetime(2026, 11, 26, 19, 0),  # noqa: DTZ001
            local_tz="America/New_York",
            notes=None,
            page=page,
            resin_plan=page.resin_plan,
            characters=(),
            materials=(),
        )


def test_snapshot_standalone_daily_shape_and_null_notes(clock: Clock) -> None:
    chars = (
        FarmCharacter(
            "char-nahida",
            "Nahida",
            priority=1,
            icon="https://example.invalid/nahida-icon.png",
            cover="https://example.invalid/nahida-cover.png",
            hoyo_id=10000073,
            building=True,
            build_status="Building",
            recommended_set="4pc Deepwood Memories",
            build_check="Set OK · Main stats OK",
        ),
    )
    mats = (
        FarmMaterial(
            "mat-lotus",
            "Kalpalata Lotus",
            "Local specialty",
            source="Map: Kalpalata Lotus",
            region="Sumeru",
            farm_days=EVERY_DAY,
            map_link="https://example.invalid/lotus-route",
            short_by=12,
            back_at="2026-11-26T16:30:00.000-05:00",
            icon="https://example.invalid/lotus.png",
            item_id=101217,
            resin_cost=0,
        ),
        FarmMaterial(
            "mat-book",
            "Teachings of Ingenuity",
            "Talent book",
            source="Steeple of Ignorance",
            region="Sumeru",
            farm_days=("Tue", "Fri", "Sun"),
            short_by=9,
            item_id=104332,
            resin_cost=20,
        ),
    )
    needs = (
        FarmNeed("char-nahida", "mat-lotus", 12, purposes=(CostPurpose("level", 80, 90, 12),)),
    )
    teams = (
        FarmTeam(
            page_id="team-1",
            name="Hyperbloom",
            team_key="nahida-hyperbloom",
            active=True,
            member_pages=("char-nahida",),
            readiness_pct=82,
            archetype="Hyperbloom",
            notes="Core Abyss squad",
        ),
    )
    page = build_daily(
        clock,
        NOW,
        notes=None,
        materials=mats,
        characters=chars,
        needs=needs,
        teams=teams,
        warnings=["Real-Time Notes unavailable"],
    )
    snap = build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=None,
        page=page,
        resin_plan=page.resin_plan,
        characters=chars,
        materials=mats,
        teams=teams,
        warnings=page.warnings,
        needs=needs,
        respawn_hours=48,
    )

    encoded = json.dumps(snap)
    decoded = json.loads(encoded)

    assert decoded["schema_version"] == SNAPSHOT_SCHEMA_VERSION == 1
    assert decoded["respawn_hours"] == 48
    assert decoded["generated_at"] == "2026-11-26T19:00:00+00:00"
    assert decoded["server_day"] == "2026-11-26"
    assert decoded["title"] == "Thu 26 Nov"
    assert decoded["is_server_monday"] is False
    assert decoded["next_reset_utc"] == "2026-11-26T20:00:00+00:00"
    assert decoded["local_tz"] == "America/New_York"
    assert decoded["notes"] is None
    assert decoded["meta"] is None
    assert decoded["warnings"] == ["Real-Time Notes unavailable"]

    # page_id is an in-memory join key and is never published.
    assert decoded["characters"] == [
        {
            "page_id": None,
            "hoyo_id": 10000073,
            "name": "Nahida",
            "priority": 1,
            "building": True,
            "build_status": "Building",
            "build_check": "Set OK · Main stats OK",
            "recommended_set": "4pc Deepwood Memories",
            "icon": "https://example.invalid/nahida-icon.png",
            "cover": "https://example.invalid/nahida-cover.png",
            "roster": None,
            "recommendation": None,
            "needs": [
                {
                    "item_key": "item:101217",
                    "item_id": 101217,
                    "name": "Kalpalata Lotus",
                    "quantity": 12,
                    "material_short_by": 12,
                    "purposes": [{"kind": "level", "current": 80, "target": 90, "quantity": 12}],
                }
            ],
        }
    ]
    # The pickup says who it's for, their active team and what it levels up.
    assert decoded["resin_plan"]["overworld_tasks"][0]["reasons"] == [
        {
            "name": "Nahida",
            "hoyo_id": 10000073,
            "team": "Hyperbloom",
            "quantity": 12,
            "purposes": [{"kind": "level", "current": 80, "target": 90, "quantity": 12}],
        }
    ]
    assert len(decoded["teams"]) == 1
    assert decoded["teams"][0]["key"] == "nahida-hyperbloom"
    assert decoded["teams"][0]["state"] == "building"
    assert decoded["teams"][0]["members"] == [
        {"page_id": None, "hoyo_id": 10000073, "name": "Nahida"}
    ]
    assert decoded["teams"][0]["page_id"] is None
    assert all(m["page_id"] is None for m in decoded["materials"])
    assert decoded["resin_plan"]["overworld_tasks"][0]["page_id"] is None
    assert decoded["resin_plan"]["budget"]["is_estimated"] is True
    assert decoded["resin_plan"]["mode"] == "balanced"
    assert len(decoded["resin_plan"]["overworld_tasks"]) == 1
    assert decoded["resin_plan"]["overworld_tasks"][0]["back_at_utc"] == "2026-11-26T21:30:00+00:00"
    assert decoded["resin_plan"]["overworld_tasks"][0]["item_key"] == "item:101217"
    assert len(decoded["materials"]) == 2
    assert decoded["materials"][0]["item_id"] == 101217
    assert [m["item_key"] for m in decoded["materials"]] == ["item:101217", "item:104332"]


def test_material_key_prefers_item_id_and_cleans_names() -> None:
    assert material_key(101217, "Kalpalata Lotus") == "item:101217"
    assert material_key(None, "  Small   Lamp Grass ") == "name:small lamp grass"
    assert material_key(0, "Windwheel\tAster") == "name:windwheel aster"
    assert material_key(None, "Bad\x00Name") == "name:badname"
    assert material_key(None, "   ") == "name:unknown"
    long_key = material_key(None, "x" * 300)
    assert long_key == "name:" + "x" * 128


def test_snapshot_sums_repeat_needs_and_skips_unknown_materials(clock: Clock) -> None:
    chars = (
        FarmCharacter("char-a", "Alpha", hoyo_id=1),
        FarmCharacter("char-b", "Beta", hoyo_id=2),
    )
    mats = (
        FarmMaterial("mat-x", "Xeno Crystal", "Common enemy drop", item_id=11, short_by=3),
        FarmMaterial("mat-y", "Yellow Lily", "Local specialty", short_by=0),
    )
    needs = (
        FarmNeed("char-a", "mat-y", 4),
        FarmNeed("char-a", "mat-x", 2),
        FarmNeed("char-a", "mat-x", 5),
        FarmNeed("char-a", "mat-gone", 9),
        FarmNeed("char-b", "mat-x", 0),
    )
    page = build_daily(clock, NOW, notes=None, materials=mats, characters=chars, needs=needs)
    snap = build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=None,
        page=page,
        resin_plan=page.resin_plan,
        characters=chars,
        materials=mats,
        needs=needs,
    )
    by_name = {c["name"]: c for c in snap["characters"]}
    assert by_name["Alpha"]["needs"] == [
        {
            "item_key": "item:11",
            "item_id": 11,
            "name": "Xeno Crystal",
            "quantity": 7,
            "material_short_by": 3,
            "purposes": [],
        },
        {
            "item_key": "name:yellow lily",
            "item_id": None,
            "name": "Yellow Lily",
            "quantity": 4,
            "material_short_by": 0,
            "purposes": [],
        },
    ]
    assert by_name["Beta"]["needs"] == []
    assert snap["respawn_hours"] is None


def test_snapshot_domain_run_says_which_talents_it_levels(clock: Clock) -> None:
    chars = (
        FarmCharacter("char-a", "Alpha", hoyo_id=1),
        FarmCharacter("char-b", "Beta", hoyo_id=2),
    )
    books = ("Teachings of Ingenuity", "Guide to Ingenuity")
    mats = tuple(
        FarmMaterial(
            f"mat-{i}",
            name,
            "Talent book",
            source="Steeple of Ignorance",
            region="Sumeru",
            farm_days=EVERY_DAY,
            short_by=9,
            item_id=104332 + i,
            resin_cost=20,
        )
        for i, name in enumerate(books)
    )
    needs = (
        FarmNeed("char-a", "mat-0", 9, purposes=(CostPurpose("skill", 1, 6, 9),)),
        FarmNeed(
            "char-a",
            "mat-1",
            30,
            purposes=(CostPurpose("skill", 1, 6, 12), CostPurpose("burst", 4, 8, 18)),
        ),
        FarmNeed("char-b", "mat-1", 6, purposes=(CostPurpose("normal", 1, 6, 6),)),
    )
    teams = (
        FarmTeam("team-1", "Alpha Burn", "alpha-burn", True, member_pages=("char-a",)),
        FarmTeam("team-2", "Benched", "benched", False, member_pages=("char-b",)),
    )
    page = build_daily(
        clock, NOW, notes=None, materials=mats, characters=chars, needs=needs, teams=teams
    )
    snap = build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=None,
        page=page,
        resin_plan=page.resin_plan,
        characters=chars,
        materials=mats,
        teams=teams,
        needs=needs,
    )
    (step,) = [s for s in snap["resin_plan"]["steps"] if s["category"] == "talent_book"]
    by_name = {r["name"]: r for r in step["reasons"]}
    assert by_name["Alpha"] == {
        "name": "Alpha",
        "hoyo_id": 1,
        "team": "Alpha Burn",
        "quantity": 39,
        "purposes": [
            {"kind": "skill", "current": 1, "target": 6, "quantity": 21},
            {"kind": "burst", "current": 4, "target": 8, "quantity": 18},
        ],
    }
    # Only active teams are named.
    assert by_name["Beta"]["team"] is None
    assert by_name["Beta"]["purposes"] == [
        {"kind": "normal", "current": 1, "target": 6, "quantity": 6}
    ]


def test_snapshot_full_run_merges_roster_recommendations_meta_and_excludes_secrets(
    clock: Clock,
) -> None:
    meta = load_meta_file(ROOT / "tests" / "fixtures" / "meta" / "meta_valid.json")
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    roster = (
        CharacterSnapshot(
            hoyo_id=10000073,
            name="Nahida",
            element="Dendro",
            weapon_type="Catalyst",
            rarity=5,
            level=90,
            ascension=6,
            ascension_ambiguous=False,
            constellation=2,
            talents=Talents(1, 9, 9),
            weapon=WeaponSnapshot(
                hoyo_id=14511,
                name="A Thousand Floating Dreams",
                rarity=5,
                level=90,
                ascension=6,
                refinement=1,
                icon="https://example.invalid/dream.png",
            ),
            icon="https://example.invalid/nahida.png",
            display_image="https://example.invalid/nahida-card.png",
            artifacts=(
                ArtifactSnapshot(
                    id=1,
                    name="Labyrinth Wayfarer",
                    slot="Flower",
                    set_name="Deepwood Memories",
                    rarity=5,
                    level=20,
                    main_stat=ArtifactStat("HP", "4780"),
                    sub_stats=(ArtifactStat("Elemental Mastery", "82", rolls=4),),
                ),
            ),
            stats=(CharacterStat("Elemental Mastery", "890", base="115", add="775"),),
        ),
        CharacterSnapshot(
            hoyo_id=10000025,
            name="Xingqiu",
            element="Hydro",
            weapon_type="Sword",
            rarity=4,
            level=80,
            ascension=5,
            ascension_ambiguous=False,
            constellation=6,
            talents=Talents(1, 8, 9),
            weapon=WeaponSnapshot(11403, "Sacrificial Sword", 4, 90, 6, 5),
        ),
        CharacterSnapshot(
            hoyo_id=10000065,
            name="Kuki Shinobu",
            element="Electro",
            weapon_type="Sword",
            rarity=4,
            level=90,
            ascension=6,
            ascension_ambiguous=False,
            constellation=2,
            talents=Talents(1, 9, 6),
            weapon=WeaponSnapshot(11407, "Iron Sting", 4, 90, 6, 1),
        ),
        CharacterSnapshot(
            hoyo_id=10000067,
            name="Collei",
            element="Dendro",
            weapon_type="Bow",
            rarity=4,
            level=70,
            ascension=4,
            ascension_ambiguous=False,
            constellation=6,
            talents=Talents(1, 6, 6),
            weapon=WeaponSnapshot(15401, "Favonius Warbow", 4, 80, 5, 3),
        ),
    )
    recs = recommend(roster, meta)
    chars = (
        FarmCharacter(
            page_id="p-nahida",
            name="Nahida",
            priority=1,
            icon="https://example.invalid/nahida.png",
            cover="https://example.invalid/nahida-namecard.png",
            hoyo_id=10000073,
            building=False,
            build_status="Needs Artifacts",
            recommended_set="4pc Deepwood Memories",
            build_check="Fix Sands, Goblet, Circlet",
        ),
    )
    notes = _notes(resin_full_in_seconds=38400)
    page = build_daily(
        clock,
        NOW,
        notes=notes,
        materials=(),
        characters=chars,
        needs=(),
        artifact_domains=domains,
    )
    # Also ensure secret-like settings do not leak anywhere into snapshot output.
    _ = Settings.load(
        {
            "GENSHIN_UID": "999999999",
            "HOYOLAB_LTUID_V2": "secret-ltuid",
            "HOYOLAB_LTOKEN_V2": "secret-ltoken",
            "HOYOLAB_LTMID_V2": "secret-ltmid",
            "NOTION_TOKEN": "secret-notion",
            "META_TOKEN": "secret-meta",
            "WEB_INGEST_TOKEN": "secret-ingest",
        }
    )

    snap = build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=notes,
        page=page,
        resin_plan=page.resin_plan,
        characters=chars,
        materials=(),
        roster=roster,
        recommendations=recs,
        meta=meta,
        warnings=("All good",),
    )

    raw_json = json.dumps(snap)
    for forbidden in (
        "999999999",
        "secret-ltuid",
        "secret-ltoken",
        "secret-ltmid",
        "secret-notion",
        "secret-meta",
        "secret-ingest",
        "GENSHIN_UID",
        "ltoken",
        "ltuid",
    ):
        assert forbidden not in raw_json

    decoded = json.loads(raw_json)
    assert decoded["notes"]["current_resin"] == 120
    assert decoded["notes"]["resin_full_at_utc"] == "2026-11-27T05:40:00+00:00"
    assert decoded["meta"] == {
        "version": meta.version,
        "game_version": meta.game_version,
        "generated_at": meta.generated_at.isoformat(),
    }
    assert decoded["teams"]
    assert all("slots" in t and "members" in t for t in decoded["teams"])
    # Each recommended team carries how much of its full strength this account reaches.
    assert all(0 <= t["account_potential"] <= 100 for t in decoded["teams"])

    nahida = next(c for c in decoded["characters"] if c["hoyo_id"] == 10000073)
    assert nahida["page_id"] is None
    assert nahida["roster"]["weapon"]["label"] == "A Thousand Floating Dreams Lv90 R1"
    assert nahida["roster"]["artifacts"][0]["set_name"] == "Deepwood Memories"
    assert nahida["roster"]["stats"][0]["final"] == "890"
    assert nahida["recommendation"]["in_meta"] is True
    assert nahida["recommendation"]["meta_tier"] == "S+"
    assert isinstance(nahida["recommendation"]["target_talents"], dict)

    # A roster character with no farm entry still serializes cleanly
    collei = next(c for c in decoded["characters"] if c["hoyo_id"] == 10000067)
    assert collei["page_id"] is None
    assert collei["roster"]["constellation"] == 6

    # When resin is already full, resin_full_at_utc is None
    full_notes = replace(notes, current_resin=200, resin_full_in_seconds=0)
    snap_full = build_snapshot(
        clock,
        NOW,
        local_tz="America/New_York",
        notes=full_notes,
        page=page,
        resin_plan=page.resin_plan,
        characters=chars,
        materials=(),
    )
    assert snap_full["notes"]["resin_full_at_utc"] is None
    assert TalentTargets() == TalentTargets()
