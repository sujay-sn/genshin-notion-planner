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
    expeditions_finished: int
    expeditions_out: int
    max_expeditions: int
    realm_currency: int
    max_realm_currency: int
