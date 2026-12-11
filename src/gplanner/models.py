"""The project's own data models.

``hoyolab/`` turns genshin.py objects into these, and everything downstream
(``planner/``, ``notion/``, the CLI) works only with these. That keeps a
genshin.py change inside one folder (DESIGN.md section 3).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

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
class ArtifactStat:
    """One main or sub stat on an equipped artifact."""

    name: str
    value: str
    rolls: int = 0


@dataclass(frozen=True)
class ArtifactSnapshot:
    """One equipped artifact on a character."""

    id: int
    name: str
    slot: str
    set_name: str
    rarity: int
    level: int
    main_stat: ArtifactStat
    sub_stats: tuple[ArtifactStat, ...]
    icon: str | None = None


@dataclass(frozen=True)
class CharacterStat:
    """One live character stat from HoYoLAB character detail."""

    name: str
    final: str
    base: str = ""
    add: str = ""


@dataclass(frozen=True)
class WeaponSnapshot:
    hoyo_id: int
    name: str
    rarity: int
    level: int
    ascension: int
    refinement: int
    icon: str | None = None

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
    icon: str | None = None
    display_image: str | None = None
    talent_icons: tuple[str, ...] = ()
    artifacts: tuple[ArtifactSnapshot, ...] = ()
    stats: tuple[CharacterStat, ...] = ()

    @property
    def equipped_set_summary(self) -> str:
        """Summary of active 2pc/4pc artifact set bonuses, e.g. '4pc Deepwood Memories'."""
        counts = Counter(a.set_name.strip() for a in self.artifacts if a.set_name.strip())
        bonuses = [(4 if count >= 4 else 2, name) for name, count in counts.items() if count >= 2]
        bonuses.sort(key=lambda item: (-item[0], item[1]))
        return " / ".join(f"{pieces}pc {name}" for pieces, name in bonuses)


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
    weapon_name: str | None = None
    weapon_id: int | None = None
    weapon_rarity: int | None = None
    weapon_level_current: int | None = None
    weapon_level_target: int | None = None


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
    weapon_id: int | None = None
    weapon_level_current: int | None = None
    weapon_level_target: int | None = None

    @property
    def has_weapon(self) -> bool:
        return (
            self.weapon_id is not None
            and self.weapon_level_current is not None
            and self.weapon_level_target is not None
            and self.weapon_level_target > self.weapon_level_current
        )

    @property
    def is_empty(self) -> bool:
        return self.level_target <= self.level_current and not self.talents and not self.has_weapon


COST_PURPOSE_KINDS: tuple[str, ...] = ("level", "normal", "skill", "burst", "weapon")


@dataclass(frozen=True)
class CostPurpose:
    """What part of a material's cost pays for: a level, one talent or the weapon.

    ``kind`` is one of ``COST_PURPOSE_KINDS``; ``current`` and ``target`` are the
    levels the calculator was asked for.
    """

    kind: str
    current: int
    target: int
    quantity: int


@dataclass(frozen=True)
class MaterialCost:
    """One material from the calculator, summed over level, talents, and weapon.

    ``purposes`` keeps the split behind ``quantity`` when the calculator gave it.
    """

    item_id: int
    name: str
    quantity: int
    icon: str | None = None
    lacking: int | None = None
    purposes: tuple[CostPurpose, ...] = ()


@dataclass(frozen=True)
class BatchMaterialSource:
    """Per-material source metadata from HoYoLAB v3/batch_compute."""

    item_id: int
    material_source: str
    domain_name: str | None = None
    drop_days: tuple[str, ...] = ()
    monster_name: str | None = None
    monster_icon: str | None = None
    map_url: str | None = None


@dataclass(frozen=True)
class BatchCostResult:
    """Combined costs, live inventory shortages, and source metadata from batch_compute."""

    per_character: Mapping[int, tuple[MaterialCost, ...]]
    overall: tuple[MaterialCost, ...]
    available: Mapping[int, int]
    sources: Mapping[int, BatchMaterialSource]
    has_user_info: bool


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
    icon: str | None = None
    owned: int | None = None

    @property
    def classified(self) -> bool:
        return self.type != UNCLASSIFIED


UNCLASSIFIED = "Unclassified"


# Project Amber static game data (M6)


@dataclass(frozen=True)
class AmbrDomain:
    """One daily domain entry from Project Amber."""

    id: int
    name: str
    kind: str  # "Talent book" or "Weapon material"
    region: str | None
    days: tuple[str, ...]
    reward_ids: tuple[int, ...]


@dataclass(frozen=True)
class AmbrAvatar:
    """One playable character entry from Project Amber."""

    id: int
    name: str
    element: str
    weapon_type: str
    rarity: int
    region: str | None
    icon_url: str
    namecard_url: str | None = None


@dataclass(frozen=True)
class AmbrWeapon:
    """One weapon entry from Project Amber."""

    id: int
    name: str
    weapon_type: str
    rarity: int
    icon_url: str


@dataclass(frozen=True)
class AmbrArtifactSet:
    """One artifact set entry from Project Amber."""

    id: int
    name: str
    icon_url: str
    bonuses: tuple[str, ...] = ()


@dataclass(frozen=True)
class AmbrData:
    """Patch-cached static game data from Project Amber (gi.yatta.moe)."""

    version: str
    avatars: dict[int, AmbrAvatar]
    weapons: dict[int, AmbrWeapon]
    artifact_sets: dict[int, AmbrArtifactSet]
    domains_by_item: dict[int, AmbrDomain]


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


# Exploration, from the Battle Chronicle summary (``index``).

# Oculus kinds in the order the game added them. Keys match HoYoLAB's
# ``<kind>_number`` stats, renamed where genshin.py renames them.
OCULUS_KINDS: tuple[str, ...] = (
    "anemoculus",
    "geoculus",
    "electroculus",
    "dendroculus",
    "hydroculus",
    "pyroculus",
    "lunoculus",
    "cryoculus",
)


@dataclass(frozen=True)
class AreaProgress:
    """One sub-area inside a region, as the in-game map shows it."""

    name: str
    explored: float  # percent, one decimal


@dataclass(frozen=True)
class Offering:
    """A region's Statue, reputation or tree level."""

    name: str
    level: int


