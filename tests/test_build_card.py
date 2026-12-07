"""Character Build Card planner and Notion sync. No network."""

from __future__ import annotations

import asyncio
import dataclasses
from typing import Any

from fake_notion import FakeNotion
from gplanner.meta.schema import (
    ArtifactSetOption,
    ArtifactSetPiece,
    MetaCharacter,
    MetaMainStats,
    MetaStopPoints,
    MetaWeapon,
)
from gplanner.models import (
    AmbrArtifactSet,
    AmbrData,
    AmbrWeapon,
    ArtifactDomain,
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
from gplanner.planner.classify import ArtifactDomainMap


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


def sample_meta_character(**overrides: Any) -> MetaCharacter:
    base = MetaCharacter(
        name="Nahida",
        hoyo_id=10000073,
        tier="S",
        role="Sub-DPS",
        key_constellations=(2,),
        stop_points=MetaStopPoints(
            target_level=90,
            talent_priority=("skill", "burst", "normal"),
            talent_targets=TalentTargets(normal=1, skill=9, burst=9),
            er_target=140.0,
            substat_targets=("Elemental Mastery", "CRIT Rate"),
        ),
        recommended_sets=(ArtifactSetOption(pieces=(ArtifactSetPiece("Deepwood Memories", 4),)),),
        main_stats=MetaMainStats(
            sands=("EM", "ER"),
            goblet=("Dendro DMG", "EM"),
            circlet=("CRIT Rate", "EM"),
        ),
        ranked_weapons=(
            MetaWeapon("A Thousand Floating Dreams", 5, 1),
            MetaWeapon("Sacrificial Fragments", 4, 2),
            MetaWeapon("The Widsith", 4, 3),
        ),
    )
    return dataclasses.replace(base, **overrides)


def sample_ambr_data() -> AmbrData:
    return AmbrData(
        version="72f1",
        avatars={},
        weapons={
            14511: AmbrWeapon(
                14511,
                "A Thousand Floating Dreams",
                "Catalyst",
                5,
                "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Ayus.png",
            ),
            14403: AmbrWeapon(
                14403,
                "Sacrificial Fragments",
                "Catalyst",
                4,
                "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Fossil.png",
            ),
            14402: AmbrWeapon(
                14402,
                "The Widsith",
                "Catalyst",
                4,
                "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Troupe.png",
            ),
        },
        artifact_sets={
            15025: AmbrArtifactSet(
                15025,
                "Deepwood Memories",
                "https://gi.yatta.moe/assets/UI/reliquary/UI_RelicIcon_15025_4.png",
            ),
            15031: AmbrArtifactSet(
                15031,
                "Marechaussee Hunter",
                "https://gi.yatta.moe/assets/UI/reliquary/UI_RelicIcon_15031_4.png",
            ),
            15032: AmbrArtifactSet(
                15032,
                "Golden Troupe",
                "https://gi.yatta.moe/assets/UI/reliquary/UI_RelicIcon_15032_4.png",
            ),
        },
        domains_by_item={},
    )


def sample_domain_map() -> ArtifactDomainMap:
    return ArtifactDomainMap(
        (
            ArtifactDomain(
                domain="Spire of Solitary Enlightenment",
                region="Sumeru",
                sets=("Deepwood Memories", "Gilded Dreams"),
            ),
            ArtifactDomain(
                domain="Denouement of Sin",
                region="Fontaine",
                sets=("Marechaussee Hunter", "Golden Troupe"),
            ),
        )
    )


def test_full_five_section_build_card_with_icons_and_domain_banner() -> None:
    meta_char = sample_meta_character()
    ambr = sample_ambr_data()
    domains = sample_domain_map()
    valid_weapons = (
        MetaWeapon("A Thousand Floating Dreams", 5, 1),
        MetaWeapon("Sacrificial Fragments", 4, 2),
    )

    blocks = build_character_card(
        sample_character(),
        target_level=90,
        target_talents=TalentTargets(normal=1, skill=10, burst=9),
        meta_char=meta_char,
        valid_weapons=valid_weapons,
        build_check="Set OK · Main stats OK · ER 152%/140%",
        ambr_data=ambr,
        artifact_domains=domains,
    )

    # Image block limit remains 4 (1 display portrait + 3 talent icons).
    assert sum(1 for b in blocks if b.kind == "image") == 4

    # Section 2: Equipped + Recommended Weapon callout with Ambr CDN icon.
    rec_weapon = next(
        b for b in blocks if b.kind == "callout" and b.text.startswith("Recommended Weapon — ")
    )
    assert (
        rec_weapon.text
        == "Recommended Weapon — A Thousand Floating Dreams / Sacrificial Fragments (Lv 90)"
    )
    assert rec_weapon.icon == "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Ayus.png"

    # Section 3: Talent priority + base/target summary.
    assert any(
        b.kind == "paragraph" and b.text == "Priority: skill > burst > normal" for b in blocks
    )
    assert any(
        b.kind == "paragraph"
        and b.text == "Base: Normal 1 / Skill 9 / Burst 9 · Targets: Lv 90, Talents 1/10/9"
        for b in blocks
    )

    # Section 4: Equipped set callout + Target Build + Build Check.
    assert any(b.kind == "callout" and b.text == "Set — 4pc Deepwood Memories" for b in blocks)
    assert any(
        b.kind == "paragraph"
        and b.text
        == "Target Build — 4pc Deepwood Memories · Sands: EM / ER · "
        "Goblet: Dendro DMG / EM · Circlet: CRIT Rate / EM · ER >= 140%"
        for b in blocks
    )
    assert any(
        b.kind == "paragraph" and b.text == "Build Check — Set OK · Main stats OK · ER 152%/140%"
        for b in blocks
    )

    # Section 5: Farming Domain callout with Ambr artifact set icon, right before divider.
    domain_callout = blocks[-2]
    assert domain_callout.kind == "callout"
    assert (
        domain_callout.text
        == "Farm Domain — Spire of Solitary Enlightenment (Sumeru) · Deepwood Memories"
    )
    assert (
        domain_callout.icon == "https://gi.yatta.moe/assets/UI/reliquary/UI_RelicIcon_15025_4.png"
    )
    assert blocks[-1].kind == "divider"


def test_duplicate_ambr_weapon_names_prefer_playable_id_under_300k() -> None:
    ambr = AmbrData(
        version="72f1",
        avatars={},
        weapons={
            390002: AmbrWeapon(
                390002,
                "Exaiphanes Blade",
                "Sword",
                4,
                "https://example.invalid/trial-sword.png",
            ),
            11521: AmbrWeapon(
                11521,
                "Exaiphanes Blade",
                "Sword",
                5,
                "https://example.invalid/playable-sword.png",
            ),
        },
        artifact_sets={},
        domains_by_item={},
    )
    sword_char = sample_character(
        name="Skirk",
        element="Cryo",
        weapon_type="Sword",
        weapon=WeaponSnapshot(11521, "Exaiphanes Blade", 5, 90, 6, 1),
    )
    blocks = build_character_card(
        sword_char,
        valid_weapons=(MetaWeapon("Exaiphanes Blade", 5, 1),),
        ambr_data=ambr,
    )
    rec_weapon = next(
        b for b in blocks if b.kind == "callout" and b.text.startswith("Recommended Weapon — ")
    )
    assert rec_weapon.icon == "https://example.invalid/playable-sword.png"


def test_build_card_edge_cases_missing_meta_empty_weapons_unmapped_sets_missing_icons() -> None:
    # 1. Missing meta_char with valid_weapons and non-empty build_check.
    blocks_no_meta = build_character_card(
        sample_character(),
        valid_weapons=(MetaWeapon("Widsith", 4, 1),),
        build_check="No meta build",
        ambr_data=sample_ambr_data(),
        artifact_domains=sample_domain_map(),
    )
    rec_callout = next(
        b for b in blocks_no_meta if b.kind == "callout" and b.text.startswith("Recommended Weapon")
    )
    assert rec_callout.text == "Recommended Weapon — Widsith (Lv 90)"
    # Unique "The "-stripped fallback resolves The Widsith's icon.
    assert rec_callout.icon == "https://gi.yatta.moe/assets/UI/UI_EquipIcon_Catalyst_Troupe.png"
    assert not any(b.text.startswith("Priority:") for b in blocks_no_meta)
    assert not any(b.text.startswith("Target Build —") for b in blocks_no_meta)
    assert any(b.text == "Build Check — No meta build" for b in blocks_no_meta)
    assert not any(b.text.startswith("Farm Domain —") for b in blocks_no_meta)

    # 2. Empty valid_weapons falls back to meta_char.ranked_weapons; missing ambr_data -> icon=None.
    meta_char = sample_meta_character(
        stop_points=MetaStopPoints(
            target_level=80,
            talent_priority=("skill", "burst"),
            talent_targets=TalentTargets(normal=1, skill=8, burst=8),
            er_target=165.5,
            substat_targets=("Energy Recharge",),
        ),
        recommended_sets=(ArtifactSetOption(pieces=(ArtifactSetPiece("Unknown Future Set", 4),)),),
    )
    blocks_no_ambr = build_character_card(
        sample_character(),
        meta_char=meta_char,
        valid_weapons=(),
        build_check="",
        ambr_data=None,
        artifact_domains=sample_domain_map(),
    )
    rec_fallback = next(
        b for b in blocks_no_ambr if b.kind == "callout" and b.text.startswith("Recommended Weapon")
    )
    assert (
        rec_fallback.text
        == "Recommended Weapon — A Thousand Floating Dreams / Sacrificial Fragments (Lv 90)"
    )
    assert rec_fallback.icon is None
    assert any("ER >= 165.5%" in b.text for b in blocks_no_ambr)
    assert not any(b.text.startswith("Build Check —") for b in blocks_no_ambr)
    # Unmapped set does NOT fabricate a fake domain banner.
    assert not any(b.text.startswith("Farm Domain —") for b in blocks_no_ambr)


def test_build_card_domain_mapping_dict_mixed_sets_and_missing_region() -> None:
    # Mapping[str, ArtifactDomain] keyed by domain name, with region=None and 2pc+2pc.
    domain_mapping: dict[str, ArtifactDomain] = {
        "Denouement of Sin": ArtifactDomain(
            domain="Denouement of Sin",
            region=None,
            sets=("Marechaussee Hunter", "Golden Troupe"),
        ),
    }
    meta_2pc = sample_meta_character(
        recommended_sets=(
            ArtifactSetOption(
                pieces=(
                    ArtifactSetPiece("Gladiator's Finale", 2),
                    ArtifactSetPiece("Golden Troupe", 2),
                )
            ),
        )
    )
    ambr_empty_icons = AmbrData(
        version="72f1",
        avatars={},
        weapons={},
        artifact_sets={15032: AmbrArtifactSet(15032, "Golden Troupe", "")},
        domains_by_item={},
    )
    blocks = build_character_card(
        sample_character(),
        meta_char=meta_2pc,
        ambr_data=ambr_empty_icons,
        artifact_domains=domain_mapping,
    )
    domain_callout = next(
        b for b in blocks if b.kind == "callout" and b.text.startswith("Farm Domain — ")
    )
    # Strongbox set Gladiator's Finale is skipped; region=None omits "()"; empty icon_url -> None.
    assert domain_callout.text == "Farm Domain — Denouement of Sin · Golden Troupe"
    assert domain_callout.icon is None

    # Both 2pc sets in same domain are listed together.
    meta_same_domain = sample_meta_character(
        recommended_sets=(
            ArtifactSetOption(
                pieces=(
                    ArtifactSetPiece("Marechaussee Hunter", 2),
                    ArtifactSetPiece("Golden Troupe", 2),
                )
            ),
        )
    )
    blocks_both = build_character_card(
        sample_character(),
        meta_char=meta_same_domain,
        ambr_data=sample_ambr_data(),
        artifact_domains=sample_domain_map(),
    )
    both_callout = next(
        b for b in blocks_both if b.kind == "callout" and b.text.startswith("Farm Domain — ")
    )
    assert (
        both_callout.text
        == "Farm Domain — Denouement of Sin (Fontaine) · Marechaussee Hunter, Golden Troupe"
    )
    assert both_callout.icon == "https://gi.yatta.moe/assets/UI/reliquary/UI_RelicIcon_15031_4.png"


def test_full_build_card_idempotency_and_in_place_update_with_fake_notion() -> None:
    fake = FakeNotion()
    page_id = make_page(fake)
    char = sample_character()
    meta_char = sample_meta_character()
    ambr = sample_ambr_data()
    domains = sample_domain_map()

    desired = build_character_card(
        char,
        target_level=90,
        target_talents=TalentTargets(normal=1, skill=10, burst=9),
        meta_char=meta_char,
        valid_weapons=meta_char.ranked_weapons[:2],
        build_check="Set OK · Main stats OK · ER 152%/140%",
        ambr_data=ambr,
        artifact_domains=domains,
    )

    plan1 = plan_build_card("Nahida", page_id, desired, run(fetch_blocks(fake, page_id)))
    run(apply_build_cards(fake, [plan1], sleep=no_sleep))

    # User note below divider.
    run(
        fake.blocks.children.append(
            block_id=page_id,
            children=[
                {
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{"type": "text", "text": {"content": "Keep 4pc Deepwood"}}]
                    },
                }
            ],
        )
    )

    # Repeat run makes zero writes.
    writes_before = len(fake.writes())
    plan2 = plan_build_card("Nahida", page_id, desired, run(fetch_blocks(fake, page_id)))
    assert plan2.body.writes == 0
    run(apply_build_cards(fake, [plan2], sleep=no_sleep))
    assert len(fake.writes()) == writes_before

    # Build check text change updates only that block in place and preserves user note.
    updated = build_character_card(
        char,
        target_level=90,
        target_talents=TalentTargets(normal=1, skill=10, burst=9),
        meta_char=meta_char,
        valid_weapons=meta_char.ranked_weapons[:2],
        build_check="Set OK · Main stats OK · ER 162%/140%",
        ambr_data=ambr,
        artifact_domains=domains,
    )
    plan3 = plan_build_card("Nahida", page_id, updated, run(fetch_blocks(fake, page_id)))
    assert len(plan3.body.updates) == 1
    assert not plan3.body.insert
    run(apply_build_cards(fake, [plan3], sleep=no_sleep))
    visible = fake.visible_blocks(page_id)
    assert visible[-1]["paragraph"]["rich_text"][0]["plain_text"] == "Keep 4pc Deepwood"
    assert visible[-2]["type"] == "divider"
