"""Unit tests for the pure meta-to-roster recommendation engine (M9.1).

All fixtures use synthetic IDs/names (zero real UIDs, cookies, or nicknames).
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from gplanner.ambr.client import _read_cached as read_ambr_cache
from gplanner.meta.schema import (
    ArtifactSetOption,
    ArtifactSetPiece,
    MetaCharacter,
    MetaData,
    MetaMainStats,
    MetaSource,
    MetaStopPoints,
    MetaTeam,
    MetaTeamSlot,
    MetaWeapon,
    StatBenchmark,
    load_meta_file,
)
from gplanner.models import (
    AmbrAvatar,
    AmbrData,
    AmbrWeapon,
    ArtifactSnapshot,
    ArtifactStat,
    CharacterSnapshot,
    CharacterStat,
    Talents,
    TalentTargets,
    WeaponSnapshot,
)
from gplanner.planner.recommend import (
    ManualCharacterOverride,
    recommend,
)

NOW = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)
ROOT = Path(__file__).parent.parent
CACHE_META = ROOT / ".cache" / "meta" / "7.2-2026w49" / "meta.json"
CACHE_AMBR = ROOT / ".cache" / "ambr" / "72f1"


DEFAULT_TALENT_TARGETS = TalentTargets(1, 8, 9)
DEFAULT_TALENTS = Talents(1, 8, 9)


def _source() -> tuple[MetaSource, ...]:
    return (
        MetaSource(
            name="Fixture Source",
            url="https://example.invalid/meta",
            kind="curated",
            fetched_at=NOW,
        ),
    )


def _meta_char(
    name: str,
    *,
    hoyo_id: int | None = None,
    tier: str = "S",
    role: str = "Support",
    key_constellations: tuple[int, ...] = (),
    talent_priority: tuple[str, ...] = ("burst", "skill"),
    talent_targets: TalentTargets = DEFAULT_TALENT_TARGETS,
    er_target: float = 160.0,
    stat_benchmarks: tuple[StatBenchmark, ...] = (),
    recommended_sets: tuple[ArtifactSetOption, ...] | None = None,
    sands: tuple[str, ...] = ("Energy Recharge", "ATK%"),
    goblet: tuple[str, ...] = ("Pyro DMG Bonus",),
    circlet: tuple[str, ...] = ("CRIT Rate", "CRIT DMG"),
    ranked_weapons: tuple[MetaWeapon, ...] | None = None,
) -> MetaCharacter:
    return MetaCharacter(
        name=name,
        hoyo_id=hoyo_id,
        tier=tier,
        role=role,
        key_constellations=key_constellations,
        stop_points=MetaStopPoints(
            target_level=90,
            talent_priority=talent_priority,
            talent_targets=talent_targets,
            er_target=er_target,
            substat_targets=("Energy Recharge", "CRIT Rate"),
            stat_benchmarks=stat_benchmarks,
        ),
        recommended_sets=recommended_sets
        or (ArtifactSetOption(pieces=(ArtifactSetPiece("Noblesse Oblige", 4),)),),
        main_stats=MetaMainStats(sands=sands, goblet=goblet, circlet=circlet),
        ranked_weapons=ranked_weapons or (MetaWeapon(name="Favonius Sword", rarity=4, rank=1),),
    )


def _artifacts(
    set_name: str = "Noblesse Oblige",
    *,
    sands: tuple[str, str] = ("Energy Recharge", "51.8%"),
    goblet: tuple[str, str] = ("Pyro DMG Bonus", "46.6%"),
    circlet: tuple[str, str] = ("CRIT Rate", "31.1%"),
    set_overrides: dict[str, str] | None = None,
) -> tuple[ArtifactSnapshot, ...]:
    overrides = set_overrides or {}
    return (
        ArtifactSnapshot(
            1,
            "Flower",
            "Flower of Life",
            overrides.get("flower", set_name),
            5,
            20,
            ArtifactStat("HP", "4,780"),
            (),
        ),
        ArtifactSnapshot(
            2,
            "Plume",
            "Plume of Death",
            overrides.get("plume", set_name),
            5,
            20,
            ArtifactStat("ATK", "311"),
            (),
        ),
        ArtifactSnapshot(
            3,
            "Sands",
            "Sands of Eon",
            overrides.get("sands", set_name),
            5,
            20,
            ArtifactStat(*sands),
            (),
        ),
        ArtifactSnapshot(
            4,
            "Goblet",
            "Goblet of Eonothem",
            overrides.get("goblet", set_name),
            5,
            20,
            ArtifactStat(*goblet),
            (),
        ),
        ArtifactSnapshot(
            5,
            "Circlet",
            "Circlet of Logos",
            overrides.get("circlet", set_name),
            5,
            20,
            ArtifactStat(*circlet),
            (),
        ),
    )


def _snapshot(
    hoyo_id: int,
    name: str,
    *,
    element: str = "Pyro",
    weapon_type: str = "Sword",
    level: int = 90,
    constellation: int = 0,
    talents: Talents | None = DEFAULT_TALENTS,
    weapon_level: int = 90,
    weapon_name: str = "Favonius Sword",
    artifacts: tuple[ArtifactSnapshot, ...] | None = None,
    stats: tuple[CharacterStat, ...] | None = None,
) -> CharacterSnapshot:
    return CharacterSnapshot(
        hoyo_id=hoyo_id,
        name=name,
        element=element,
        weapon_type=weapon_type,
        rarity=5,
        level=level,
        ascension=6 if level >= 80 else 4,
        ascension_ambiguous=False,
        constellation=constellation,
        talents=talents,
        weapon=WeaponSnapshot(
            hoyo_id=91000000 + (hoyo_id % 1000),
            name=weapon_name,
            rarity=4,
            level=weapon_level,
            ascension=6 if weapon_level >= 80 else 4,
            refinement=1,
        ),
        icon=f"https://example.invalid/avatar_{hoyo_id}.png",
        artifacts=_artifacts() if artifacts is None else artifacts,
        stats=(CharacterStat("Energy Recharge", "180.0%"),) if stats is None else stats,
    )


def _team(
    key: str,
    chars: tuple[str, str, str, str],
    *,
    mode: str = "abyss",
    rank: int = 1,
    usage_pct: float | None = 25.0,
    roles: tuple[str, str, str, str] = ("On-Field DPS", "Sub-DPS", "Support", "Sustain"),
    subs: tuple[tuple[str, ...], ...] = ((), (), (), ()),
    notes: str = "",
) -> MetaTeam:
    return MetaTeam(
        key=key,
        name=f"Team {key}",
        archetype="Fixture",
        rank=rank,
        usage_pct=usage_pct,
        mode=mode,
        slots=tuple(
            MetaTeamSlot(character=c, role=r, required=True, substitutes=s)
            for c, r, s in zip(chars, roles, subs, strict=True)
        ),
        notes=notes,
    )


def _meta(characters: tuple[MetaCharacter, ...], teams: tuple[MetaTeam, ...]) -> MetaData:
    return MetaData(
        schema_version=1,
        version="7.2-test",
        generated_at=NOW,
        game_version="7.2",
        sources=_source(),
        characters=characters,
        teams=teams,
    )


def test_module_purity_has_no_network_fs_env_or_notion_imports() -> None:
    path = ROOT / "src" / "gplanner" / "planner" / "recommend.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    forbidden_prefixes = (
        "aiohttp",
        "genshin",
        "notion_client",
        "os",
        "pathlib",
        "urllib",
        "requests",
        "httpx",
        "gplanner.notion",
        "gplanner.config",
        "gplanner.hoyolab",
        "gplanner.ambr",
    )
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    for mod in imported:
        assert not mod.startswith(forbidden_prefixes), f"Forbidden import in pure module: {mod}"


def test_name_alias_traveler_and_weapon_resolution() -> None:
    roster = (
        _snapshot(10000047, "Kaedehara Kazuha", element="Anemo", weapon_type="Sword"),
        _snapshot(10000005, "Traveler", element="Dendro", weapon_type="Sword"),
        _snapshot(10000058, "Yae Miko", element="Electro", weapon_type="Catalyst"),
        _snapshot(10000032, "Bennett", element="Pyro", weapon_type="Sword"),
    )
    meta = _meta(
        characters=(
            _meta_char("Kazuha", hoyo_id=None),
            _meta_char("Traveler (Pyro)", hoyo_id=10000005),
            _meta_char("Traveler (Dendro)", hoyo_id=None),
            _meta_char(
                "Yae",
                hoyo_id=None,
                ranked_weapons=(MetaWeapon("Widsith", rarity=4, rank=1),),
            ),
            _meta_char("Bennett", hoyo_id=10000032),
        ),
        teams=(
            _team("t-alias", ("Kazuha", "Cryo Traveler", "Miko", "Bennett")),
            _team("t-lumine", ("Kazuha", "Lumine", "Miko", "Bennett"), rank=2, usage_pct=10.0),
        ),
    )
    ambr = AmbrData(
        version="test",
        avatars={
            10000058: AmbrAvatar(
                10000058,
                "Yae Miko",
                "Electro",
                "Catalyst",
                5,
                "Inazuma",
                "https://example.invalid/y.png",
            ),
        },
        weapons={
            14402: AmbrWeapon(14402, "The Widsith", "Catalyst", 4, "https://example.invalid/w.png"),
        },
        artifact_sets={},
        domains_by_item={},
    )

    plan = recommend(roster, meta, ambr_data=ambr)
    by_id = {c.hoyo_id: c for c in plan.characters}

    assert by_id[10000047].in_meta is True
    assert by_id[10000058].in_meta is True
    # "Widsith" resolved to Catalyst "The Widsith", so it was NOT filtered for Catalyst user
    assert by_id[10000058].filtered_weapons == ()
    assert "Widsith" in by_id[10000058].weapon_target
    # Multi-element Traveler matched "Traveler (Dendro)" over "Traveler (Pyro)" despite hoyo_id
    assert by_id[10000005].in_meta is True

    t_alias = next(t for t in plan.teams if t.key == "t-alias")
    assert [s.assigned_hoyo_id for s in t_alias.slots] == [10000047, 10000005, 10000058, 10000032]
    assert "Resonate Traveler to Cryo" in t_alias.notes

    t_lumine = next(t for t in plan.teams if t.key == "t-lumine")
    assert t_lumine.slots[1].assigned_hoyo_id == 10000005
    assert "Resonate Traveler" not in t_lumine.notes


def test_traveler_falls_back_to_first_entry_when_element_not_in_meta() -> None:
    roster = (
        _snapshot(10000007, "Traveler", element="Geo", weapon_type="Sword"),
        _snapshot(10000032, "Bennett", element="Pyro", weapon_type="Sword"),
        _snapshot(10000025, "Xingqiu", element="Hydro", weapon_type="Sword"),
        _snapshot(10000023, "Xiangling", element="Pyro", weapon_type="Polearm"),
    )
    meta = _meta(
        characters=(
            _meta_char("Traveler (Pyro)", hoyo_id=None, tier="A"),
            _meta_char("Bennett", hoyo_id=10000032),
            _meta_char("Xingqiu", hoyo_id=10000025),
            _meta_char("Xiangling", hoyo_id=10000023),
        ),
        teams=(_team("t-aether", ("Aether", "Bennett", "Xingqiu", "Xiangling")),),
    )
    plan = recommend(roster, meta)
    trav = next(c for c in plan.characters if c.hoyo_id == 10000007)
    assert trav.in_meta is True
    assert trav.meta_tier == "A"
    assert plan.teams[0].slots[0].assigned_hoyo_id == 10000007


def test_weapon_class_filtering_and_empty_after_filter() -> None:
    roster = (
        _snapshot(9001, "Claymore User", weapon_type="Claymore"),
        _snapshot(9002, "Empty Weapon User", weapon_type="Bow"),
        _snapshot(9003, "Support A", weapon_type="Sword"),
        _snapshot(9004, "Support B", weapon_type="Catalyst"),
    )
    meta = _meta(
        characters=(
            _meta_char(
                "Claymore User",
                hoyo_id=9001,
                ranked_weapons=(
                    MetaWeapon("Staff of Homa", rarity=5, rank=1),  # Polearm mismatch
                    MetaWeapon("Wolf's Gravestone", rarity=5, rank=2),  # Claymore valid
                    MetaWeapon("Future Claymore", rarity=5, rank=3),  # Unknown in Ambr -> kept
                ),
            ),
            _meta_char(
                "Empty Weapon User",
                hoyo_id=9002,
                ranked_weapons=(MetaWeapon("Staff of Homa", rarity=5, rank=1),),
            ),
            _meta_char("Support A", hoyo_id=9003),
            _meta_char("Support B", hoyo_id=9004),
        ),
        teams=(_team("t1", ("Claymore User", "Empty Weapon User", "Support A", "Support B")),),
    )
    ambr = AmbrData(
        version="test",
        avatars={
            9001: AmbrAvatar(9001, "Claymore User", "Pyro", "Claymore", 5, None, ""),
            9002: AmbrAvatar(9002, "Empty Weapon User", "Cryo", "Bow", 5, None, ""),
        },
        weapons={
            13501: AmbrWeapon(13501, "Staff of Homa", "Polearm", 5, ""),
            12502: AmbrWeapon(12502, "Wolf's Gravestone", "Claymore", 5, ""),
        },
        artifact_sets={},
        domains_by_item={},
    )
    plan = recommend(roster, meta, ambr_data=ambr)
    by_id = {c.hoyo_id: c for c in plan.characters}

    assert [w.name for w in by_id[9001].valid_weapons] == ["Wolf's Gravestone", "Future Claymore"]
    assert len(by_id[9001].filtered_weapons) == 1
    assert by_id[9001].filtered_weapons[0][0] == "Staff of Homa"
    assert by_id[9001].weapon_target == "Wolf's Gravestone / Future Claymore (Lv 90)"

    assert by_id[9002].valid_weapons == ()
    assert by_id[9002].weapon_target == ""
    assert any("Staff of Homa" in w for w in plan.warnings)


def test_missing_meta_character_in_team_and_off_meta_bench() -> None:
    roster = (
        _snapshot(9001, "Carry", level=90, talents=Talents(8, 8, 8)),
        _snapshot(9002, "MissingMetaDPS", level=70, talents=Talents(2, 3, 4)),
        _snapshot(9003, "MissingMetaSupport", level=70, talents=Talents(1, 5, 5)),
        _snapshot(9004, "Healer", level=90, talents=Talents(1, 8, 9)),
        _snapshot(9005, "BenchChar", level=20, talents=Talents(1, 1, 1)),
    )
    meta = _meta(
        characters=(
            _meta_char(
                "Carry",
                hoyo_id=9001,
                role="On-Field DPS",
                talent_priority=("normal", "skill", "burst"),
                talent_targets=TalentTargets(9, 8, 8),
            ),
            _meta_char("Healer", hoyo_id=9004, role="Sustain"),
        ),
        teams=(
            _team(
                "t-missing-meta",
                ("Carry", "MissingMetaDPS", "MissingMetaSupport", "Healer"),
                roles=("On-Field DPS", "On-Field DPS", "Support", "Sustain"),
            ),
        ),
    )
    plan = recommend(roster, meta)
    by_id = {c.hoyo_id: c for c in plan.characters}

    # Missing-from-meta on-field DPS slot -> Lv 90, (8, 8, 8)
    assert by_id[9002].in_meta is False
    assert by_id[9002].target_level == 90
    assert by_id[9002].target_talents == TalentTargets(8, 8, 8)
    assert by_id[9002].build_check == "No meta build"
    assert by_id[9002].build_status == "Building"

    # Missing-from-meta non-DPS slot -> Lv 90, (1, 8, 8)
    assert by_id[9003].in_meta is False
    assert by_id[9003].target_level == 90
    assert by_id[9003].target_talents == TalentTargets(1, 8, 8)
    assert by_id[9003].build_check == "No meta build"
    assert by_id[9003].build_status == "Building"

    # Pure off-meta bench character -> None targets, Queued, empty build_check
    assert by_id[9005].in_meta is False
    assert by_id[9005].target_level is None
    assert by_id[9005].target_talents == TalentTargets(None, None, None)
    assert by_id[9005].build_check == ""
    assert by_id[9005].build_status == "Queued"

    team_slots = plan.teams[0].slots
    assert team_slots[1].in_meta is False
    assert team_slots[0].in_meta is True


def test_resin_efficient_talent_targets_and_upward_clamping() -> None:
    roster = (
        _snapshot(9001, "DpsCrown", level=80, talents=Talents(10, 6, 7)),
        _snapshot(9002, "SupportNormalLast", level=80, talents=Talents(2, 6, 6)),
        _snapshot(9003, "LowGuidePrio", level=80, talents=Talents(1, 4, 4)),
        _snapshot(9004, "Healer", level=90, talents=Talents(1, 9, 9)),
    )
    meta = _meta(
        characters=(
            _meta_char(
                "DpsCrown",
                hoyo_id=9001,
                role="On-Field DPS",
                talent_priority=("normal", "skill", "burst"),
                talent_targets=TalentTargets(10, 9, 10),
            ),
            _meta_char(
                "SupportNormalLast",
                hoyo_id=9002,
                role="Support",
                talent_priority=("burst", "skill", "normal"),
                talent_targets=TalentTargets(6, 8, 10),
            ),
            _meta_char(
                "LowGuidePrio",
                hoyo_id=9003,
                role="Sub-DPS",
                talent_priority=("skill", "burst"),
                talent_targets=TalentTargets(1, 6, 6),
            ),
            _meta_char("Healer", hoyo_id=9004, role="Sustain"),
        ),
        teams=(_team("t1", ("DpsCrown", "SupportNormalLast", "LowGuidePrio", "Healer")),),
    )
    plan = recommend(roster, meta)
    by_id = {c.hoyo_id: c for c in plan.characters}

    # DpsCrown: current normal=10 clamps upward to 10; burst=10 caps at 9
    assert by_id[9001].target_level == 90
    assert by_id[9001].target_talents == TalentTargets(10, 9, 9)

    # SupportNormalLast: normal<=6 and last in priority -> skipped (base 1), clamped >= current (2)
    assert by_id[9002].target_talents == TalentTargets(2, 8, 9)

    # LowGuidePrio: primary priority skill=6 bumped to MIN_PRIORITY_TALENT=8
    assert by_id[9003].target_talents == TalentTargets(1, 8, 6)


def test_artifact_stat_aliases_er_benchmarks_and_build_statuses() -> None:
    # Ready character using 2pc+2pc, stat aliases (CR, CD, ER, EM, Pyro DMG, HP%, trailing %)
    char_ready = _snapshot(
        9001,
        "AliasReady",
        level=90,
        weapon_level=90,
        talents=Talents(1, 9, 9),
        artifacts=_artifacts(
            sands=("Elemental Mastery", "187"),
            goblet=("Pyro DMG", "46.6%"),
            circlet=("CR", "31.1%"),
            set_overrides={
                "flower": "Crimson Witch of Flames",
                "plume": "Crimson Witch of Flames",
                "sands": "Gilded Dreams",
                "goblet": "Gilded Dreams",
                "circlet": "Wanderer's Troupe",
            },
        ),
        stats=(
            CharacterStat("Max HP", "22,500"),
            CharacterStat("Elemental Mastery", "820"),
            CharacterStat("Energy Recharge", "165.0%"),
        ),
    )
    # Needs Artifacts: guaranteed ready, but fails ER and EM benchmark + wrong goblet
    char_needs_art = _snapshot(
        9002,
        "NeedsArt",
        level=90,
        weapon_level=90,
        talents=Talents(1, 8, 9),
        artifacts=_artifacts(
            sands=("HP", "46.6%"),
            goblet=("DEF", "58.3%"),  # wrong!
            circlet=("HP", "4,780"),  # flat HP (not HP%) -> wrong!
        ),
        stats=(
            CharacterStat("Energy Recharge", "135.2%"),
            CharacterStat("Elemental Mastery", "650"),
        ),
    )
    # Partial stats without ER: er_ok=True and ER omitted from summary
    char_no_er_stat = _snapshot(
        9003,
        "PartialStats",
        level=90,
        weapon_level=90,
        talents=Talents(1, 8, 9),
        artifacts=_artifacts(),
        stats=(CharacterStat("ATK", "2,000"),),
    )
    # No artifacts at all on active team -> Building, summary "No artifacts"
    char_empty_art = _snapshot(
        9004,
        "NoArtBuilding",
        level=80,
        weapon_level=80,
        talents=Talents(1, 6, 6),
        artifacts=(),
        stats=(),
    )
    # Benched -> Queued
    char_queued = _snapshot(
        9005,
        "BenchMeta",
        level=50,
        weapon_level=50,
        talents=Talents(1, 2, 2),
        artifacts=(),
        stats=(),
    )

    meta = _meta(
        characters=(
            _meta_char(
                "AliasReady",
                hoyo_id=9001,
                er_target=160.0,
                stat_benchmarks=(
                    StatBenchmark("EM", 800.0),
                    StatBenchmark("HP", 20000.0),
                ),
                recommended_sets=(
                    ArtifactSetOption(
                        pieces=(
                            ArtifactSetPiece("Crimson Witch of Flames", 2),
                            ArtifactSetPiece("Gilded Dreams", 2),
                        )
                    ),
                ),
                sands=("EM",),
                goblet=("Pyro DMG Bonus",),
                circlet=("CRIT Rate%", "CD"),
            ),
            _meta_char(
                "NeedsArt",
                hoyo_id=9002,
                er_target=160.0,
                stat_benchmarks=(StatBenchmark("Elemental Mastery", 800.0),),
                sands=("HP%",),
                goblet=("Pyro DMG Bonus",),
                circlet=("HP%",),
            ),
            _meta_char("PartialStats", hoyo_id=9003, er_target=180.0),
            _meta_char("NoArtBuilding", hoyo_id=9004),
            _meta_char("BenchMeta", hoyo_id=9005),
        ),
        teams=(_team("t1", ("AliasReady", "NeedsArt", "PartialStats", "NoArtBuilding")),),
    )

    plan = recommend(
        (char_ready, char_needs_art, char_no_er_stat, char_empty_art, char_queued), meta
    )
    by_id = {c.hoyo_id: c for c in plan.characters}

    assert by_id[9001].build_status == "Ready"
    assert by_id[9001].artifacts_ready is True
    assert by_id[9001].build_check == "Set OK · Main stats OK · ER 165%/160%"

    assert by_id[9002].build_status == "Needs Artifacts"
    assert by_id[9002].guaranteed_ready is True
    assert by_id[9002].artifacts_ready is False
    assert "Fix Goblet, Circlet" in by_id[9002].build_check
    assert "ER 135%/160%" in by_id[9002].build_check
    assert "Elemental Mastery 650/800" in by_id[9002].build_check

    assert by_id[9003].build_status == "Ready"
    assert by_id[9003].build_check == "Set OK · Main stats OK"

    assert by_id[9004].build_status == "Building"
    assert by_id[9004].build_check == "No artifacts"

    assert by_id[9005].build_status == "Queued"
    assert by_id[9005].building is False


def test_progressive_autopilot_two_to_three_non_overlapping_teams() -> None:
    # 12 characters for 3 disjoint 4/4 teams, plus an overlapping team and a 3/4 team
    ready_chars = [
        _snapshot(9100 + i, f"Char{i}", level=90, weapon_level=90, talents=Talents(1, 9, 9))
        for i in range(1, 9)
    ]
    building_chars = [
        _snapshot(9100 + i, f"Char{i}", level=70, weapon_level=70, talents=Talents(1, 6, 6))
        for i in range(9, 13)
    ]
    meta_chars = tuple(_meta_char(f"Char{i}", hoyo_id=9100 + i) for i in range(1, 13))

    teams = (
        # Higher rank theater team, but Phase 1 prefers abyss first
        _team(
            "theater-top",
            ("Char9", "Char10", "Char11", "Char12"),
            mode="theater",
            rank=1,
            usage_pct=50.0,
        ),
        _team(
            "abyss-1", ("Char1", "Char2", "Char3", "Char4"), mode="abyss", rank=2, usage_pct=40.0
        ),
        # Overlaps Char1 -> must be skipped
        _team(
            "abyss-overlap",
            ("Char1", "Char5", "Char6", "Char7"),
            mode="abyss",
            rank=3,
            usage_pct=35.0,
        ),
        _team(
            "abyss-2", ("Char5", "Char6", "Char7", "Char8"), mode="abyss", rank=4, usage_pct=30.0
        ),
    )
    meta = _meta(meta_chars, teams)

    # Case A: Both abyss-1 and abyss-2 are Ready -> expands to 3rd team (theater-top)
    plan_expanded = recommend(ready_chars + building_chars, meta)
    assert plan_expanded.active_team_keys == ("abyss-1", "abyss-2", "theater-top")
    assert plan_expanded.expanded_to_three is True
    active_teams = [t for t in plan_expanded.teams if t.active]
    assert {t.key for t in active_teams} == {"abyss-1", "abyss-2", "theater-top"}
    abyss1 = next(t for t in plan_expanded.teams if t.key == "abyss-1")
    assert abyss1.is_ready is True
    assert abyss1.readiness_pct == 100

    # Building chars on 3rd team get contiguous priorities 1..4 in role order
    eval_by_id = {c.hoyo_id: c for c in plan_expanded.characters}
    assert [
        eval_by_id[9109].priority,
        eval_by_id[9110].priority,
        eval_by_id[9111].priority,
        eval_by_id[9112].priority,
    ] == [
        1,
        2,
        3,
        4,
    ]
    # Ready chars on abyss-1/2 are NOT marked Building
    assert eval_by_id[9101].building is False
    assert eval_by_id[9101].priority is None

    # Case B: Make Char8 not ready -> Phase 1 activates 2 Abyss teams, does NOT expand to 3rd
    not_ready_chars = list(ready_chars)
    not_ready_chars[7] = _snapshot(
        9108, "Char8", level=80, weapon_level=90, talents=Talents(1, 8, 9)
    )
    plan_two = recommend(not_ready_chars + building_chars, meta)
    assert plan_two.active_team_keys == ("abyss-1", "abyss-2")
    assert plan_two.expanded_to_three is False
    assert eval_by_id[9109].hoyo_id == 9109
    by_id_two = {c.hoyo_id: c for c in plan_two.characters}
    assert by_id_two[9108].priority == 1
    assert by_id_two[9109].building is False
    assert by_id_two[9109].build_status == "Queued"


def test_phase2_does_not_fall_back_to_three_of_four_team() -> None:
    ready_chars = tuple(
        _snapshot(9200 + i, f"R{i}", level=90, weapon_level=90, talents=Talents(1, 9, 9))
        for i in range(1, 12)  # 11 chars: 2 full 4/4 teams + 3/4 3rd team
    )
    meta_chars = tuple(_meta_char(f"R{i}", hoyo_id=9200 + i) for i in range(1, 13))
    teams = (
        _team("abyss-a", ("R1", "R2", "R3", "R4"), mode="abyss", rank=1),
        _team("abyss-b", ("R5", "R6", "R7", "R8"), mode="abyss", rank=2),
        _team("stygian-partial", ("R9", "R10", "R11", "R12"), mode="stygian", rank=3),
    )
    plan = recommend(ready_chars, _meta(meta_chars, teams))
    assert plan.active_team_keys == ("abyss-a", "abyss-b")
    assert plan.expanded_to_three is False
    partial = next(t for t in plan.teams if t.key == "stygian-partial")
    assert partial.effective_owned == 3
    assert partial.active is False
    assert "Missing: R12 (Sustain)" in partial.notes


def test_manual_and_team_overrides_contiguous_priority_and_dedup() -> None:
    roster = tuple(
        _snapshot(9300 + i, f"U{i}", level=70, weapon_level=70, talents=Talents(1, 5, 5))
        for i in range(1, 10)
    )
    meta_chars = tuple(_meta_char(f"U{i}", hoyo_id=9300 + i) for i in range(1, 10))
    teams = (
        _team("t-forced-off", ("U1", "U2", "U3", "U4"), mode="abyss", rank=1, usage_pct=60.0),
        _team("t-forced-on-a", ("U1", "U5", "U6", "U7"), mode="general", rank=2, usage_pct=30.0),
        _team("t-forced-on-b", ("U1", "U8", "U9", "U2"), mode="general", rank=3, usage_pct=20.0),
    )
    overrides = {
        9305: ManualCharacterOverride(
            building=False, target_level=80
        ),  # active team member, manual
        9303: ManualCharacterOverride(
            building=True, target_level=90
        ),  # bench member forced building
    }
    plan = recommend(
        roster,
        _meta(meta_chars, teams),
        manual_overrides=overrides,
        forced_active_team_keys=frozenset({"t-forced-on-a", "t-forced-on-b"}),
        forced_inactive_team_keys=frozenset({"t-forced-off"}),
    )

    # Both forced-active teams are active (even with overlap on U1); t-forced-off is inactive
    assert plan.active_team_keys == ("t-forced-on-a", "t-forced-on-b")
    assert next(t for t in plan.teams if t.key == "t-forced-off").active is False

    by_id = {c.hoyo_id: c for c in plan.characters}
    # U5 (9305) is manual_override -> priority None, does NOT consume priority counter
    assert by_id[9305].manual_override is True
    assert by_id[9305].priority is None
    assert by_id[9305].target_level == 80

    # U1 (9301) is on both forced-active teams -> deduplicated, gets priority 1 once
    # Remaining non-manual active members U6, U7, U8, U9, U2 get contiguous 2..6
    non_manual_active_prios = sorted(c.priority for c in plan.characters if c.priority is not None)
    assert non_manual_active_prios == [1, 2, 3, 4, 5, 6]
    assert by_id[9301].priority == 1

    # U3 (9303) is bench with manual building=True
    assert by_id[9303].build_status == "Building"
    assert by_id[9303].building is True
    assert by_id[9303].priority is None


def test_readiness_pct_ignores_skipped_normal_attack() -> None:
    # Target talents (1, 9, 9); current (1, 1, 1) -> talent_progress = 1/9, not (1+1/9+1/9)/3
    char = _snapshot(
        9401,
        "SubDps",
        level=90,
        weapon_level=90,
        talents=Talents(1, 1, 1),
        artifacts=_artifacts(),
        stats=(CharacterStat("Energy Recharge", "180.0%"),),
    )
    other = tuple(
        _snapshot(9400 + i, f"Ready{i}", level=90, weapon_level=90, talents=Talents(1, 9, 9))
        for i in range(2, 5)
    )
    meta = _meta(
        characters=(
            _meta_char(
                "SubDps",
                hoyo_id=9401,
                role="Sub-DPS",
                talent_priority=("skill", "burst"),
                talent_targets=TalentTargets(1, 9, 9),
            ),
            *(_meta_char(f"Ready{i}", hoyo_id=9400 + i) for i in range(2, 5)),
        ),
        teams=(_team("t1", ("SubDps", "Ready2", "Ready3", "Ready4")),),
    )
    plan = recommend((char, *other), meta)
    sub = next(c for c in plan.characters if c.hoyo_id == 9401)
    # 0.25 (lv) + 0.20 (wpn) + 0.30 * (1/9) + 0.25 (art) = 0.7333...
    assert sub.readiness_score == pytest.approx(0.7 + 0.3 / 9.0, abs=1e-6)


def test_determinism_across_shuffled_roster_and_teams() -> None:
    roster = (
        _snapshot(9501, "Alpha", weapon_type="Sword", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9502, "Beta", weapon_type="Bow", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9503, "Gamma", weapon_type="Polearm", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9504, "Delta", weapon_type="Catalyst", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9505, "Epsilon", weapon_type="Claymore", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9506, "Zeta", weapon_type="Sword", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9507, "Eta", weapon_type="Bow", level=80, talents=Talents(1, 7, 7)),
        _snapshot(9508, "Theta", weapon_type="Catalyst", level=80, talents=Talents(1, 7, 7)),
    )
    meta_chars = (
        _meta_char(
            "Alpha",
            hoyo_id=9501,
            ranked_weapons=(
                MetaWeapon("Mismatched Polearm", rarity=5, rank=1),
                MetaWeapon("Favonius Sword", rarity=4, rank=2),
            ),
        ),
        _meta_char(
            "Beta",
            hoyo_id=9502,
            ranked_weapons=(
                MetaWeapon("Mismatched Polearm", rarity=5, rank=1),
                MetaWeapon("Favonius Warbow", rarity=4, rank=2),
            ),
        ),
        _meta_char("Gamma", hoyo_id=9503),
        _meta_char("Delta", hoyo_id=9504),
        _meta_char("Epsilon", hoyo_id=9505),
        _meta_char("Zeta", hoyo_id=9506),
        _meta_char("Eta", hoyo_id=9507),
        _meta_char("Theta", hoyo_id=9508),
    )
    teams = (
        _team("team-alpha", ("Alpha", "Beta", "Gamma", "Delta"), rank=1, usage_pct=None),
        _team("team-beta", ("Epsilon", "Zeta", "Eta", "Theta"), rank=1, usage_pct=None),
    )
    ambr = AmbrData(
        version="test",
        avatars={},
        weapons={
            13501: AmbrWeapon(13501, "Mismatched Polearm", "Polearm", 5, ""),
            11401: AmbrWeapon(11401, "Favonius Sword", "Sword", 4, ""),
            15401: AmbrWeapon(15401, "Favonius Warbow", "Bow", 4, ""),
        },
        artifact_sets={},
        domains_by_item={},
    )

    plan_forward = recommend(roster, _meta(meta_chars, teams), ambr_data=ambr)
    plan_reversed = recommend(
        tuple(reversed(roster)),
        _meta(tuple(reversed(meta_chars)), tuple(reversed(teams))),
        ambr_data=ambr,
    )

    assert len(plan_forward.warnings) >= 2
    assert plan_forward == plan_reversed


@pytest.mark.skipif(
    not CACHE_META.is_file() or not CACHE_AMBR.is_dir(),
    reason="Local .cache/meta/7.2-2026w49/meta.json or .cache/ambr/72f1/ not present",
)
def test_cached_meta_and_ambr_regression() -> None:
    meta = load_meta_file(CACHE_META)
    ambr = read_ambr_cache(CACHE_AMBR)

    # Build a synthetic scrubbed roster from Ambr avatars (avoiding duplicate Traveler IDs)
    synthetic_roster: list[CharacterSnapshot] = []
    seen_traveler = False
    for avatar in sorted(ambr.avatars.values(), key=lambda a: a.id):
        if avatar.id in (10000005, 10000007):
            if seen_traveler:
                continue
            seen_traveler = True
        synthetic_roster.append(
            _snapshot(
                avatar.id,
                avatar.name,
                element=avatar.element,
                weapon_type=avatar.weapon_type,
                level=80,
                weapon_level=80,
                talents=Talents(6, 8, 8),
                artifacts=(),
                stats=(),
            )
        )

    plan_a = recommend(synthetic_roster, meta, ambr_data=ambr)
    plan_b = recommend(synthetic_roster, meta, ambr_data=ambr)

    assert plan_a == plan_b  # strictly deterministic
    assert len(plan_a.characters) == len(synthetic_roster)
    assert len(plan_a.teams) >= 2
    assert len(plan_a.active_team_keys) == 2
    # Every active team has 4 non-overlapping members
    active_members = [hid for t in plan_a.teams if t.active for hid in t.member_hoyo_ids]
    assert len(active_members) == len(set(active_members)) == 8
    # Contiguous auto-pilot priorities starting at 1
    prios = sorted(c.priority for c in plan_a.characters if c.priority is not None)
    assert prios == list(range(1, len(prios) + 1))
