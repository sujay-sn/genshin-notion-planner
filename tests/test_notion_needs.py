"""Materials and Needs sync against the in-memory fake Notion. No network."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from fake_notion import FakeNotion
from gplanner.config import Settings
from gplanner.models import (
    AmbrData,
    AmbrWeapon,
    CharacterSnapshot,
    Material,
    MaterialCost,
    Talents,
    WeaponSnapshot,
)
from gplanner.notion.needs import (
    NeedRow,
    apply_needs_plan,
    fetch_all,
    material_items,
    plan_materials,
    plan_needs,
    read_build_targets,
)
from gplanner.notion.props import decode, encode, external_url
from gplanner.notion.schema import CHARACTERS, MATERIALS, NEEDS, init_workspace


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def no_sleep(seconds: float) -> None:
    return None


class Workspace:
    def __init__(self) -> None:
        self.fake = FakeNotion(honor_synced_name=True)
        env: dict[str, str] = {"NOTION_TOKEN": "fake", "NOTION_PARENT_PAGE_ID": "parent"}
        run(init_workspace(self.fake, Settings.load(env), env.update))
        self.characters = env[CHARACTERS.env_key]
        self.materials = env[MATERIALS.env_key]
        self.needs = env[NEEDS.env_key]

    def add_character(self, name: str, hoyo_id: int, **values: Any) -> str:
        """A Characters row as sync-roster and you would leave it."""
        row = {
            "Name": name,
            "HoYo ID": hoyo_id,
            "Element": "Pyro",
            "Level": 70,
            "Normal": 1,
            "Skill": 6,
            "Burst": 6,
            "Building": True,
            "Target level": 90,
            **values,
        }
        types = CHARACTERS.expected_types()
        created = run(
            self.fake.pages.create(
                parent={"type": "data_source_id", "data_source_id": self.characters},
                properties={k: encode(types[k], v) for k, v in row.items()},
            )
        )
        self.fake.calls.clear()
        return created["id"]

    def pages(self, ds_id: str) -> list[dict[str, Any]]:
        return run(fetch_all(self.fake, ds_id, "test"))

    def sync(
        self,
        costs: Mapping[str, Sequence[MaterialCost]],
        materials: Sequence[Material],
        failed: Sequence[str] = (),
    ):
        """What sync-needs does once the calculator and classification are done."""
        targets, _ = read_build_targets(self.pages(self.characters))
        material_pages = self.pages(self.materials)
        m_plan = plan_materials(materials, material_pages)
        desired = {
            t.page_id: [
                NeedRow(t.page_id, t.name, c.item_id, c.name, c.quantity) for c in costs[t.page_id]
            ]
            for t in targets
            if t.page_id in costs
        }
        n_plan = plan_needs(desired, failed, self.pages(self.needs), material_items(material_pages))
        run(apply_needs_plan(self.fake, self.materials, self.needs, m_plan, n_plan, sleep=no_sleep))
        return m_plan, n_plan

    def needs_table(self) -> dict[str, int]:
        return {
            decode(p["properties"]["Key"]): decode(p["properties"]["Quantity"])
            for p in self.pages(self.needs)
        }


MORA = Material(202, "Mora", "Mora", "Ley Line", None, ("Mon", "Sun"), 20)
LILY = Material(100030, "Glaze Lily", "Local specialty", "Map: Glaze Lily", "Liyue", (), 0, 50)
BOOK = Material(90000001, "Teachings of Freedom", "Talent book", "Forsaken Rift", "Mondstadt")


def costs(*pairs: tuple[Material, int]) -> list[MaterialCost]:
    return [MaterialCost(m.item_id, m.name, quantity) for m, quantity in pairs]


def test_read_build_targets_only_takes_usable_building_rows() -> None:
    ws = Workspace()
    ws.add_character("Fixture A", 90000001, Priority=1, **{"Target Skill": 9})
    ws.add_character("Not Building", 90000002, Building=False)
    ws.add_character("No Level", 90000003, Level=None)
    ws.add_character("Fractional", 90000004, **{"Target Burst": 8.5})

    targets, warnings = read_build_targets(ws.pages(ws.characters))
    by_name = {t.name: t for t in targets}
    assert sorted(by_name) == ["Fixture A", "Fractional"]
    a = by_name["Fixture A"]
    assert (a.hoyo_id, a.level, a.priority, a.target_level) == (90000001, 70, 1, 90)
    assert a.target_talents.skill == 9 and a.target_talents.normal is None
    assert by_name["Fractional"].target_talents.burst is None
    assert any("No Level: Building is ticked but HoYo ID or Level is blank" in w for w in warnings)
    assert any("Fractional: Target Burst 8.5 isn't a whole number" in w for w in warnings)


def test_first_sync_creates_materials_and_linked_needs_then_second_writes_nothing() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    m_plan, n_plan = ws.sync({a: costs((MORA, 1000), (LILY, 168))}, [MORA, LILY])
    assert [w.name for w in m_plan.creates] == ["Mora", "Glaze Lily"]
    assert ws.needs_table() == {"Fixture A: Mora": 1000, "Fixture A: Glaze Lily": 168}

    lily_page = next(
        p for p in ws.pages(ws.materials) if decode(p["properties"]["Name"]) == "Glaze Lily"
    )
    lily_need = next(
        p for p in ws.pages(ws.needs) if "Glaze Lily" in decode(p["properties"]["Key"])
    )
    assert decode(lily_need["properties"]["Material"]) == decode(
        {"type": "relation", "relation": [{"id": lily_page["id"]}]}
    )
    assert decode(lily_need["properties"]["Character"]) == (a.replace("-", ""),)
    assert decode(lily_page["properties"]["Farm days"]) == ()
    assert decode(lily_page["properties"]["Spawn points"]) == 50

    writes = len(ws.fake.writes())
    m_plan, n_plan = ws.sync({a: costs((MORA, 1000), (LILY, 168))}, [MORA, LILY])
    assert len(ws.fake.writes()) == writes
    assert (m_plan.unchanged, n_plan.unchanged) == (2, 2)


def test_payloads_never_hold_properties_you_own() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    ws.sync({a: costs((MORA, 1000))}, [MORA])
    page = ws.pages(ws.materials)[0]
    ws.fake.set_property(page["id"], "Owned", {"number": 400})

    ws.sync({a: costs((MORA, 1000))}, [dataclasses.replace(MORA, source="Ley Line Outcrop")])
    for method, payload in ws.fake.writes():
        if method.startswith("pages."):
            assert set(payload.get("properties", {})) <= MATERIALS.script_owned | NEEDS.script_owned
    assert decode(ws.pages(ws.materials)[0]["properties"]["Owned"]) == 400
    (update,) = [p for m, p in ws.fake.writes() if m == "pages.update"]
    assert set(update["properties"]) == {"Source"}


def test_changed_needs_update_and_dropped_ones_are_trashed() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    ws.sync({a: costs((MORA, 1000), (LILY, 168), (BOOK, 9))}, [MORA, LILY, BOOK])

    _, n_plan = ws.sync({a: costs((MORA, 500), (LILY, 168))}, [MORA, LILY])
    assert [u.key for u in n_plan.updates] == ["Fixture A: Mora"]
    assert [(r.key, r.reason) for r in n_plan.removals] == [
        ("Fixture A: Teachings of Freedom", "no longer needed")
    ]
    assert ws.needs_table() == {"Fixture A: Mora": 500, "Fixture A: Glaze Lily": 168}
    # The material row stays: you may have typed Owned there.
    assert len(ws.pages(ws.materials)) == 3


def test_characters_no_longer_building_lose_their_rows_but_failed_ones_keep_them() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    b = ws.add_character("Fixture B", 90000002)
    ws.sync({a: costs((MORA, 10)), b: costs((MORA, 20))}, [MORA])

    # B's calculator request failed this time: B's rows are left alone.
    _, n_plan = ws.sync({a: costs((MORA, 10))}, [MORA], failed=[b])
    assert n_plan.removals == ()
    assert ws.needs_table() == {"Fixture A: Mora": 10, "Fixture B: Mora": 20}

    # A is unticked: no longer read as building, so A's rows go.
    ws.fake.set_property(a, "Building", {"checkbox": False})
    _, n_plan = ws.sync({b: costs((MORA, 20))}, [MORA])
    assert [(r.key, r.reason) for r in n_plan.removals] == [
        ("Fixture A: Mora", "character not being built")
    ]
    assert ws.needs_table() == {"Fixture B: Mora": 20}


def test_character_at_target_has_no_rows() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    ws.sync({a: costs((MORA, 10))}, [MORA])
    ws.sync({a: []}, [])
    assert ws.needs_table() == {}


def test_duplicate_and_broken_needs_rows() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    ws.sync({a: costs((MORA, 10))}, [MORA])
    row = ws.pages(ws.needs)[0]["properties"]
    duplicate = {
        "Key": encode("title", "Fixture A: Mora"),
        "Character": {"relation": row["Character"]["relation"]},
        "Material": {"relation": row["Material"]["relation"]},
        "Quantity": encode("number", 10),
    }
    stray = {"Key": encode("title", "Stray row"), "Quantity": encode("number", 1)}
    empty: dict[str, Any] = {}
    for properties in (duplicate, stray, empty):
        parent = {"type": "data_source_id", "data_source_id": ws.needs}
        run(ws.fake.pages.create(parent=parent, properties=properties))

    _, n_plan = ws.sync({a: costs((MORA, 10))}, [MORA])
    assert [r.reason for r in n_plan.removals] == ["duplicate row"]
    assert any("'Stray row' links 0 characters and 0 materials" in w for w in n_plan.warnings)
    assert any(w.startswith("An empty Needs row") for w in n_plan.warnings)
    assert len(n_plan.warnings) == 2


def test_owned_is_synced_when_provided_and_preserved_when_none() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    ws.sync({a: costs((MORA, 1000))}, [dataclasses.replace(MORA, owned=450)])
    assert decode(ws.pages(ws.materials)[0]["properties"]["Owned"]) == 450

    writes = len(ws.fake.writes())
    ws.sync({a: costs((MORA, 1000))}, [MORA])
    assert decode(ws.pages(ws.materials)[0]["properties"]["Owned"]) == 450
    assert len(ws.fake.writes()) == writes

    ws.sync({a: costs((MORA, 1000))}, [dataclasses.replace(MORA, owned=600)])
    assert decode(ws.pages(ws.materials)[0]["properties"]["Owned"]) == 600


def test_material_icon_is_synced_and_idempotent() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    mora_icon = dataclasses.replace(MORA, icon="https://example.invalid/mora.png")
    ws.sync({a: costs((mora_icon, 1000))}, [mora_icon])
    assert external_url(ws.pages(ws.materials)[0].get("icon")) == "https://example.invalid/mora.png"

    writes = len(ws.fake.writes())
    ws.sync({a: costs((mora_icon, 1000))}, [mora_icon])
    assert len(ws.fake.writes()) == writes

    mora_new_icon = dataclasses.replace(MORA, icon="https://example.invalid/mora2.png")
    ws.sync({a: costs((mora_new_icon, 1000))}, [mora_new_icon])
    assert (
        external_url(ws.pages(ws.materials)[0].get("icon")) == "https://example.invalid/mora2.png"
    )


def test_read_build_targets_resolves_weapon_from_roster_and_ambr() -> None:
    ws = Workspace()
    ws.add_character("Roster Char", 90000001, Weapon="Some Old Sword Lv1 R1")
    ws.add_character("Ambr Char", 90000002, Weapon="  Exaiphanes   Blade Lv70 R1 ")
    ws.add_character("No Match", 90000003, Weapon="Unknown Blade Lv40 R1")
    ws.add_character("Bad Format", 90000004, Weapon="Just a name")

    roster = [
        CharacterSnapshot(
            hoyo_id=90000001,
            name="Roster Char",
            element="Pyro",
            weapon_type="Sword",
            rarity=5,
            level=70,
            ascension=4,
            ascension_ambiguous=True,
            constellation=0,
            talents=Talents(1, 6, 6),
            weapon=WeaponSnapshot(
                hoyo_id=14511,
                name="A Thousand Floating Dreams",
                rarity=5,
                level=60,
                ascension=3,
                refinement=1,
            ),
        )
    ]
    ambr = AmbrData(
        version="72f1",
        avatars={},
        weapons={
            390002: AmbrWeapon(
                390002, "Exaiphanes Blade", "Sword", 4, "https://example.invalid/t1.png"
            ),
            11521: AmbrWeapon(
                11521, "Exaiphanes Blade", "Sword", 5, "https://example.invalid/real.png"
            ),
            390003: AmbrWeapon(
                390003, "Exaiphanes Blade", "Sword", 4, "https://example.invalid/t2.png"
            ),
        },
        artifact_sets={},
        domains_by_item={},
    )

    targets, warnings = read_build_targets(ws.pages(ws.characters), ambr_data=ambr, roster=roster)
    assert warnings == []
    by_name = {t.name: t for t in targets}

    from_roster = by_name["Roster Char"]
    assert from_roster.weapon_name == "A Thousand Floating Dreams"
    assert from_roster.weapon_id == 14511
    assert from_roster.weapon_rarity == 5
    assert from_roster.weapon_level_current == 60
    assert from_roster.weapon_level_target == 90

    from_ambr = by_name["Ambr Char"]
    assert from_ambr.weapon_name == "Exaiphanes Blade"
    assert from_ambr.weapon_id == 11521
    assert from_ambr.weapon_rarity == 5
    assert from_ambr.weapon_level_current == 70
    assert from_ambr.weapon_level_target == 90

    for unresolved in ("No Match", "Bad Format"):
        t = by_name[unresolved]
        assert t.weapon_id is None
        assert t.weapon_level_target is None
