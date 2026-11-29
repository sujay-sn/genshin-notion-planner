"""The project's own data models.

``hoyolab/`` turns genshin.py objects into these, and everything downstream
(``planner/``, ``notion/``, the CLI) works only with these. That keeps a
genshin.py change inside one folder (DESIGN.md section 3).
"""

from __future__ import annotations

from dataclasses import dataclass

# Character level caps before each ascension: ascension N lifts the cap from
# ASCENSION_CAPS[N - 1] to the next one. Ascension 6 is the last.
ASCENSION_CAPS: tuple[int, ...] = (20, 40, 50, 60, 70, 80)
MAX_ASCENSION = len(ASCENSION_CAPS)


def ascension_for_level(level: int) -> tuple[int, bool]:
    """Lowest ascension consistent with ``level``, and whether it's ambiguous.

    HoYoLAB doesn't report a character's ascension, only their level. Between
    caps the level settles it. At a cap (20, 40, ..., 80) the character may or
    may not have ascended yet, so the lower value is returned and flagged.
    """
    if level < 1:
        raise ValueError(f"level must be at least 1, got {level}")
    below = sum(1 for cap in ASCENSION_CAPS if cap < level)
    return below, level in ASCENSION_CAPS


@dataclass(frozen=True)
class WeaponSnapshot:
    hoyo_id: int
    name: str
    rarity: int
    level: int
    ascension: int
    refinement: int

    @property
    def label(self) -> str:
        """How the weapon reads in the roster table and Notion, e.g. "Amos' Bow Lv90 R1"."""
        return f"{self.name} Lv{self.level} R{self.refinement}"


@dataclass(frozen=True)
class Talents:
    """Base talent levels, without constellation bonuses (DESIGN.md section 6.1)."""

    normal: int
    skill: int
    burst: int


@dataclass(frozen=True)
class CharacterSnapshot:
    """One owned character as fetched from HoYoLAB."""

    hoyo_id: int
    name: str
    element: str
    weapon_type: str
    rarity: int
    level: int
    ascension: int
    ascension_ambiguous: bool
    constellation: int
    talents: Talents | None
    weapon: WeaponSnapshot


@dataclass(frozen=True)
class RosterResult:
    """A fetched roster plus anything that didn't normalize cleanly."""

    characters: tuple[CharacterSnapshot, ...]
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


# Needs (M3)

TALENT_SLOTS: tuple[str, ...] = ("normal", "skill", "burst")


@dataclass(frozen=True)
class TalentTargets:
    """Target base talent levels. None means no target for that talent."""

    normal: int | None = None
    skill: int | None = None
    burst: int | None = None


@dataclass(frozen=True)
class BuildTarget:
    """A character marked Building in Notion, with current levels and your targets."""

    page_id: str
    hoyo_id: int
    name: str
    element: str | None
    priority: int | None
    level: int
    ascended_at_cap: bool
    talents: Talents | None
    target_level: int | None
    target_talents: TalentTargets


@dataclass(frozen=True)
class TalentStep:
    slot: str  # one of TALENT_SLOTS
    current: int
    target: int


@dataclass(frozen=True)
class CostRequest:
    """Everything the calculator is asked for one character.

    Fully determines the answer, so it doubles as the calculator cache key.
    """

    hoyo_id: int
    element: str | None
    level_current: int
    level_target: int
    talents: tuple[TalentStep, ...] = ()

    @property
    def is_empty(self) -> bool:
        return self.level_target <= self.level_current and not self.talents


@dataclass(frozen=True)
class MaterialCost:
    """One material from the calculator, summed over level and talents."""

    item_id: int
    name: str
    quantity: int


@dataclass(frozen=True)
class MapLabel:
    """One interactive map category from the label tree."""

    id: int
    name: str
    group: str  # top-level category, e.g. "Local Specialties" or "Enemies"
    item_id: int  # game item ID, 0 when the map doesn't link one
    point_count: int
    route_url: str | None  # first harvest route share link, if any
    region: str | None  # nation name when the map ties the category to exactly one


@dataclass(frozen=True)
class MapData:
    """The parts of the map's static data the planner uses (DESIGN.md section 4.2)."""

    version: str
    labels: dict[int, MapLabel]
    # Character HoYo ID -> label IDs (specialty, enemies, boss) from game_item.
    character_labels: dict[int, tuple[int, ...]]

    def label_for_item(self, item_id: int) -> MapLabel | None:
        for label in self.labels.values():
            if label.item_id == item_id:
                return label
        return None


@dataclass(frozen=True)
class Material:
    """A classified material: one Materials row's script-owned values (DESIGN.md section 5)."""

    item_id: int
    name: str
    type: str
    source: str = ""
    region: str | None = None
    farm_days: tuple[str, ...] = ()
    resin_cost: int | None = None
    spawn_points: int | None = None
    map_link: str | None = None

    @property
    def classified(self) -> bool:
        return self.type != UNCLASSIFIED


UNCLASSIFIED = "Unclassified"


# Daily page (M4)


@dataclass(frozen=True)
class DailyNotes:
    """The parts of Real-Time Notes the daily page shows (DESIGN.md section 6.3)."""

    current_resin: int
    max_resin: int
    resin_full_in_seconds: int  # 0 when resin is already full
    completed_commissions: int
    max_commissions: int
    commission_reward_claimed: bool
    weekly_discounts_left: int
    max_weekly_discounts: int
    expeditions_finished: int
    expeditions_out: int
    max_expeditions: int
    realm_currency: int
    max_realm_currency: int
    # None when the account has no Parametric Transformer, 0 when it's ready.
    transformer_ready_in_seconds: int | None


@dataclass(frozen=True)
class Segment:
    """A run of text in a block, optionally a link."""

    text: str
    link: str | None = None


@dataclass(frozen=True)
class PageBlock:
    """One top-level block of the daily page.

    ``kind`` is the Notion block type: heading_2, paragraph, bulleted_list_item,
    to_do, embed or synced_block. A to-do's tick isn't here: it's yours
    (DESIGN.md section 6.3).
    """

    kind: str
    segments: tuple[Segment, ...] = ()
    url: str | None = None  # embed
    synced_from: str | None = None  # synced_block copy of this block ID

    @property
    def text(self) -> str:
        return "".join(segment.text for segment in self.segments)

    @property
    def key(self) -> str:
        """What a block is, apart from text that changes during the day.

        A to-do is matched by its text before the colon ("Glaze Lily",
        "Commissions"), which is also how a tick carries over a rewrite.
        A heading by its text. Other blocks only by their kind.
        """
        if self.kind == "to_do":
            return self.text.split(":", 1)[0].strip()
        if self.kind.startswith("heading"):
            return self.text
        if self.kind == "synced_block":
            return self.synced_from or ""
        return ""


@dataclass(frozen=True)
class FarmMaterial:
    """A Materials row as the daily page reads it."""

    page_id: str
    name: str
    type: str
    source: str = ""
    region: str | None = None
    farm_days: tuple[str, ...] = ()
    map_link: str | None = None
    short_by: int | None = None
    back_at: str | None = None  # Notion date value of the "Back at" formula


@dataclass(frozen=True)
class FarmCharacter:
    page_id: str
    name: str
    priority: int | None = None


@dataclass(frozen=True)
class FarmNeed:
    """One Needs row: a character needs some of a material."""

    character_page: str
    material_page: str
    quantity: int
