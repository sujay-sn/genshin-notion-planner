"""Character Build Card page layout (DESIGN.md section 6.1, M7).

Pure: converts a ``CharacterSnapshot`` and optional targets into the Notion
blocks for a character's Build Card, ending with a ``divider`` block that
marks the boundary between script-owned content and your personal notes below.
"""

from __future__ import annotations

from gplanner.models import (
    CharacterSnapshot,
    CharacterStat,
    PageBlock,
    Segment,
    TalentTargets,
)

KEY_STATS: tuple[str, ...] = (
    "Max HP",
    "ATK",
    "DEF",
    "Elemental Mastery",
    "CRIT Rate",
    "CRIT DMG",
    "Energy Recharge",
)
MAX_DISPLAY_STATS = 8


def _heading(text: str) -> PageBlock:
    return PageBlock("heading_2", (Segment(text),))


def _paragraph(text: str) -> PageBlock:
    return PageBlock("paragraph", (Segment(text),))


def _bullet(text: str) -> PageBlock:
    return PageBlock("bulleted_list_item", (Segment(text),))


def _selected_stats(stats: tuple[CharacterStat, ...]) -> list[CharacterStat]:
    by_name = {s.name: s for s in stats}
    picked: list[CharacterStat] = [by_name[name] for name in KEY_STATS if name in by_name]
    for stat in stats:
        if (
            stat.name not in KEY_STATS
            and "DMG Bonus" in stat.name
            and stat.final not in ("", "0", "0.0%")
        ):
            picked.append(stat)
    return picked[:MAX_DISPLAY_STATS]


def _target_summary(target_level: int | None, target_talents: TalentTargets | None) -> str:
    parts: list[str] = []
    if target_level is not None:
        parts.append(f"Lv {target_level}")
    if target_talents is not None and any(
        slot is not None
        for slot in (target_talents.normal, target_talents.skill, target_talents.burst)
    ):
        slots = "/".join(
            str(slot) if slot is not None else "-"
            for slot in (target_talents.normal, target_talents.skill, target_talents.burst)
        )
        parts.append(f"Talents {slots}")
    return f" · Targets: {', '.join(parts)}" if parts else ""


def build_character_card(
    character: CharacterSnapshot,
    *,
    target_level: int | None = None,
    target_talents: TalentTargets | None = None,
) -> tuple[PageBlock, ...]:
    """Build the script-owned top portion of a character's Notion page."""
    w = character.weapon
    blocks: list[PageBlock] = [
        _heading(
            f"{character.name} — Lv {character.level} (C{character.constellation}) · "
            f"{character.element} {character.weapon_type}"
        ),
    ]
    if character.display_image:
        blocks.append(PageBlock("image", url=character.display_image))

    blocks.extend(
        [
            _heading("Weapon"),
            PageBlock(
                "callout",
                (Segment(f"{w.name} — Lv {w.level} · R{w.refinement} ({w.rarity}★)"),),
                icon=w.icon,
            ),
            _heading("Talents"),
        ]
    )

    if character.talents is not None:
        t = character.talents
        talent_line = f"Base: Normal {t.normal} / Skill {t.skill} / Burst {t.burst}"
    else:
        talent_line = "Base: unknown"
    talent_line += _target_summary(target_level, target_talents)
    blocks.append(_paragraph(talent_line))
    for icon_url in character.talent_icons[:3]:
        blocks.append(PageBlock("image", url=icon_url))

    blocks.append(_heading("Artifacts & Stats"))
    first_art_icon = next((a.icon for a in character.artifacts if a.icon), None)
    set_label = character.equipped_set_summary or "No active set bonus"
    blocks.append(PageBlock("callout", (Segment(f"Set — {set_label}"),), icon=first_art_icon))

    if character.artifacts:
        for art in character.artifacts:
            line = (
                f"{art.slot}: {art.set_name} (+{art.level}, {art.rarity}★) — "
                f"{art.main_stat.name} {art.main_stat.value}"
            )
            if art.sub_stats:
                subs = ", ".join(f"{sub.name} {sub.value}" for sub in art.sub_stats)
                line += f" · {subs}"
            blocks.append(_bullet(line))
    else:
        blocks.append(_paragraph("No artifacts equipped."))

    for stat in _selected_stats(character.stats):
        blocks.append(_bullet(f"{stat.name}: {stat.final}"))

    blocks.append(PageBlock("divider"))
    return tuple(blocks)
