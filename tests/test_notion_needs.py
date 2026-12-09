"""Materials and Needs, written from the plan, against the in-memory fake Notion."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from fake_notion import FakeNotion
from gplanner.clock import Clock
from gplanner.config import Settings
from gplanner.models import Material, MaterialCost
from gplanner.notion.needs import (
    NeedRow,
    apply_needs_plan,
    fetch_all,
    material_items,
    plan_materials,
    plan_needs,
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
        self.names: dict[str, str] = {}

    def add_character(self, name: str, hoyo_id: int, **values: Any) -> str:
        """A Characters row as the roster sync leaves it."""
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
        self.names[created["id"]] = name
        return created["id"]

    def pages(self, ds_id: str) -> list[dict[str, Any]]:
        return run(fetch_all(self.fake, ds_id, "test"))

    def sync(
        self,
        costs: Mapping[str, Sequence[MaterialCost]],
        materials: Sequence[Material],
        failed: Sequence[str] = (),
        collected: Mapping[int, str] | None = None,
    ):
        """What the Notion copy does with the run's costs and classified materials.

        ``costs`` holds the characters being built, by page ID.
        """
        material_pages = self.pages(self.materials)
        m_plan = plan_materials(
            materials, material_pages, collected=collected, clock=Clock(Settings())
        )
        desired = {
            page_id: [
                NeedRow(page_id, self.names[page_id], c.item_id, c.name, c.quantity) for c in rows
            ]
            for page_id, rows in costs.items()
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


def test_notion_is_a_copy_so_an_edit_there_is_overwritten() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    owned = dataclasses.replace(MORA, owned=400)
    ws.sync({a: costs((MORA, 1000))}, [owned])
    page = ws.pages(ws.materials)[0]
    ws.fake.set_property(page["id"], "Owned", {"number": 7})

    ws.sync({a: costs((MORA, 1000))}, [dataclasses.replace(owned, source="Ley Line Outcrop")])
    for method, payload in ws.fake.writes():
        if method.startswith("pages."):
            assert set(payload.get("properties", {})) <= MATERIALS.script_owned | NEEDS.script_owned
    assert decode(ws.pages(ws.materials)[0]["properties"]["Owned"]) == 400
    (update,) = [p for m, p in ws.fake.writes() if m == "pages.update"]
    assert set(update["properties"]) == {"Source", "Owned"}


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
    # The material row stays, with nothing linked to it.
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

    # A isn't being built any more, so A's rows go.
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


def test_owned_and_last_collected_follow_the_plan() -> None:
    ws = Workspace()
    a = ws.add_character("Fixture A", 90000001)
    gathered = {LILY.item_id: "2026-12-08T12:00:00.000Z"}
    ws.sync({a: costs((LILY, 168))}, [dataclasses.replace(LILY, owned=450)], collected=gathered)
    page = ws.pages(ws.materials)[0]["properties"]
    assert decode(page["Owned"]) == 450
    assert decode(page["Last collected"]) == "2026-12-08T12:00:00.000Z"

    # The same instant written another way counts as unchanged.
    writes = len(ws.fake.writes())
    same = {LILY.item_id: "2026-12-08T07:00:00-05:00"}
    ws.sync({a: costs((LILY, 168))}, [dataclasses.replace(LILY, owned=450)], collected=same)
    assert len(ws.fake.writes()) == writes

    # Unknown owned and no collection: both are cleared, as in the plan.
    ws.sync({a: costs((LILY, 168))}, [LILY])
    page = ws.pages(ws.materials)[0]["properties"]
    assert decode(page["Owned"]) is None
    assert decode(page["Last collected"]) is None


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