@dataclass(frozen=True)
class RegionExploration:
    region_id: int
    parent_id: int
    name: str
    explored: float  # percent, one decimal
    offerings: tuple[Offering, ...] = ()
    areas: tuple[AreaProgress, ...] = ()
    icon: str = ""
    # HoYoLAB's painting of the region, for the Explore page. Empty for regions without one.
    background: str = ""


@dataclass(frozen=True)
class ChestCounts:
    """Chests opened, account-wide. HoYoLAB doesn't split them by region."""

    common: int = 0
    exquisite: int = 0
    precious: int = 0
    luxurious: int = 0
    remarkable: int = 0

    @property
    def total(self) -> int:
        return self.common + self.exquisite + self.precious + self.luxurious + self.remarkable


@dataclass(frozen=True)
class ExplorationStats:
    """Account-wide exploration numbers. Nothing here says which chest or quest is done."""

    regions: tuple[RegionExploration, ...] = ()
    oculi: tuple[tuple[str, int], ...] = ()  # (kind from OCULUS_KINDS, count)
    chests: ChestCounts = field(default_factory=ChestCounts)
    achievements: int = 0
    waypoints: int = 0
    domains: int = 0

    def oculus(self, kind: str) -> int:
        return dict(self.oculi).get(kind, 0)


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
    url: str | None = None  # embed or image
    synced_from: str | None = None  # synced_block copy of this block ID
    icon: str | None = None  # callout external icon URL

    @property
    def text(self) -> str:
        return "".join(segment.text for segment in self.segments)

    @property
    def key(self) -> str:
        """What a block is, apart from text that changes during the day.

        A to-do is matched by its text before the colon ("Glaze Lily",
        "Commissions"), which is also how a tick carries over a rewrite.
        A heading by its text, a callout by its prefix before ``—``, an image
        by its URL, and a divider by ``"divider"``.
        """
        if self.kind == "to_do":
            return self.text.split(":", 1)[0].strip()
        if self.kind.startswith("heading"):
            return self.text
        if self.kind == "synced_block":
            return self.synced_from or ""
        if self.kind == "image":
            return self.url or ""
        if self.kind == "callout":
            return self.text.split("—", 1)[0].strip()
        if self.kind == "divider":
            return "divider"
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
    icon: str | None = None
    item_id: int | None = None
    resin_cost: int | None = None


@dataclass(frozen=True)
class FarmCharacter:
    page_id: str
    name: str
    priority: int | None = None
    icon: str | None = None
    cover: str | None = None
    hoyo_id: int | None = None
    building: bool = True
    build_status: str | None = None
    recommended_set: str = ""
    build_check: str = ""
    # Whether resin should go to artifacts for them. None means "go by build_status".
    farm_artifacts: bool | None = None


@dataclass(frozen=True)
class FarmTeam:
    """A Teams row as the daily planner and snapshot exporter read it."""

    page_id: str
    name: str
    team_key: str
    active: bool
    member_pages: tuple[str, ...] = ()
    readiness_pct: int | None = None
    archetype: str = ""
    notes: str = ""


@dataclass(frozen=True)
class ArtifactDomain:
    """Static mapping from an artifact set name to its farming domain."""

    domain: str
    region: str | None = None
    sets: tuple[str, ...] = ()


@dataclass(frozen=True)
class FarmNeed:
    """One Needs row: a character needs some of a material, and what for."""

    character_page: str
    material_page: str
    quantity: int
    purposes: tuple[CostPurpose, ...] = ()


# Settings made in the web app


@dataclass(frozen=True)
class CharacterSetting:
    """A character's row from the app. While ``manual_override`` is off, auto-pilot decides
    ``building``, ``priority`` and the targets; ``ascended_at_cap`` always applies."""

    hoyo_id: int
    manual_override: bool = False
    building: bool = False
    priority: int | None = None
    target_level: int | None = None
    target_talents: TalentTargets = TalentTargets()
    ascended_at_cap: bool = False


@dataclass(frozen=True)
class TeamSetting:
    """A team pin from the app. While ``manual_override`` is off, auto-pilot picks."""

    team_key: str
    manual_override: bool = False
    active: bool = False
    # Good enough for now: not built, frees its slot, keeps its characters to itself.
    # Wins over manual_override and active.
    satisfied: bool = False


@dataclass(frozen=True)
class MaterialCollection:
    """When a material was last gathered, keyed like the snapshot's ``item_key``."""

    item_key: str
    collected_at: str  # ISO 8601 with an offset


@dataclass(frozen=True)
class AppSettings:
    characters: tuple[CharacterSetting, ...] = ()
    teams: tuple[TeamSetting, ...] = ()
    collections: tuple[MaterialCollection, ...] = ()
    # How resin is split between the building teams: "balanced" or "finish_first".
    resin_mode: str = "balanced"
