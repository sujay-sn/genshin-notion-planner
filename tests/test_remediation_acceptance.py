"""Black-box end-to-end acceptance tests for Wave 1-3 remediation (D-01 through D-22).

Offline only: uses cached ``.cache/ambr/72f1/``, ``meta-n8n/output/meta.json``,
``data/*.yaml``, ``FakeNotion``, and mocked HoYoLAB calculator transport.
Zero UIDs, cookies, tokens, or nicknames.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import genshin
import pytest
from genshin.client.components.calculator.calculator import Calculator

from fake_notion import FakeNotion
from gplanner.ambr.client import _read_cached
from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.hoyolab.client import HoyolabClient, HoyolabError, parse_batch_result
from gplanner.meta import client as meta_client
from gplanner.meta.schema import (
    _canonical_char_name,
    _parse_traveler_name,
    load_meta_file,
    validate_meta_semantics,
)
from gplanner.models import (
    AmbrData,
    ArtifactSnapshot,
    ArtifactStat,
    BatchMaterialSource,
    CharacterSnapshot,
    CharacterStat,
    DailyNotes,
    FarmCharacter,
    FarmMaterial,
    FarmNeed,
    MaterialCost,
    Talents,
    WeaponSnapshot,
)
from gplanner.notion.daily import read_farm, read_teams
from gplanner.notion.needs import (
    NeedRow,
    apply_needs_plan,
    fetch_all,
    material_items,
    plan_materials,
    plan_needs,
    read_build_targets,
)
from gplanner.notion.recommend import (
    apply_recommendations,
    plan_character_recommendations,
    plan_teams,
    read_character_overrides,
    read_team_overrides,
)
from gplanner.notion.repo import apply_plan, plan_roster
from gplanner.notion.schema import CHARACTERS, MATERIALS, NEEDS, TEAMS, init_workspace
from gplanner.planner.build_card import build_character_card
from gplanner.planner.classify import (
    DAYS,
    classify_all,
    load_artifact_domains,
    load_domain_schedule,
    load_overrides,
)
from gplanner.planner.daily import build_daily
from gplanner.planner.needs import cost_request
from gplanner.planner.recommend import recommend
from gplanner.planner.resin import FAIR_PASS1_CHAR_RESIN_CAP, plan_resin_budget
from gplanner.planner.snapshot import build_snapshot
from gplanner.web import validate_snapshot_payload

ROOT = Path(__file__).resolve().parent.parent
META_JSON_PATH = ROOT / "meta-n8n" / "output" / "meta.json"
AMBR_72F1_DIR = ROOT / ".cache" / "ambr" / "72f1"
ARTIFACT_DOMAINS_PATH = ROOT / "data" / "artifact_domains.yaml"
DOMAIN_SCHEDULE_PATH = ROOT / "data" / "domain_schedule.yaml"
MATERIAL_OVERRIDES_PATH = ROOT / "data" / "material_overrides.yaml"

SUNDAY_NOW = datetime(2026, 12, 6, 19, 0, tzinfo=UTC)
MONDAY_NOW = datetime(2026, 11, 30, 19, 0, tzinfo=UTC)

POST_NATLAN_EXPECTED: tuple[tuple[int, str, str, str], ...] = (
    (15041, "Night of the Sky's Unveiling", "Frostladen Machinery", "Nod-Krai"),
    (15042, "Silken Moon's Serenade", "Frostladen Machinery", "Nod-Krai"),
    (15043, "Aubade of Morningstar and Moon", "Moonchild's Treasures", "Nod-Krai"),
    (15044, "A Day Carved From Rising Winds", "Moonchild's Treasures", "Nod-Krai"),
    (15045, "Celestial Gift", "Thorny Crown of the Mountain Wind", "Mondstadt"),
    (15046, "Disenchantment in Deep Shadow", "Thorny Crown of the Mountain Wind", "Mondstadt"),
    (15047, "Scarlet Proof", "Inverted Glacier", "Snezhnaya"),
    (15048, "Heart of the Furnace", "Inverted Glacier", "Snezhnaya"),
)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _no_sleep(_seconds: float) -> None:
    return None


class _MockCalculatorApi:
    """Offline genshin.py transport stub capturing v2/compute payloads."""

    def __init__(self, compute_payload: dict[str, Any]) -> None:
        self._compute_payload = compute_payload
        self.payloads: list[Any] = []
        self.calls: list[tuple[str, Any]] = []

    def calculator(self) -> Calculator:
        return Calculator(self)  # type: ignore[arg-type]

    async def get_character_details(self, character: int, *, uid: int | None = None) -> Any:
        self.calls.append(("calculator_details", (character, uid)))
        return genshin.models.CalculatorCharacterDetails(
            weapon={
                "id": 13516,
                "name": "Bloodsoaked Ruins",
                "icon": "https://example.invalid/weapon.png",
                "weapon_level": 5,
                "weapon_cat_id": 13,
                "level_current": 70,
                "max_level": 90,
            },
            skill_list=[
                {
                    "id": 1001,
                    "group_id": 4131,
                    "name": "Normal Attack",
                    "icon": "https://example.invalid/n.png",
                    "level_current": 6,
                    "max_level": 10,
                },
                {
                    "id": 1002,
                    "group_id": 4132,
                    "name": "Skill",
                    "icon": "https://example.invalid/s.png",
                    "level_current": 7,
                    "max_level": 10,
                },
                {
                    "id": 1003,
                    "group_id": 4139,
                    "name": "Burst",
                    "icon": "https://example.invalid/b.png",
                    "level_current": 7,
                    "max_level": 10,
                },
            ],
            reliquary_list=[],
        )

    async def _execute_calculator(self, data: Any, *, lang: str | None = None) -> Any:
        self.payloads.append(data)
        return genshin.models.CalculatorResult(**self._compute_payload)


def _artifact_set(
    base_id: int,
    set_name: str,
    *,
    sands: str,
    goblet: str,
    circlet: str,
) -> tuple[ArtifactSnapshot, ...]:
    specs = (
        ("Flower of Life", "HP", "4,780"),
        ("Plume of Death", "ATK", "311"),
        ("Sands of Eon", sands, "46.6%"),
        ("Goblet of Eonothem", goblet, "46.6%"),
        ("Circlet of Logos", circlet, "31.1%"),
    )
    return tuple(
        ArtifactSnapshot(
            id=base_id + idx,
            name=f"{set_name} {slot.split()[0]}",
            slot=slot,
            set_name=set_name,
            rarity=5,
            level=20,
            main_stat=ArtifactStat(stat_name, stat_val),
            sub_stats=(ArtifactStat("CRIT DMG", "14.0%"),),
            icon=f"https://example.invalid/art-{base_id + idx}.png",
        )
        for idx, (slot, stat_name, stat_val) in enumerate(specs)
    )


def _build_scrubbed_roster(ambr_data: AmbrData) -> tuple[CharacterSnapshot, ...]:
    def _avatar_meta(hoyo_id: int) -> tuple[str, str, str, int, str]:
        av = ambr_data.avatars[hoyo_id]
        return av.name, av.element, av.weapon_type, av.rarity, av.icon_url

    def _weapon_snap(weapon_id: int, *, level: int, ascension: int) -> WeaponSnapshot:
        w = ambr_data.weapons[weapon_id]
        return WeaponSnapshot(
            hoyo_id=w.id,
            name=w.name,
            rarity=w.rarity,
            level=level,
            ascension=ascension,
            refinement=1,
            icon=w.icon_url,
        )

    def _char(
        hoyo_id: int,
        *,
        level: int,
        ascension: int,
        talents: Talents,
        weapon_id: int,
        weapon_level: int,
        weapon_ascension: int,
        artifacts: tuple[ArtifactSnapshot, ...],
        stats: tuple[CharacterStat, ...],
    ) -> CharacterSnapshot:
        name, element, weapon_type, rarity, icon_url = _avatar_meta(hoyo_id)
        return CharacterSnapshot(
            hoyo_id=hoyo_id,
            name=name,
            element=element,
            weapon_type=weapon_type,
            rarity=rarity,
            level=level,
            ascension=ascension,
            ascension_ambiguous=(level == 80 and ascension == 5),
            constellation=0,
            talents=talents,
            weapon=_weapon_snap(weapon_id, level=weapon_level, ascension=weapon_ascension),
            icon=icon_url,
            display_image=f"https://example.invalid/card-{hoyo_id}.png",
            talent_icons=(
                f"https://example.invalid/t-{hoyo_id}-1.png",
                f"https://example.invalid/t-{hoyo_id}-2.png",
                f"https://example.invalid/t-{hoyo_id}-3.png",
            ),
            artifacts=artifacts,
            stats=stats,
        )

    return (
        # Active Team 1 (flins-lunar-charged): 4/4 complete
        # Flins: Building P1, real 5* weapon Lv70 -> 90, Nod-Krai set
        _char(
            10000120,
            level=80,
            ascension=5,
            talents=Talents(6, 7, 7),
            weapon_id=13516,  # Bloodsoaked Ruins (5* Polearm)
            weapon_level=70,
            weapon_ascension=4,
            artifacts=_artifact_set(
                1000,
                "Night of the Sky's Unveiling",
                sands="ATK%",
                goblet="Electro DMG Bonus",
                circlet="CRIT Rate",
            ),
            stats=(
                CharacterStat("ATK", "2,150"),
                CharacterStat("CRIT Rate", "72.0%"),
                CharacterStat("CRIT DMG", "165.0%"),
                CharacterStat("Energy Recharge", "130.0%"),
            ),
        ),
        # Ineffa: Building P2, 1* placeholder weapon Lv90 -> never Ready, skips weapon costing
        _char(
            10000116,
            level=90,
            ascension=6,
            talents=Talents(1, 9, 8),
            weapon_id=13101,  # Beginner's Protector (1* Polearm)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                2000,
                "Aubade of Morningstar and Moon",
                sands="ATK%",
                goblet="Electro DMG Bonus",
                circlet="CRIT Rate",
            ),
            stats=(
                CharacterStat("ATK", "1,850"),
                CharacterStat("Energy Recharge", "155.0%"),
            ),
        ),
        # Columbina: meets level/talents/5* weapon, missing ER (er_target=180) -> Needs Artifacts
        _char(
            10000125,
            level=90,
            ascension=6,
            talents=Talents(1, 9, 9),
            weapon_id=14522,  # Nocturne's Curtain Call (5* Catalyst)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                3000,
                "Silken Moon's Serenade",
                sands="HP%",
                goblet="Hydro DMG Bonus",
                circlet="CRIT Rate",
            ),
            stats=(
                CharacterStat("Max HP", "34,000"),
                CharacterStat("CRIT Rate", "65.0%"),
                # Energy Recharge intentionally omitted -> er_current is None
            ),
        ),
        # Sucrose: fully built Ready member
        _char(
            10000043,
            level=90,
            ascension=6,
            talents=Talents(1, 6, 6),
            weapon_id=14511,  # A Thousand Floating Dreams (5* Catalyst)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                4000,
                "Viridescent Venerer",
                sands="Elemental Mastery",
                goblet="Elemental Mastery",
                circlet="Elemental Mastery",
            ),
            stats=(
                CharacterStat("Elemental Mastery", "820"),
                CharacterStat("Energy Recharge", "165.0%"),
            ),
        ),
        # Unviable 3/4 team members (mavuika-citlali-melt): missing Mavuika (On-Field DPS)
        _char(
            10000107,  # Citlali
            level=90,
            ascension=6,
            talents=Talents(1, 9, 8),
            weapon_id=14517,  # Starcaller's Watch (5* Catalyst)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                5000,
                "Scroll of the Hero of Cinder City",
                sands="Elemental Mastery",
                goblet="Elemental Mastery",
                circlet="Elemental Mastery",
            ),
            stats=(
                CharacterStat("Elemental Mastery", "910"),
                CharacterStat("Energy Recharge", "170.0%"),
            ),
        ),
        _char(
            10000103,  # Xilonen
            level=90,
            ascension=6,
            talents=Talents(1, 10, 8),
            weapon_id=11516,  # Peak Patrol Song (5* Sword)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                6000,
                "Scroll of the Hero of Cinder City",
                sands="DEF%",
                goblet="DEF%",
                circlet="Healing Bonus",
            ),
            stats=(
                CharacterStat("DEF", "3,200"),
                CharacterStat("Energy Recharge", "165.0%"),
            ),
        ),
        _char(
            10000032,  # Bennett
            level=90,
            ascension=6,
            talents=Talents(1, 6, 10),
            weapon_id=11401,  # Favonius Sword (4* Sword)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                7000,
                "Noblesse Oblige",
                sands="Energy Recharge",
                goblet="HP%",
                circlet="Healing Bonus",
            ),
            stats=(
                CharacterStat("Max HP", "26,000"),
                CharacterStat("Energy Recharge", "225.0%"),
            ),
        ),
        # Stop-point target_level=80 + Snezhnaya Heart of the Furnace check (D-16, D-13)
        _char(
            10000148,  # Alyosha
            level=80,
            ascension=6,
            talents=Talents(1, 9, 8),
            weapon_id=13407,  # Favonius Lance (4* Polearm)
            weapon_level=90,
            weapon_ascension=6,
            artifacts=_artifact_set(
                8000,
                "Heart of the Furnace",
                sands="Energy Recharge",
                goblet="ATK%",
                circlet="Healing Bonus",
            ),
            stats=(
                CharacterStat("ATK", "1,900"),
                CharacterStat("Energy Recharge", "185.0%"),
            ),
        ),
    )


def _validate_snapshot_in_typescript(snapshot: dict[str, Any]) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available for TypeScript validateSnapshotV1 check")

    script = (
        "import { readFileSync } from 'node:fs';"
        "import { validateSnapshotV1 } from './web/worker/validate.ts';"
        "const raw = JSON.parse(readFileSync(0, 'utf8'));"
        "const parsed = validateSnapshotV1(raw);"
        "if (parsed.schema_version !== 1) throw new Error('bad schema_version');"
    )
    proc = subprocess.run(
        [node, "--experimental-strip-types", "--input-type=module", "-e", script],
        input=json.dumps(snapshot),
        text=True,
        capture_output=True,
        cwd=ROOT,
        check=False,
    )
    assert proc.returncode == 0, f"validateSnapshotV1 failed:\n{proc.stderr}\n{proc.stdout}"


@pytest.mark.skipif(
    not AMBR_72F1_DIR.is_dir() or not META_JSON_PATH.is_file(),
    reason="Ambr 72f1 cache or local meta-n8n/output/meta.json not present",
)
def test_real_meta_ambr_and_artifact_domains_integrity() -> None:
    meta = load_meta_file(META_JSON_PATH)
    ambr_data = _read_cached(AMBR_72F1_DIR)
    domains = load_artifact_domains(ARTIFACT_DOMAINS_PATH)

    # D-01..D-04: Full semantic cross-check against Ambr 72f1 passes with zero issues
    assert validate_meta_semantics(meta, ambr_data) == ()

    # Explicitly confirm 0 missing slot characters and 0 weapon mismatches
    char_names = {
        _canonical_char_name(mc.name)
        for mc in meta.characters
        if not _parse_traveler_name(mc.name)[0]
    }
    has_traveler = any(_parse_traveler_name(mc.name)[0] for mc in meta.characters)
    missing_slots = [
        (team.key, slot.character)
        for team in meta.teams
        for slot in team.slots
        if not (
            has_traveler
            if _parse_traveler_name(slot.character)[0]
            else _canonical_char_name(slot.character) in char_names
        )
    ]
    assert missing_slots == []
    assert len({team.rank for team in meta.teams}) > 1

    # D-13: All post-Natlan artifact sets (15041-15048) match Ambr and resolve cleanly
    for set_id, set_name, expected_domain, expected_region in POST_NATLAN_EXPECTED:
        ambr_set = ambr_data.artifact_sets.get(set_id)
        assert ambr_set is not None, f"missing Ambr set {set_id}"
        assert ambr_set.name == set_name
        resolved = domains.find(set_name)
        assert resolved is not None, f"unmapped post-Natlan set {set_name}"
        assert (resolved.domain, resolved.region) == (expected_domain, expected_region)


def test_default_local_meta_fallback_without_env_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # D-06: Empty settings keep defaults None; load_meta_from_settings auto-loads repo meta.json
    settings = Settings.load({})
    assert settings.meta_file is None
    assert settings.meta_url is None

    fake_home = tmp_path / "repo"
    local_meta = fake_home / "meta-n8n" / "output" / "meta.json"
    local_meta.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "tests" / "fixtures" / "meta" / "meta_valid.json", local_meta)

    monkeypatch.setenv("GPLANNER_HOME", str(fake_home))
    result = _run(meta_client.load_meta_from_settings(settings, tmp_path / "cache"))
    assert result.source == "file"
    assert result.warnings == ()
    assert result.data is not None
    assert result.data.version == "5.3-2026w49"


@pytest.mark.skipif(
    not AMBR_72F1_DIR.is_dir() or not META_JSON_PATH.is_file(),
    reason="Ambr 72f1 cache or local meta-n8n/output/meta.json not present",
)
def test_integrated_end_to_end_remediation_flow() -> None:
    meta = load_meta_file(META_JSON_PATH)
    ambr_data = _read_cached(AMBR_72F1_DIR)
    artifact_domains = load_artifact_domains(ARTIFACT_DOMAINS_PATH)
    schedule = load_domain_schedule(DOMAIN_SCHEDULE_PATH)
    overrides = load_overrides(MATERIAL_OVERRIDES_PATH)
    clock = Clock(Settings.load({}))

    roster = _build_scrubbed_roster(ambr_data)

    # 1. recommend: team viability, missing ER, placeholder weapon, stop-point target_level
    rec_plan = recommend(roster, meta, ambr_data=ambr_data)
    by_char = {c.name: c for c in rec_plan.characters}

    def _slot_names(team: Any) -> set[str]:
        return {s.requested_character for s in team.slots}

    # D-07: Unviable 3/4 team missing On-Field DPS / required=True is in Teams, NOT auto-activated
    mavuika_candidates = [
        t for t in rec_plan.teams if {"Mavuika", "Citlali"}.issubset(_slot_names(t))
    ]
    assert mavuika_candidates
    mavuika_team = next(
        (t for t in mavuika_candidates if t.mode == "abyss"),
        mavuika_candidates[0],
    )
    assert mavuika_team.effective_owned == 3
    assert "Missing: Mavuika" in mavuika_team.notes
    assert mavuika_team.active is False
    assert mavuika_team.key not in rec_plan.active_team_keys

    # Complete 4/4 team IS auto-activated
    flins_team = next(
        t
        for t in rec_plan.teams
        if {"Flins", "Columbina", "Ineffa"}.issubset(_slot_names(t)) and t.active
    )
    assert flins_team.effective_owned == 4
    assert flins_team.active is True
    assert flins_team.key in rec_plan.active_team_keys

    # D-14: Columbina has er_current=None with meta er_target -> Needs Artifacts + "ER ?/<target>%"
    columbina_meta = next(c for c in meta.characters if c.name == "Columbina")
    expected_er = int(round(columbina_meta.stop_points.er_target))
    columbina = by_char["Columbina"]
    assert columbina.guaranteed_ready is True
    assert columbina.artifacts_ready is False
    assert columbina.build_status == "Needs Artifacts"
    assert f"ER ?/{expected_er}%" in columbina.build_check

    # D-15: Ineffa has Lv90 1* placeholder weapon -> never Ready
    ineffa = by_char["Ineffa"]
    assert ineffa.weapon_level_ready is False
    assert ineffa.guaranteed_ready is False
    assert ineffa.build_status == "Building"
    assert ineffa.building is True

    # Flins is Priority 1 Building with Lv70 5* weapon
    flins = by_char["Flins"]
    assert flins.build_status == "Building"
    assert flins.building is True
    assert flins.priority == 1
    assert ineffa.priority == 2

    # D-16: Alyosha honors stop_points.target_level (clamped upward from Lv80)
    alyosha_meta = next(c for c in meta.characters if c.name == "Alyosha")
    alyosha = by_char["Alyosha"]
    assert alyosha.target_level == max(alyosha_meta.stop_points.target_level, 80)
    if alyosha_meta.stop_points.target_level <= 80:
        assert alyosha.build_status == "Ready"
    else:
        assert alyosha.build_status != "Ready"

    # 2. FakeNotion sync: Roster -> Recommend -> read_build_targets -> cost_request
    fake = FakeNotion(honor_synced_name=True)
    env: dict[str, str] = {"NOTION_TOKEN": "fake", "NOTION_PARENT_PAGE_ID": "parent"}
    _run(init_workspace(fake, Settings.load(env), env.update))
    chars_ds = env[CHARACTERS.env_key]
    teams_ds = env[TEAMS.env_key]
    mats_ds = env[MATERIALS.env_key]
    needs_ds = env[NEEDS.env_key]

    synced_at = clock.now_utc(SUNDAY_NOW).isoformat(timespec="seconds")
    roster_plan = plan_roster(roster, [], synced_at, ambr_data=ambr_data)
    _run(apply_plan(fake, chars_ds, roster_plan, sleep=_no_sleep))

    char_pages = _run(fetch_all(fake, chars_ds, "Characters"))
    team_pages = _run(fetch_all(fake, teams_ds, "Teams"))
    char_pages_by_id, _, _ = read_character_overrides(char_pages)
    _ = read_team_overrides(team_pages)

    char_rec_plan = plan_character_recommendations(rec_plan.characters, char_pages, synced_at)
    teams_plan = plan_teams(rec_plan.teams, team_pages, char_pages_by_id)
    _run(apply_recommendations(fake, teams_ds, char_rec_plan, teams_plan, sleep=_no_sleep))

    fresh_char_pages = _run(fetch_all(fake, chars_ds, "Characters"))

    # read_build_targets works both with roster and via Notion "Weapon" text + AmbrData
    targets_with_roster, target_warnings = read_build_targets(
        fresh_char_pages, ambr_data=ambr_data, roster=roster
    )
    assert target_warnings == []
    targets_from_text, _ = read_build_targets(fresh_char_pages, ambr_data=ambr_data, roster=())
    by_target_name = {t.name: t for t in targets_with_roster}
    by_text_name = {t.name: t for t in targets_from_text}

    # D-10: Real 5* weapon produces weapon upgrade CostRequest; 1* placeholder skips with note
    flins_plan = cost_request(by_target_name["Flins"])
    assert flins_plan.warnings == ()
    assert flins_plan.request.has_weapon is True
    assert (
        flins_plan.request.weapon_id,
        flins_plan.request.weapon_level_current,
        flins_plan.request.weapon_level_target,
    ) == (13516, 70, 90)
    assert cost_request(by_text_name["Flins"]).request == flins_plan.request

    ineffa_plan = cost_request(by_target_name["Ineffa"])
    assert ineffa_plan.request.has_weapon is False
    assert len(ineffa_plan.notes) == 1
    assert "placeholder" in ineffa_plan.notes[0]
    assert "Beginner's Protector" in ineffa_plan.notes[0]

    # D-11: HoyolabClient.fetch_cost forwards weapon payload into genshin.py Calculator
    calc_api = _MockCalculatorApi(
        {
            "avatar_consume": [
                {
                    "id": 104350,
                    "name": "Teachings of Kindling",
                    "icon": "https://example.invalid/book.png",
                    "level": 2,
                    "num": 12,
                    "lack_num": 12,
                    "wiki_url": "",
                }
            ],
            "weapon_consume": [
                {
                    "id": 112007,
                    "name": "Ominous Mask",
                    "icon": "https://example.invalid/mask.png",
                    "level": 3,
                    "num": 15,
                    "lack_num": 15,
                    "wiki_url": "",
                }
            ],
            "skills_consume": [],
            "reliquary_consume": [],
        }
    )
    client = HoyolabClient(calc_api, uid=12345, sleep=_no_sleep)
    fetched_costs = _run(client.fetch_cost(flins_plan.request))
    assert calc_api.payloads[0]["weapon"] == {"id": 13516, "level_current": 70, "level_target": 90}
    assert any(c.item_id == 112007 and c.quantity == 15 for c in fetched_costs)

    # D-12: Batch item count mismatch raises HoyolabError cleanly
    with pytest.raises(HoyolabError, match="expected 2 item\\(s\\), got 1"):
        parse_batch_result(
            {"items": [{}], "overall_material_consume": {}},
            [flins_plan.request, ineffa_plan.request],
        )

    # 3. classify: D-17 (MT_MONSTER 112xxx vs 113xxx) & D-18 (Kindling ambr_domain.days)
    batch_sources = {
        112007: BatchMaterialSource(
            112007,
            "MT_MONSTER",
            monster_name="Hilichurls",
            monster_icon="https://example.invalid/mitachurl.png",
        ),
        113066: BatchMaterialSource(
            113066,
            "MT_MONSTER",
            monster_name="Secret Source Automaton: Configuration Device",
            monster_icon="https://example.invalid/boss.png",
        ),
        104350: BatchMaterialSource(
            104350,
            "MT_DUNGEON",
            domain_name="Blazing Ruins",
            drop_days=DAYS,  # inflated 7-day report from HoYoLAB
        ),
    }

    flins_costs = (
        MaterialCost(112007, "Ominous Mask", 15, icon="https://example.invalid/mask.png"),
        MaterialCost(
            113066, "Gold-Inscribed Secret Source Core", 8, icon="https://example.invalid/core.png"
        ),
        MaterialCost(104350, "Teachings of Kindling", 20, icon="https://example.invalid/book.png"),
        MaterialCost(202, "Mora", 240_000, icon="https://example.invalid/mora.png"),
    )
    ineffa_costs = (
        MaterialCost(104301, "Teachings of Freedom", 60, icon="https://example.invalid/free.png"),
    )

    classified = classify_all(
        [*flins_costs, *ineffa_costs],
        schedule,
        None,
        overrides,
        batch_sources=batch_sources,
        ambr_data=ambr_data,
        owned_by_item={112007: 0, 113066: 0, 104350: 0, 104301: 0, 202: 0},
    )

    assert classified[112007].type == "Common enemy drop"
    assert classified[112007].resin_cost == 0
    assert classified[113066].type == "Boss drop"
    assert classified[113066].resin_cost == 40
    assert classified[104350].type == "Talent book"
    assert classified[104350].farm_days == ("Tue", "Fri", "Sun")
    assert classified[104350].resin_cost == 20

    # Sync Materials & Needs to FakeNotion
    m_plan = plan_materials(classified.values(), _run(fetch_all(fake, mats_ds, "Materials")))
    desired_needs = {
        by_target_name["Flins"].page_id: [
            NeedRow(
                by_target_name["Flins"].page_id,
                "Flins",
                c.item_id,
                c.name,
                c.quantity,
            )
            for c in flins_costs
        ],
        by_target_name["Ineffa"].page_id: [
            NeedRow(
                by_target_name["Ineffa"].page_id,
                "Ineffa",
                c.item_id,
                c.name,
                c.quantity,
            )
            for c in ineffa_costs
        ],
    }
    mat_pages_before = _run(fetch_all(fake, mats_ds, "Materials"))
    n_plan = plan_needs(
        desired_needs,
        (),
        _run(fetch_all(fake, needs_ds, "Needs")),
        material_items(mat_pages_before),
    )
    _run(apply_needs_plan(fake, mats_ds, needs_ds, m_plan, n_plan, sleep=_no_sleep))

    fresh_mat_pages = _run(fetch_all(fake, mats_ds, "Materials"))
    fresh_need_pages = _run(fetch_all(fake, needs_ds, "Needs"))
    fresh_team_pages = _run(fetch_all(fake, teams_ds, "Teams"))

    farm_chars, raw_farm_mats, farm_needs = read_farm(
        fresh_char_pages, fresh_mat_pages, fresh_need_pages
    )
    farm_teams = read_teams(fresh_team_pages)

    # Populate formula Short by values (Notion computes Short by = max(0, Needed - Owned))
    short_by_mat_page: dict[str, int] = {}
    for need in farm_needs:
        short_by_mat_page[need.material_page] = (
            short_by_mat_page.get(need.material_page, 0) + need.quantity
        )
    farm_mats = tuple(
        dataclasses.replace(m, short_by=short_by_mat_page.get(m.page_id, 0)) for m in raw_farm_mats
    )

    # 4. Resin fairness (D-19) on Sunday & Monday + Artifact domains (D-13)
    notes_sunday = DailyNotes(
        current_resin=160,
        max_resin=200,
        resin_full_in_seconds=19200,
        completed_commissions=2,
        max_commissions=4,
        commission_reward_claimed=False,
        weekly_discounts_left=2,
        max_weekly_discounts=3,
        expeditions_finished=1,
        expeditions_out=4,
        max_expeditions=5,
        realm_currency=1400,
        max_realm_currency=2400,
        transformer_ready_in_seconds=0,
    )

    # Create a dedicated fairness check where P1 (Flins) and P2 (Ineffa) use distinct domains
    # so we verify P1 is never starved by P2's large Tier 2/3 backlog on Sunday & Monday.
    p1 = FarmCharacter("p1-flins", "Flins", priority=1, building=True)
    p2 = FarmCharacter("p2-ineffa", "Ineffa", priority=2, building=True)
    p1_boss = FarmMaterial(
        "m-p1-boss",
        "Gold-Inscribed Secret Source Core",
        "Boss drop",
        source="Secret Source Automaton: Configuration Device",
        farm_days=DAYS,
        short_by=10,
        resin_cost=40,
    )
    p1_mora = FarmMaterial(
        "m-p1-mora",
        "Mora",
        "Mora",
        source="Ley Line Outcrop (Blossom of Wealth)",
        farm_days=DAYS,
        short_by=240_000,
        resin_cost=20,
    )
    p2_book = FarmMaterial(
        "m-p2-book",
        "Teachings of Kindling",
        "Talent book",
        source="Blazing Ruins",
        region="Natlan",
        farm_days=("Tue", "Fri", "Sun"),
        short_by=120,
        item_id=104350,
        resin_cost=20,
    )
    p1_weekly = FarmMaterial(
        "m-p1-weekly",
        "Puppet Strings",
        "Weekly boss drop",
        source="Everlasting Lord of Arcane Wisdom",
        farm_days=DAYS,
        short_by=2,
        resin_cost=60,
    )
    fair_chars = (p1, p2)
    fair_mats = (p1_boss, p1_mora, p2_book, p1_weekly)
    fair_needs = (
        FarmNeed("p1-flins", "m-p1-boss", 10),
        FarmNeed("p1-flins", "m-p1-mora", 240_000),
        FarmNeed("p1-flins", "m-p1-weekly", 2),
        FarmNeed("p2-ineffa", "m-p2-book", 120),
    )

    sunday_fair_plan = plan_resin_budget(
        clock,
        SUNDAY_NOW,
        notes=notes_sunday,
        materials=fair_mats,
        characters=fair_chars,
        needs=fair_needs,
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    p1_sunday_resin = sum(s.total_resin for s in sunday_fair_plan.steps if "Flins" in s.characters)
    assert p1_sunday_resin >= FAIR_PASS1_CHAR_RESIN_CAP

    monday_fair_plan = plan_resin_budget(
        clock,
        MONDAY_NOW,
        notes=notes_sunday,
        materials=fair_mats,
        characters=fair_chars,
        needs=fair_needs,
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    assert any(s.tier == 1 and s.category == "weekly_boss" for s in monday_fair_plan.steps)
    p1_monday_non_weekly = sum(
        s.total_resin for s in monday_fair_plan.steps if s.tier > 1 and "Flins" in s.characters
    )
    assert p1_monday_non_weekly >= FAIR_PASS1_CHAR_RESIN_CAP

    # D-13: Nod-Krai & Snezhnaya artifact domain resolution + unmapped set warning (no fake domain)
    nod_krai_art_plan = plan_resin_budget(
        clock,
        SUNDAY_NOW,
        notes=notes_sunday,
        materials=(),
        characters=(
            FarmCharacter(
                "c-columbina",
                "Columbina",
                priority=3,
                building=False,
                build_status="Needs Artifacts",
                recommended_set="4pc Silken Moon's Serenade",
            ),
        ),
        needs=(),
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    assert nod_krai_art_plan.steps[0].source == "Frostladen Machinery"
    assert nod_krai_art_plan.steps[0].region == "Nod-Krai"
    assert nod_krai_art_plan.steps[0].icon is not None

    snezhnaya_art_plan = plan_resin_budget(
        clock,
        SUNDAY_NOW,
        notes=notes_sunday,
        materials=(),
        characters=(
            FarmCharacter(
                "c-odette",
                "Odette",
                priority=4,
                building=False,
                build_status="Needs Artifacts",
                recommended_set="4pc Heart of the Furnace",
            ),
        ),
        needs=(),
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    assert snezhnaya_art_plan.steps[0].source == "Inverted Glacier"
    assert snezhnaya_art_plan.steps[0].region == "Snezhnaya"
    assert snezhnaya_art_plan.steps[0].icon is not None

    unknown_set_plan = plan_resin_budget(
        clock,
        SUNDAY_NOW,
        notes=notes_sunday,
        materials=(),
        characters=(
            FarmCharacter(
                "c-unknown",
                "Fixture Tester",
                priority=1,
                building=False,
                build_status="Needs Artifacts",
                recommended_set="2pc Night of the Sky's Unveiling / 2pc Unmapped Future Set",
            ),
        ),
        needs=(),
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    assert unknown_set_plan.steps[0].source == "Frostladen Machinery"
    assert all("Unmapped Future Set Domain" not in s.source for s in unknown_set_plan.steps)
    assert any(
        "Unmapped artifact set 'Unmapped Future Set'" in note for note in unknown_set_plan.notes
    )

    # Full daily build using real synced Notion state
    daily_page = build_daily(
        clock,
        SUNDAY_NOW,
        notes=notes_sunday,
        materials=farm_mats,
        characters=farm_chars,
        needs=farm_needs,
        teams=farm_teams,
        artifact_domains=artifact_domains,
        ambr_data=ambr_data,
    )
    assert any(
        t.material.item_id == 112007 and t.material.type == "Common enemy drop"
        for t in daily_page.resin_plan.overworld_tasks
    )
    assert any(
        s.tier == 2 and s.category == "talent_book" and s.source == "Blazing Ruins"
        for s in daily_page.resin_plan.steps
    )
    assert any(
        s.tier == 3 and s.category == "boss" and s.resin_per_run == 40
        for s in daily_page.resin_plan.steps
    )

    # 5. D-09: build_character_card renders all 5 DESIGN.md section 6.1 sections with icons
    flins_snap = next(c for c in roster if c.hoyo_id == 10000120)
    flins_meta = meta.character("Flins")
    assert flins_meta is not None
    card_blocks = build_character_card(
        flins_snap,
        target_level=flins.target_level,
        target_talents=flins.target_talents,
        meta_char=flins_meta,
        valid_weapons=flins.valid_weapons,
        build_check=flins.build_check,
        ambr_data=ambr_data,
        artifact_domains=artifact_domains,
    )
    headings = [b.text for b in card_blocks if b.kind == "heading_2"]
    assert headings[0].startswith("Flins — Lv 80")
    assert headings[1:] == ["Weapon", "Talents", "Artifacts & Stats"]
    images = [b for b in card_blocks if b.kind == "image"]
    assert len(images) == 4  # 1 portrait + 3 talent icons
    callouts = [b for b in card_blocks if b.kind == "callout"]
    assert any(
        c.text.startswith("Bloodsoaked Ruins —") and c.icon == flins_snap.weapon.icon
        for c in callouts
    )
    assert any(c.text.startswith("Recommended Weapon —") and c.icon for c in callouts)
    assert any(c.text.startswith("Set — 4pc Night of the Sky's Unveiling") for c in callouts)
    assert any(
        c.text.startswith("Farm Domain — Frostladen Machinery (Nod-Krai)") and c.icon
        for c in callouts
    )
    paragraphs = [b.text for b in card_blocks if b.kind == "paragraph"]
    assert any(p.startswith("Priority: ") for p in paragraphs)
    assert any(p.startswith("Base: Normal 6 / Skill 7 / Burst 7 · Targets:") for p in paragraphs)
    assert any(p.startswith("Target Build — ") for p in paragraphs)
    assert any(p.startswith("Build Check — ") for p in paragraphs)
    assert card_blocks[-1].kind == "divider"

    # 6. build_snapshot -> Python validate_snapshot_payload + TypeScript validateSnapshotV1
    snapshot = build_snapshot(
        clock,
        SUNDAY_NOW,
        local_tz="America/New_York",
        notes=notes_sunday,
        page=daily_page,
        resin_plan=daily_page.resin_plan,
        characters=farm_chars,
        materials=farm_mats,
        teams=farm_teams,
        roster=roster,
        recommendations=rec_plan,
        meta=meta,
        warnings=daily_page.warnings,
    )

    raw_json = json.dumps(snapshot)
    assert re.findall(r"\b\d{9,10}\b", raw_json) == []
    assert (
        re.findall(
            r"(ltoken|ltuid|ltmid|cookie_token|secret_|ntn_|ghp_|sk-|Bearer )",
            raw_json,
            re.IGNORECASE,
        )
        == []
    )
    assert validate_snapshot_payload(snapshot) is snapshot
    _validate_snapshot_in_typescript(snapshot)
