"""Character Build Card page layout (DESIGN.md section 6.1, M7 / D-09).

Pure: converts a ``CharacterSnapshot`` and optional targets/meta/Ambr/domain
context into the Notion blocks for a character's Build Card, ending with a
``divider`` block that marks the boundary between script-owned content and your
personal notes below.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from gplanner.meta.schema import MetaCharacter, MetaWeapon
from gplanner.models import (
    AmbrData,
    AmbrWeapon,
    ArtifactDomain,
    CharacterSnapshot,
    CharacterStat,
    PageBlock,
    Segment,
    TalentTargets,
)
from gplanner.planner.classify import ArtifactDomainMap
from gplanner.planner.resin import NON_DOMAIN_ARTIFACT_SETS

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
_TRIAL_WEAPON_ID_THRESHOLD = 300_000


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _format_num(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(round(value))
    return f"{value:g}"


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


def _resolve_ambr_weapon_icon(
    weapons: Sequence[MetaWeapon],
    weapon_type: str,
    ambr_data: AmbrData | None,
) -> str | None:
    if ambr_data is None or not ambr_data.weapons:
        return None
    exact: dict[str, list[AmbrWeapon]] = {}
    no_the: dict[str, list[AmbrWeapon]] = {}
    for aw in ambr_data.weapons.values():
        key = _norm(aw.name)
        exact.setdefault(key, []).append(aw)
        stripped = key[4:] if key.startswith("the ") else key
        no_the.setdefault(stripped, []).append(aw)

    expected_type = weapon_type.casefold()
    for mw in weapons:
        key = _norm(mw.name)
        hits = exact.get(key)
        if not hits:
            stripped = key[4:] if key.startswith("the ") else key
            fallback = no_the.get(stripped)
            if fallback and len({_norm(item.name) for item in fallback}) == 1:
                hits = fallback
        if not hits:
            continue
        best = min(
            hits,
            key=lambda aw: (
                aw.id >= _TRIAL_WEAPON_ID_THRESHOLD,
                aw.weapon_type.casefold() != expected_type,
                aw.rarity != mw.rarity,
                not aw.icon_url,
                aw.id,
            ),
        )
        if best.icon_url:
            return best.icon_url
    return None


def _format_set_option(meta_char: MetaCharacter) -> str:
    top = meta_char.recommended_sets[0]
    return " / ".join(f"{piece.count}pc {piece.set_name}" for piece in top.pieces)


def _find_artifact_domain(
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
    set_name: str,
) -> ArtifactDomain | None:
    if artifact_domains is None:
        return None
    if isinstance(artifact_domains, ArtifactDomainMap):
        return artifact_domains.find(set_name)
    target = _norm(set_name)
    if not target:
        return None
    direct = artifact_domains.get(set_name)
    if direct is not None:
        return direct
    for key, domain in artifact_domains.items():
        if _norm(key) == target:
            return domain
    for domain in artifact_domains.values():
        if any(_norm(s) == target for s in domain.sets):
            return domain
    return None


def _artifact_set_icon(
    ambr_data: AmbrData | None,
    set_names: Sequence[str],
    domain: ArtifactDomain,
) -> str | None:
    if ambr_data is None or not ambr_data.artifact_sets:
        return None
    by_name: dict[str, str] = {}
    for entry in ambr_data.artifact_sets.values():
        if entry.icon_url:
            by_name.setdefault(_norm(entry.name), entry.icon_url)
    for name in set_names:
        icon = by_name.get(_norm(name))
        if icon:
            return icon
    for name in domain.sets:
        icon = by_name.get(_norm(name))
        if icon:
            return icon
    return None


def _resolve_farming_domain_banner(
    meta_char: MetaCharacter,
    ambr_data: AmbrData | None,
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None,
) -> PageBlock | None:
    if artifact_domains is None:
        return None
    for option in meta_char.recommended_sets:
        chosen_domain: ArtifactDomain | None = None
        matched_sets: list[str] = []
        seen_sets: set[str] = set()
        for piece in option.pieces:
            set_name = piece.set_name.strip()
            folded = _norm(set_name)
            if not folded or folded in NON_DOMAIN_ARTIFACT_SETS or folded in seen_sets:
                continue
            dom = _find_artifact_domain(artifact_domains, set_name)
            if dom is None:
                continue
            if chosen_domain is None:
                chosen_domain = dom
            elif _norm(dom.domain) != _norm(chosen_domain.domain):
                continue
            seen_sets.add(folded)
            matched_sets.append(set_name)
        if chosen_domain is not None and matched_sets:
            where = (
                f"{chosen_domain.domain} ({chosen_domain.region})"
                if chosen_domain.region
                else chosen_domain.domain
            )
            icon = _artifact_set_icon(ambr_data, matched_sets, chosen_domain)
            return PageBlock(
                "callout",
                (Segment(f"Farm Domain — {where} · {', '.join(matched_sets)}"),),
                icon=icon,
            )
    return None


def build_character_card(
    character: CharacterSnapshot,
    *,
    target_level: int | None = None,
    target_talents: TalentTargets | None = None,
    meta_char: MetaCharacter | None = None,
    valid_weapons: Sequence[MetaWeapon] = (),
    build_check: str = "",
    ambr_data: AmbrData | None = None,
    artifact_domains: ArtifactDomainMap | Mapping[str, ArtifactDomain] | None = None,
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
        ]
    )

    rec_weapons_raw = (
        tuple(valid_weapons)
        if valid_weapons
        else (meta_char.ranked_weapons if meta_char is not None else ())
    )
    if rec_weapons_raw:
        rec_weapons = sorted(rec_weapons_raw, key=lambda mw: mw.rank)[:2]
        weapon_names = " / ".join(mw.name for mw in rec_weapons)
        weapon_icon = _resolve_ambr_weapon_icon(rec_weapons, character.weapon_type, ambr_data)
        blocks.append(
            PageBlock(
                "callout",
                (Segment(f"Recommended Weapon — {weapon_names} (Lv 90)"),),
                icon=weapon_icon,
            )
        )

    blocks.append(_heading("Talents"))
    if meta_char is not None and meta_char.stop_points.talent_priority:
        prio = " > ".join(meta_char.stop_points.talent_priority)
        blocks.append(_paragraph(f"Priority: {prio}"))

    if character.talents is not None:
        t = character.talents
        talent_line = f"Base: Normal {t.normal} / Skill {t.skill} / Burst {t.burst}"
    else:
        talent_line = "Base: unknown"
    talent_line += _target_summary(target_level, target_talents)
    blocks.append(_paragraph(talent_line))
    for icon_url in character.talent_icons[:3]:
        if icon_url:
            blocks.append(PageBlock("image", url=icon_url))

    blocks.append(_heading("Artifacts & Stats"))
    first_art_icon = next((a.icon for a in character.artifacts if a.icon), None)
    set_label = character.equipped_set_summary or "No active set bonus"
    blocks.append(PageBlock("callout", (Segment(f"Set — {set_label}"),), icon=first_art_icon))

    if meta_char is not None:
        target_parts: list[str] = []
        if meta_char.recommended_sets:
            target_parts.append(_format_set_option(meta_char))
        if meta_char.main_stats.sands:
            target_parts.append(f"Sands: {' / '.join(meta_char.main_stats.sands)}")
        if meta_char.main_stats.goblet:
            target_parts.append(f"Goblet: {' / '.join(meta_char.main_stats.goblet)}")
        if meta_char.main_stats.circlet:
            target_parts.append(f"Circlet: {' / '.join(meta_char.main_stats.circlet)}")
        target_parts.append(f"ER >= {_format_num(meta_char.stop_points.er_target)}%")
        blocks.append(_paragraph(f"Target Build — {' · '.join(target_parts)}"))

    if build_check.strip():
        blocks.append(_paragraph(f"Build Check — {build_check.strip()}"))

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

    if meta_char is not None:
        domain_banner = _resolve_farming_domain_banner(meta_char, ambr_data, artifact_domains)
        if domain_banner is not None:
            blocks.append(domain_banner)

    blocks.append(PageBlock("divider"))
    return tuple(blocks)
