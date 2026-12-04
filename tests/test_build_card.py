"""Character Build Card planner and Notion sync. No network."""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from fake_notion import FakeNotion
from gplanner.models import (
    ArtifactSnapshot,
    ArtifactStat,
    CharacterSnapshot,
    CharacterStat,
    Talents,
    TalentTargets,
    WeaponSnapshot,
)
from gplanner.notion.build_card import apply_build_cards, plan_build_card
from gplanner.notion.daily import fetch_blocks
from gplanner.notion.props import encode
from gplanner.notion.schema import CHARACTERS
from gplanner.planner.build_card import build_character_card


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def no_sleep(seconds: float) -> None:
    return None


def sample_character(**overrides: Any) -> CharacterSnapshot:
    base = CharacterSnapshot(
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
            14511,
            "A Thousand Floating Dreams",
            5,
            90,
            6,
            1,
            icon="https://example.invalid/weapon.png",
        ),
        icon="https://example.invalid/avatar.png",
        display_image="https://example.invalid/display.png",
        talent_icons=(
            "https://example.invalid/t1.png",
            "https://example.invalid/t2.png",
            "https://example.invalid/t3.png",
        ),
        artifacts=(
            ArtifactSnapshot(
                1,
                "Flower",
                "Flower of Life",
                "Deepwood Memories",
                5,
                20,
                ArtifactStat("HP", "4,780"),
                (ArtifactStat("Elemental Mastery", "42"),),
                icon="https://example.invalid/art1.png",
            ),
            ArtifactSnapshot(
                2,
                "Plume",
                "Plume of Death",
                "Deepwood Memories",
                5,
                20,
                ArtifactStat("ATK", "311"),
                (),
                icon="https://example.invalid/art2.png",
            ),
            ArtifactSnapshot(
                3,
                "Sands",
                "Sands of Eon",
                "Deepwood Memories",
                5,
                20,
                ArtifactStat("Elemental Mastery", "187"),
                (),
                icon="https://example.invalid/art3.png",
            ),
            ArtifactSnapshot(
                4,
                "Goblet",
                "Goblet of Eonothem",
                "Deepwood Memories",
                5,
                20,
                ArtifactStat("Dendro DMG Bonus", "46.6%"),
                (),
                icon="https://example.invalid/art4.png",
            ),
        ),
        stats=(
            CharacterStat("Max HP", "18,000"),
            CharacterStat("Elemental Mastery", "850"),
            CharacterStat("Dendro DMG Bonus", "46.6%"),
        ),
    )
    return dataclasses.replace(base, **overrides)


def make_page(fake: FakeNotion) -> str:
    ds_id = fake.add_source("Characters", CHARACTERS.expected_types())
    created = run(
        fake.pages.create(
            parent={"type": "data_source_id", "data_source_id": ds_id},
            properties={"Name": encode("title", "Nahida")},
        )
    )
    fake.calls.clear()
    return created["id"]


def test_build_character_card_includes_visuals_artifacts_stats_and_divider() -> None:
    blocks = build_character_card(
        sample_character(),
        target_level=90,
        target_talents=TalentTargets(skill=10, burst=9),
    )
    assert blocks[0].text == "Nahida — Lv 90 (C2) · Dendro Catalyst"
    assert blocks[1].kind == "image" and blocks[1].url == "https://example.invalid/display.png"
    assert any(
        b.kind == "callout" and "A Thousand Floating Dreams" in b.text and b.icon for b in blocks
    )
    assert any("Targets: Lv 90, Talents -/10/9" in b.text for b in blocks)
    assert sum(1 for b in blocks if b.kind == "image") == 4  # 1 display + 3 talents
    assert any(b.kind == "callout" and "Set — 4pc Deepwood Memories" in b.text for b in blocks)
    assert any("Elemental Mastery: 850" in b.text for b in blocks)
    assert any("Dendro DMG Bonus: 46.6%" in b.text for b in blocks)
    assert blocks[-1].kind == "divider"


def test_plan_and_apply_build_card_is_idempotent_and_preserves_notes() -> None:
    fake = FakeNotion()
    page_id = make_page(fake)
    char = sample_character()
    desired = build_character_card(char)

    # First write on empty page.
    plan1 = plan_build_card("Nahida", page_id, desired, run(fetch_blocks(fake, page_id)))
    run(apply_build_cards(fake, [plan1], sleep=no_sleep))
    assert len(fake.visible_blocks(page_id)) == len(desired)

    # User adds a note below the divider.
    run(
        fake.blocks.children.append(
            block_id=page_id,
            children=[
                {
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"type": "text", "text": {"content": "My note"}}]},
                }
            ],
        )
    )

    # Second run with nothing changed makes zero writes.
    writes_before = len(fake.writes())
    plan2 = plan_build_card("Nahida", page_id, desired, run(fetch_blocks(fake, page_id)))
    assert plan2.body.writes == 0
    run(apply_build_cards(fake, [plan2], sleep=no_sleep))
    assert len(fake.writes()) == writes_before

    # Small stat change edits only that block in place and keeps user note.
    updated_char = sample_character(
        stats=(
            CharacterStat("Max HP", "18,000"),
            CharacterStat("Elemental Mastery", "910"),
            CharacterStat("Dendro DMG Bonus", "46.6%"),
        )
    )
    plan3 = plan_build_card(
        "Nahida",
        page_id,
        build_character_card(updated_char),
        run(fetch_blocks(fake, page_id)),
    )
    assert len(plan3.body.updates) == 1
    assert not plan3.body.insert
    run(apply_build_cards(fake, [plan3], sleep=no_sleep))
    visible = fake.visible_blocks(page_id)
    assert visible[-1]["paragraph"]["rich_text"][0]["plain_text"] == "My note"

    # Layout change (no artifacts) rewrites above the user note and trashes old owned blocks.
    no_art = sample_character(artifacts=())
    plan4 = plan_build_card(
        "Nahida",
        page_id,
        build_character_card(no_art),
        run(fetch_blocks(fake, page_id)),
    )
    assert plan4.body.insert and plan4.body.trash
    run(apply_build_cards(fake, [plan4], sleep=no_sleep))
    visible_after = fake.visible_blocks(page_id)
    assert visible_after[-1]["paragraph"]["rich_text"][0]["plain_text"] == "My note"
    assert visible_after[-2]["type"] == "divider"


def test_page_with_manual_blocks_and_no_divider_is_left_alone() -> None:
    fake = FakeNotion()
    page_id = make_page(fake)
    run(
        fake.blocks.children.append(
            block_id=page_id,
            children=[
                {
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{"type": "text", "text": {"content": "Handwritten notes"}}]
                    },
                }
            ],
        )
    )
    plan = plan_build_card(
        "Nahida",
        page_id,
        build_character_card(sample_character()),
        run(fetch_blocks(fake, page_id)),
    )
    assert plan.body.writes == 0
    assert plan.body.warning and "without a Build Card divider" in plan.body.warning
