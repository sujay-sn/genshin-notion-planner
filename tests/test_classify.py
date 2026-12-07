"""Material classification (DESIGN.md section 5). No network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gplanner.ambr.client import parse_ambr_data
from gplanner.hoyolab.map import parse_map_data
from gplanner.models import UNCLASSIFIED, BatchMaterialSource, MaterialCost
from gplanner.planner.classify import (
    DAYS,
    ArtifactDomainMap,
    DataFileError,
    DomainSchedule,
    Overrides,
    classify,
    classify_all,
    load_artifact_domains,
    load_domain_schedule,
    load_overrides,
    map_hint,
    parse_artifact_domains,
    parse_domain_schedule,
    parse_overrides,
)

ROOT = Path(__file__).parent.parent
MAP = Path(__file__).parent / "fixtures" / "map"


def map_data():
    raw = {
        name: json.loads((MAP / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("label_tree", "game_item", "areas")
    }
    return parse_map_data("f" * 32, raw)


SCHEDULE = parse_domain_schedule(
    {
        "talent_books": [
            {
                "family": "Freedom",
                "region": "Mondstadt",
                "domain": "Forsaken Rift",
                "days": ["Mon", "Thu"],
            }
        ],
        "weapon_materials": [
            {
                "family": "Fixture Tiles",
                "region": "Mondstadt",
                "domain": "Cecilia Garden",
                "days": ["Wed", "Sat"],
                "names": ["Fixture Tile I", "Fixture Tile II"],
            }
        ],
    }
)
OVERRIDES = parse_overrides(
    {
        "overrides": [
            {
                "names": ["Mora"],
                "type": "Mora",
                "source": "Ley Line",
                "farm_days": ["Mon"],
                "resin_cost": 20,
            },
            # Also listed in the schedule and the map: those win.
            {"names": ["Guide to Freedom", "Glaze Lily"], "type": "Wrong"},
        ]
    }
)


def cost(item_id: int, name: str, quantity: int = 1) -> MaterialCost:
    return MaterialCost(item_id, name, quantity)


def test_talent_book_tiers_come_from_the_schedule() -> None:
    for name in ("Teachings of Freedom", "guide to  freedom", "Philosophies of Freedom"):
        material = classify(cost(90000001, name), SCHEDULE, map_data(), OVERRIDES)
        assert material.type == "Talent book"
        assert material.source == "Forsaken Rift"
        assert material.region == "Mondstadt"
        assert material.farm_days == ("Mon", "Thu", "Sun")
        assert material.resin_cost == 20


def test_weapon_material_names_are_listed() -> None:
    material = classify(cost(90000002, "Fixture Tile II"), SCHEDULE, None, Overrides())
    assert material.type == "Weapon material"
    assert material.farm_days == ("Wed", "Sat", "Sun")


def test_local_specialty_comes_from_the_map_by_item_id() -> None:
    material = classify(cost(100030, "Glaze Lily"), SCHEDULE, map_data(), OVERRIDES)
    assert material.type == "Local specialty"
    assert material.source == "Map: Glaze Lily"
    assert material.region == "Liyue"
    assert material.farm_days == DAYS
    assert material.spawn_points == 50
    assert material.map_link and "share_type=path" in material.map_link


def test_without_map_data_a_specialty_falls_through() -> None:
    material = classify(cost(100030, "Glaze Lily"), SCHEDULE, None, OVERRIDES)
    assert material.type == "Wrong"  # the override is next in line


def test_override_then_unclassified() -> None:
    mora = classify(cost(202, "Mora"), SCHEDULE, map_data(), OVERRIDES)
    assert (mora.type, mora.source, mora.resin_cost) == ("Mora", "Ley Line", 20)
    assert mora.farm_days == ("Mon", "Sun")

    slime = classify(cost(90000003, "Fixture Condensate"), SCHEDULE, map_data(), OVERRIDES)
    assert slime.type == UNCLASSIFIED
    assert not slime.classified
    assert slime.farm_days == ()


def test_classify_all_keeps_one_per_item() -> None:
    costs = [cost(202, "Mora", 10), cost(202, "Mora", 5), cost(100030, "Glaze Lily")]
    materials = classify_all(costs, SCHEDULE, map_data(), OVERRIDES)
    assert sorted(materials) == [202, 100030]


def test_map_hint_lists_the_characters_enemy_categories() -> None:
    hint = map_hint(map_data(), [10000126])
    assert hint == "Fatui Oprichniki, Lord of the Hidden Depths: Whisperer of Nightmares"
    assert map_hint(None, [10000126]) == ""
    assert map_hint(map_data(), [1]) == ""


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (
            {"talent_books": [{"family": "X", "region": "R", "domain": "D", "days": ["Monday"]}]},
            "unknown days",
        ),
        (
            {"talent_books": [{"family": "X", "region": "R", "domain": "D", "days": []}]},
            "non-empty list",
        ),
        ({"talent_books": [{"family": "X", "domain": "D", "days": ["Mon"]}]}, "region"),
        (
            {
                "talent_books": [
                    {"family": "X", "region": "R", "domain": "D", "days": ["Mon"]},
                    {"family": "X", "region": "R", "domain": "D", "days": ["Tue"]},
                ]
            },
            "also in",
        ),
        (
            {"weapon_materials": [{"family": "X", "region": "R", "domain": "D", "days": ["Mon"]}]},
            "names",
        ),
    ],
)
def test_schedule_errors_name_the_entry(raw: dict, message: str) -> None:
    with pytest.raises(DataFileError, match=message):
        parse_domain_schedule(raw)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"overrides": [{"names": [], "type": "T"}]}, "names"),
        ({"overrides": [{"names": ["A"]}]}, "type"),
        ({"overrides": [{"names": ["A"], "type": "T", "resin_cost": -1}]}, "resin_cost"),
        ({"overrides": [{"names": ["A"], "type": "T"}, {"names": ["a"], "type": "U"}]}, "also in"),
    ],
)
def test_override_errors_name_the_entry(raw: dict, message: str) -> None:
    with pytest.raises(DataFileError, match=message):
        parse_overrides(raw)


def test_repo_data_files_load() -> None:
    schedule = load_domain_schedule(ROOT / "data" / "domain_schedule.yaml")
    overrides = load_overrides(ROOT / "data" / "material_overrides.yaml")
    assert isinstance(schedule, DomainSchedule) and schedule.families
    assert all("Sun" in family.days for family in schedule.families)
    assert overrides.find("Hero's Wit") is not None


def test_bad_yaml_is_a_data_file_error(tmp_path: Path) -> None:
    path = tmp_path / "domain_schedule.yaml"
    path.write_text("talent_books: [unclosed", encoding="utf-8")
    with pytest.raises(DataFileError, match="domain_schedule.yaml"):
        load_domain_schedule(path)


# batch_compute + Project Amber classification (M6)


def ambr_data():
    ambr_dir = Path(__file__).parent / "fixtures" / "ambr"
    raw = {
        name: json.loads((ambr_dir / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("avatar", "weapon", "reliquary", "daily_dungeon", "namecard")
    }
    return parse_ambr_data("72f1", raw)


def test_classify_uses_batch_sources_and_ambr_for_newer_regions() -> None:
    sources = {
        90200001: BatchMaterialSource(
            90200001, "MT_DUNGEON", domain_name="Blazing Ruins", drop_days=("Mon", "Thu")
        ),
        90100002: BatchMaterialSource(
            90100002,
            "MT_MONSTER",
            monster_name="Fixture Hypostasis",
            monster_icon="https://example.invalid/hypostasis.png",
        ),
        90100004: BatchMaterialSource(
            90100004, "MT_MONSTER", monster_name="Fixture Fungus", monster_icon=""
        ),
        90100006: BatchMaterialSource(
            90100006,
            "MT_WEEKLY_DUNGEON",
            monster_name="Fixture Weekly Boss",
            monster_icon="https://example.invalid/weekly.png",
        ),
        90100099: BatchMaterialSource(
            90100099,
            "MT_WORLD",
            map_url="https://act.hoyolab.com/ys/app/interactive-map/index.html?lang=en-us#/map/2?share_id=x",
        ),
    }
    ambr = ambr_data()
    owned = {90200001: 12, 90100002: 8}

    natlan_book = classify(
        MaterialCost(90200001, "Teachings of Contention", 9, icon="https://example.invalid/b.png"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
        ambr_data=ambr,
        owned_by_item=owned,
    )
    assert (natlan_book.type, natlan_book.source, natlan_book.region) == (
        "Talent book",
        "Blazing Ruins",
        "Natlan",
    )
    assert natlan_book.farm_days == ("Mon", "Thu", "Sun")
    assert natlan_book.owned == 12
    assert natlan_book.icon == "https://example.invalid/b.png"

    boss = classify(
        cost(90100002, "Fixture Boss Core"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
        owned_by_item=owned,
    )
    assert (boss.type, boss.source, boss.resin_cost, boss.owned) == (
        "Boss drop",
        "Fixture Hypostasis",
        40,
        8,
    )

    enemy = classify(
        cost(90100004, "Fixture Pollen"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
    )
    assert (enemy.type, enemy.source, enemy.resin_cost) == (
        "Common enemy drop",
        "Fixture Fungus",
        0,
    )

    weekly = classify(
        cost(90100006, "Fixture Puppet String"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
    )
    assert (weekly.type, weekly.source, weekly.resin_cost) == (
        "Weekly boss drop",
        "Fixture Weekly Boss",
        60,
    )

    nod_krai_weapon = classify(
        cost(90300001, "Nod-Krai Weapon Mat"),
        DomainSchedule(()),
        None,
        Overrides(),
        ambr_data=ambr,
    )
    assert (nod_krai_weapon.type, nod_krai_weapon.source, nod_krai_weapon.region) == (
        "Weapon material",
        "Lunar Spire",
        "Nod-Krai",
    )
    assert nod_krai_weapon.farm_days == ("Mon", "Sun")

    # YAML override still wins over batch_sources when present.
    mora = classify(
        cost(202, "Mora"),
        SCHEDULE,
        map_data(),
        OVERRIDES,
        batch_sources={202: BatchMaterialSource(202, "MT_SPECIAL")},
    )
    assert (mora.type, mora.source) == ("Mora", "Ley Line")


# Artifact domains (M10)


def test_repo_artifact_domains_load_and_resolve_meta_fixture_sets() -> None:
    domains = load_artifact_domains(ROOT / "data" / "artifact_domains.yaml")
    assert isinstance(domains, ArtifactDomainMap)
    assert len(domains.domains) >= 18

    # Normalization: case and whitespace insensitive, empty returns None.
    emblem = domains.find("  emblem of  severed fate ")
    assert emblem is not None
    assert (emblem.domain, emblem.region) == ("Momiji-Dyed Court", "Inazuma")
    assert domains.find("") is None
    assert domains.find("   ") is None
    assert domains.find("Unknown Future Set") is None

    # Boss/strongbox-only sets are intentionally omitted so 2pc+2pc combos resolve cleanly.
    assert domains.find("Wanderer's Troupe") is None
    assert domains.find("Gladiator's Finale") is None

    # Every non-strongbox set in tests/fixtures/meta/meta_valid.json resolves to its domain.
    meta_path = Path(__file__).parent / "fixtures" / "meta" / "meta_valid.json"
    meta_raw = json.loads(meta_path.read_text(encoding="utf-8"))
    strongbox_only = {"Wanderer's Troupe", "Gladiator's Finale"}
    resolved_domains: dict[str, str] = {}
    for char in meta_raw["characters"]:
        for rec in char["recommended_sets"]:
            for piece in rec["pieces"]:
                set_name = piece["set_name"]
                match = domains.find(set_name)
                if set_name in strongbox_only:
                    assert match is None
                else:
                    assert match is not None, f"unmapped meta fixture set: {set_name}"
                    resolved_domains[set_name] = match.domain

    assert resolved_domains == {
        "Deepwood Memories": "Spire of Solitary Enlightenment",
        "Gilded Dreams": "Spire of Solitary Enlightenment",
        "Golden Troupe": "Denouement of Sin",
        "Emblem of Severed Fate": "Momiji-Dyed Court",
        "Flower of Paradise Lost": "City of Gold",
        "Marechaussee Hunter": "Denouement of Sin",
    }


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"domains": "bad"}, "domains must be a list"),
        ({"domains": ["bad"]}, "expected a mapping"),
        ({"domains": [{"sets": ["A"]}]}, "domain"),
        ({"domains": [{"domain": "D", "region": 123, "sets": ["A"]}]}, "region"),
        ({"domains": [{"domain": "D", "sets": []}]}, "sets"),
        ({"domains": [{"domain": "D", "sets": ["A", ""]}]}, "sets"),
        (
            {
                "domains": [
                    {"domain": "D1", "sets": ["Deepwood Memories"]},
                    {"domain": "D2", "sets": ["deepwood  memories"]},
                ]
            },
            "also in",
        ),
        (
            {"domains": [{"domain": "D1", "sets": ["Golden Troupe", "golden troupe"]}]},
            "also in",
        ),
    ],
)
def test_artifact_domain_errors_name_the_entry(raw: dict, message: str) -> None:
    with pytest.raises(DataFileError, match=message):
        parse_artifact_domains(raw)


def test_load_artifact_domains_missing_or_invalid_yaml_raises(tmp_path: Path) -> None:
    missing = tmp_path / "artifact_domains.yaml"
    with pytest.raises(DataFileError, match="artifact_domains.yaml"):
        load_artifact_domains(missing)

    bad = tmp_path / "artifact_domains.yaml"
    bad.write_text("domains: [unclosed", encoding="utf-8")
    with pytest.raises(DataFileError, match="artifact_domains.yaml"):
        load_artifact_domains(bad)


def test_mt_monster_distinguishes_common_and_boss_drops_by_item_id() -> None:
    # D-17: HoYoLAB attaches monster_icon to common/elite drops too; item ID prefix settles it.
    sources = {
        112007: BatchMaterialSource(
            112007,
            "MT_MONSTER",
            monster_name="Hilichurls",
            monster_icon="https://example.invalid/mitachurl.png",
        ),
        113040: BatchMaterialSource(
            113040,
            "MT_MONSTER",
            monster_name="Dendro Hypostasis",
            monster_icon="",
        ),
    }

    mask = classify(
        cost(112007, "Ominous Mask"), DomainSchedule(()), None, Overrides(), batch_sources=sources
    )
    assert (mask.type, mask.source, mask.resin_cost) == ("Common enemy drop", "Hilichurls", 0)

    creeper = classify(
        cost(113040, "Quelled Creeper"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
    )
    assert (creeper.type, creeper.source, creeper.resin_cost) == (
        "Boss drop",
        "Dendro Hypostasis",
        40,
    )


def test_mt_dungeon_prefers_ambr_days_over_inflated_batch_drop_days() -> None:
    # D-18: HoYoLAB batch_compute can report all 7 days; Ambr dailyDungeon is canonical.
    ambr = ambr_data()
    sources = {
        90200001: BatchMaterialSource(
            90200001,
            "MT_DUNGEON",
            domain_name="Blazing Ruins",
            drop_days=DAYS,
        ),
        90299999: BatchMaterialSource(
            90299999,
            "MT_DUNGEON",
            domain_name="Unknown Domain",
            drop_days=("Tue", "Fri"),
        ),
    }

    canonical = classify(
        cost(90200001, "Teachings of Contention"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
        ambr_data=ambr,
    )
    assert canonical.farm_days == ("Mon", "Thu", "Sun")

    fallback = classify(
        cost(90299999, "Teachings of Unknown"),
        DomainSchedule(()),
        None,
        Overrides(),
        batch_sources=sources,
        ambr_data=ambr,
    )
    assert fallback.farm_days == ("Tue", "Fri", "Sun")
