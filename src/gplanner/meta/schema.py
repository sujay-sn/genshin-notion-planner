"""Strict schema validation and immutable models for weekly ``meta.json`` (M8)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from gplanner.models import AmbrAvatar, AmbrData, AmbrWeapon, TalentTargets

SCHEMA_VERSION = 1
VALID_TIERS: tuple[str, ...] = ("S+", "S", "A", "B", "C")
VALID_ROLES: tuple[str, ...] = ("On-Field DPS", "Sub-DPS", "Support", "Sustain")
VALID_TALENT_SLOTS: tuple[str, ...] = ("normal", "skill", "burst")
VALID_SOURCE_KINDS: tuple[str, ...] = ("endgame_usage", "build_guide", "curated")
VALID_TEAM_MODES: tuple[str, ...] = ("abyss", "theater", "stygian", "general")

VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{1,63}$")
TEAM_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")


class MetaSchemaError(ValueError):
    """Raised when ``meta.json`` violates the M8 schema contract."""


@dataclass(frozen=True)
class MetaSource:
    name: str
    url: str
    kind: str
    fetched_at: datetime


@dataclass(frozen=True)
class StatBenchmark:
    stat: str
    min_value: float


@dataclass(frozen=True)
class MetaStopPoints:
    target_level: int
    talent_priority: tuple[str, ...]
    talent_targets: TalentTargets
    er_target: float
    substat_targets: tuple[str, ...]
    stat_benchmarks: tuple[StatBenchmark, ...] = ()


@dataclass(frozen=True)
class ArtifactSetPiece:
    set_name: str
    count: int


@dataclass(frozen=True)
class ArtifactSetOption:
    pieces: tuple[ArtifactSetPiece, ...]
    notes: str = ""


@dataclass(frozen=True)
class MetaMainStats:
    sands: tuple[str, ...]
    goblet: tuple[str, ...]
    circlet: tuple[str, ...]


@dataclass(frozen=True)
class MetaWeapon:
    name: str
    rarity: int
    rank: int
    refinement: int | None = None
    notes: str = ""


@dataclass(frozen=True)
class MetaCharacter:
    name: str
    hoyo_id: int | None
    tier: str
    role: str
    key_constellations: tuple[int, ...]
    stop_points: MetaStopPoints
    recommended_sets: tuple[ArtifactSetOption, ...]
    main_stats: MetaMainStats
    ranked_weapons: tuple[MetaWeapon, ...]


@dataclass(frozen=True)
class MetaTeamSlot:
    character: str
    role: str
    required: bool
    substitutes: tuple[str, ...] = ()


@dataclass(frozen=True)
class MetaTeam:
    key: str
    name: str
    archetype: str
    rank: int
    usage_pct: float | None
    mode: str
    slots: tuple[MetaTeamSlot, ...]
    notes: str = ""


@dataclass(frozen=True)
class MetaData:
    schema_version: int
    version: str
    generated_at: datetime
    game_version: str
    sources: tuple[MetaSource, ...]
    characters: tuple[MetaCharacter, ...]
    teams: tuple[MetaTeam, ...]

    def character(self, name: str) -> MetaCharacter | None:
        target = name.strip().casefold()
        for entry in self.characters:
            if entry.name.strip().casefold() == target:
                return entry
        return None

    def team(self, key: str) -> MetaTeam | None:
        for entry in self.teams:
            if entry.key == key:
                return entry
        return None


def _require_object(
    value: Any,
    path: str,
    *,
    required: Iterable[str],
    optional: Iterable[str] = (),
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise MetaSchemaError(f"{path}: must be an object")
    required_list = tuple(required)
    allowed = set(required_list) | set(optional)
    unknown = sorted(str(key) for key in value if key not in allowed)
    if unknown:
        raise MetaSchemaError(f"{path}: unexpected field(s): {', '.join(unknown)}")
    missing = [key for key in required_list if key not in value]
    if missing:
        raise MetaSchemaError(f"{path}: missing required field(s): {', '.join(missing)}")
    return value


def _require_list(
    value: Any,
    path: str,
    *,
    min_len: int | None = None,
    max_len: int | None = None,
    exact_len: int | None = None,
) -> list[Any]:
    if not isinstance(value, list):
        raise MetaSchemaError(f"{path}: must be a list")
    if exact_len is not None and len(value) != exact_len:
        raise MetaSchemaError(f"{path}: must contain exactly {exact_len} item(s)")
    if min_len is not None and len(value) < min_len:
        raise MetaSchemaError(f"{path}: must contain at least {min_len} item(s)")
    if max_len is not None and len(value) > max_len:
        raise MetaSchemaError(f"{path}: must contain at most {max_len} item(s)")
    return value


def _require_str(value: Any, path: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise MetaSchemaError(f"{path}: must be a string")
    text = value.strip()
    if not allow_empty and not text:
        raise MetaSchemaError(f"{path}: must be a non-empty string")
    return text


def _require_pattern(value: Any, path: str, pattern: re.Pattern[str], label: str) -> str:
    if not isinstance(value, str):
        raise MetaSchemaError(f"{path}: must be a string")
    if "\n" in value or "\r" in value or not pattern.fullmatch(value):
        raise MetaSchemaError(f"{path}: invalid {label} {value!r}")
    return value


def _require_enum(value: Any, path: str, valid: tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in valid:
        raise MetaSchemaError(f"{path}: must be one of {', '.join(valid)}")
    return value


def _require_bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise MetaSchemaError(f"{path}: must be a boolean")
    return value


def _require_int(
    value: Any,
    path: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MetaSchemaError(f"{path}: must be an integer")
    if min_value is not None and value < min_value:
        if max_value is not None:
            raise MetaSchemaError(f"{path}: must be between {min_value} and {max_value}")
        raise MetaSchemaError(f"{path}: must be at least {min_value}")
    if max_value is not None and value > max_value:
        if min_value is not None:
            raise MetaSchemaError(f"{path}: must be between {min_value} and {max_value}")
        raise MetaSchemaError(f"{path}: must be at most {max_value}")
    return value


def _require_float(
    value: Any,
    path: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise MetaSchemaError(f"{path}: must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise MetaSchemaError(f"{path}: must be a finite number")
    if min_value is not None and num < min_value:
        if max_value is not None:
            raise MetaSchemaError(f"{path}: must be between {min_value:g} and {max_value:g}")
        raise MetaSchemaError(f"{path}: must be at least {min_value:g}")
    if max_value is not None and num > max_value:
        if min_value is not None:
            raise MetaSchemaError(f"{path}: must be between {min_value:g} and {max_value:g}")
        raise MetaSchemaError(f"{path}: must be at most {max_value:g}")
    return num


def _require_datetime(value: Any, path: str) -> datetime:
    text = _require_str(value, path)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise MetaSchemaError(f"{path}: invalid ISO-8601 datetime ({exc})") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MetaSchemaError(f"{path}: datetime must be timezone-aware")
    return parsed


def _require_str_tuple(value: Any, path: str, *, min_len: int = 0) -> tuple[str, ...]:
    items = _require_list(value, path, min_len=min_len)
    return tuple(_require_str(item, f"{path}[{idx}]") for idx, item in enumerate(items))


def _parse_source(raw: Any, path: str) -> MetaSource:
    obj = _require_object(raw, path, required=("name", "url", "kind", "fetched_at"))
    name = _require_str(obj["name"], f"{path}.name")
    url = _require_str(obj["url"], f"{path}.url")
    parsed_url = urlsplit(url)
    if not url.startswith(("http://", "https://")) or not parsed_url.netloc:
        raise MetaSchemaError(f"{path}.url: must be an http:// or https:// URL")
    kind = _require_enum(obj["kind"], f"{path}.kind", VALID_SOURCE_KINDS)
    fetched_at = _require_datetime(obj["fetched_at"], f"{path}.fetched_at")
    return MetaSource(name=name, url=url, kind=kind, fetched_at=fetched_at)


def _parse_stop_points(raw: Any, path: str) -> MetaStopPoints:
    obj = _require_object(
        raw,
        path,
        required=(
            "target_level",
            "talent_priority",
            "talent_targets",
            "er_target",
            "substat_targets",
        ),
        optional=("stat_benchmarks",),
    )
    target_level = _require_int(
        obj["target_level"], f"{path}.target_level", min_value=1, max_value=90
    )

    prio_raw = _require_list(
        obj["talent_priority"], f"{path}.talent_priority", min_len=1, max_len=3
    )
    talent_priority: list[str] = []
    seen_slots: set[str] = set()
    for idx, item in enumerate(prio_raw):
        slot = _require_enum(item, f"{path}.talent_priority[{idx}]", VALID_TALENT_SLOTS)
        if slot in seen_slots:
            raise MetaSchemaError(f"{path}.talent_priority[{idx}]: duplicate talent slot {slot!r}")
        seen_slots.add(slot)
        talent_priority.append(slot)

    targets_obj = _require_object(
        obj["talent_targets"], f"{path}.talent_targets", required=VALID_TALENT_SLOTS
    )
    talent_targets = TalentTargets(
        normal=_require_int(
            targets_obj["normal"], f"{path}.talent_targets.normal", min_value=1, max_value=10
        ),
        skill=_require_int(
            targets_obj["skill"], f"{path}.talent_targets.skill", min_value=1, max_value=10
        ),
        burst=_require_int(
            targets_obj["burst"], f"{path}.talent_targets.burst", min_value=1, max_value=10
        ),
    )

    er_target = _require_float(
        obj["er_target"], f"{path}.er_target", min_value=100.0, max_value=400.0
    )
    substat_targets = _require_str_tuple(
        obj["substat_targets"], f"{path}.substat_targets", min_len=1
    )

    benchmarks: list[StatBenchmark] = []
    if "stat_benchmarks" in obj:
        bench_raw = _require_list(obj["stat_benchmarks"], f"{path}.stat_benchmarks")
        for idx, item in enumerate(bench_raw):
            b_path = f"{path}.stat_benchmarks[{idx}]"
            b_obj = _require_object(item, b_path, required=("stat", "min_value"))
            stat = _require_str(b_obj["stat"], f"{b_path}.stat")
            min_value = _require_float(b_obj["min_value"], f"{b_path}.min_value", min_value=0.0)
            benchmarks.append(StatBenchmark(stat=stat, min_value=min_value))

    return MetaStopPoints(
        target_level=target_level,
        talent_priority=tuple(talent_priority),
        talent_targets=talent_targets,
        er_target=er_target,
        substat_targets=substat_targets,
        stat_benchmarks=tuple(benchmarks),
    )


def _parse_set_option(raw: Any, path: str) -> ArtifactSetOption:
    obj = _require_object(raw, path, required=("pieces",), optional=("notes",))
    pieces_raw = _require_list(obj["pieces"], f"{path}.pieces", min_len=1, max_len=2)
    pieces: list[ArtifactSetPiece] = []
    for idx, item in enumerate(pieces_raw):
        p_path = f"{path}.pieces[{idx}]"
        p_obj = _require_object(item, p_path, required=("set_name", "count"))
        set_name = _require_str(p_obj["set_name"], f"{p_path}.set_name")
        count = _require_int(p_obj["count"], f"{p_path}.count")
        if count not in (2, 4):
            raise MetaSchemaError(f"{p_path}.count: must be 2 or 4")
        pieces.append(ArtifactSetPiece(set_name=set_name, count=count))
    if sum(piece.count for piece in pieces) != 4:
        raise MetaSchemaError(f"{path}.pieces: piece counts must sum to 4")
    notes = _require_str(obj["notes"], f"{path}.notes", allow_empty=True) if "notes" in obj else ""
    return ArtifactSetOption(pieces=tuple(pieces), notes=notes)


def _parse_main_stats(raw: Any, path: str) -> MetaMainStats:
    obj = _require_object(raw, path, required=("sands", "goblet", "circlet"))
    return MetaMainStats(
        sands=_require_str_tuple(obj["sands"], f"{path}.sands", min_len=1),
        goblet=_require_str_tuple(obj["goblet"], f"{path}.goblet", min_len=1),
        circlet=_require_str_tuple(obj["circlet"], f"{path}.circlet", min_len=1),
    )


def _parse_weapons(raw: Any, path: str) -> tuple[MetaWeapon, ...]:
    items = _require_list(raw, path, min_len=1)
    weapons: list[MetaWeapon] = []
    prev_rank = 0
    for idx, item in enumerate(items):
        w_path = f"{path}[{idx}]"
        obj = _require_object(
            item, w_path, required=("name", "rarity", "rank"), optional=("refinement", "notes")
        )
        name = _require_str(obj["name"], f"{w_path}.name")
        rarity = _require_int(obj["rarity"], f"{w_path}.rarity")
        if rarity not in (3, 4, 5):
            raise MetaSchemaError(f"{w_path}.rarity: must be 3, 4, or 5")
        rank = _require_int(obj["rank"], f"{w_path}.rank", min_value=1)
        if rank <= prev_rank:
            raise MetaSchemaError(f"{w_path}.rank: must be unique and strictly ascending")
        prev_rank = rank
        refinement: int | None = None
        if obj.get("refinement") is not None:
            refinement = _require_int(
                obj["refinement"], f"{w_path}.refinement", min_value=1, max_value=5
            )
        notes = (
            _require_str(obj["notes"], f"{w_path}.notes", allow_empty=True)
            if "notes" in obj
            else ""
        )
        weapons.append(
            MetaWeapon(name=name, rarity=rarity, rank=rank, refinement=refinement, notes=notes)
        )
    return tuple(weapons)


def _parse_character(raw: Any, path: str) -> MetaCharacter:
    obj = _require_object(
        raw,
        path,
        required=(
            "name",
            "tier",
            "role",
            "key_constellations",
            "stop_points",
            "recommended_sets",
            "main_stats",
            "ranked_weapons",
        ),
        optional=("hoyo_id",),
    )
    name = _require_str(obj["name"], f"{path}.name")
    hoyo_id: int | None = None
    if obj.get("hoyo_id") is not None:
        hoyo_id = _require_int(obj["hoyo_id"], f"{path}.hoyo_id", min_value=1)
    tier = _require_enum(obj["tier"], f"{path}.tier", VALID_TIERS)
    role = _require_enum(obj["role"], f"{path}.role", VALID_ROLES)

    const_raw = _require_list(obj["key_constellations"], f"{path}.key_constellations")
    key_constellations: list[int] = []
    prev_const = 0
    for idx, item in enumerate(const_raw):
        c = _require_int(item, f"{path}.key_constellations[{idx}]", min_value=1, max_value=6)
        if c <= prev_const:
            raise MetaSchemaError(
                f"{path}.key_constellations[{idx}]: must be unique and strictly ascending"
            )
        prev_const = c
        key_constellations.append(c)

    stop_points = _parse_stop_points(obj["stop_points"], f"{path}.stop_points")

    sets_raw = _require_list(obj["recommended_sets"], f"{path}.recommended_sets", min_len=1)
    recommended_sets = tuple(
        _parse_set_option(item, f"{path}.recommended_sets[{idx}]")
        for idx, item in enumerate(sets_raw)
    )

    main_stats = _parse_main_stats(obj["main_stats"], f"{path}.main_stats")
    ranked_weapons = _parse_weapons(obj["ranked_weapons"], f"{path}.ranked_weapons")

    return MetaCharacter(
        name=name,
        hoyo_id=hoyo_id,
        tier=tier,
        role=role,
        key_constellations=tuple(key_constellations),
        stop_points=stop_points,
        recommended_sets=recommended_sets,
        main_stats=main_stats,
        ranked_weapons=ranked_weapons,
    )


def _parse_team_slot(raw: Any, path: str) -> MetaTeamSlot:
    obj = _require_object(raw, path, required=("character", "role", "required", "substitutes"))
    character = _require_str(obj["character"], f"{path}.character")
    role = _require_enum(obj["role"], f"{path}.role", VALID_ROLES)
    required = _require_bool(obj["required"], f"{path}.required")
    substitutes = _require_str_tuple(obj["substitutes"], f"{path}.substitutes")
    return MetaTeamSlot(character=character, role=role, required=required, substitutes=substitutes)


def _parse_team(raw: Any, path: str) -> MetaTeam:
    obj = _require_object(
        raw,
        path,
        required=("key", "name", "archetype", "rank", "slots"),
        optional=("usage_pct", "mode", "notes"),
    )
    key = _require_pattern(obj["key"], f"{path}.key", TEAM_KEY_RE, "team key")
    name = _require_str(obj["name"], f"{path}.name")
    archetype = _require_str(obj["archetype"], f"{path}.archetype")
    rank = _require_int(obj["rank"], f"{path}.rank", min_value=1)

    usage_pct: float | None = None
    if obj.get("usage_pct") is not None:
        usage_pct = _require_float(
            obj["usage_pct"], f"{path}.usage_pct", min_value=0.0, max_value=100.0
        )

    mode = (
        _require_enum(obj["mode"], f"{path}.mode", VALID_TEAM_MODES) if "mode" in obj else "abyss"
    )

    slots_raw = _require_list(obj["slots"], f"{path}.slots", exact_len=4)
    slots: list[MetaTeamSlot] = []
    seen_chars: set[str] = set()
    for idx, item in enumerate(slots_raw):
        slot = _parse_team_slot(item, f"{path}.slots[{idx}]")
        fold = slot.character.casefold()
        if fold in seen_chars:
            raise MetaSchemaError(
                f"{path}.slots[{idx}].character: duplicate character {slot.character!r} in team"
            )
        seen_chars.add(fold)
        slots.append(slot)

    notes = _require_str(obj["notes"], f"{path}.notes", allow_empty=True) if "notes" in obj else ""
    return MetaTeam(
        key=key,
        name=name,
        archetype=archetype,
        rank=rank,
        usage_pct=usage_pct,
        mode=mode,
        slots=tuple(slots),
        notes=notes,
    )


def parse_meta(raw: Any) -> MetaData:
    """Validate and parse a raw ``meta.json`` mapping into ``MetaData``."""
    obj = _require_object(
        raw,
        "<root>",
        required=(
            "schema_version",
            "version",
            "generated_at",
            "game_version",
            "sources",
            "characters",
            "teams",
        ),
    )
    schema_version = _require_int(
        obj["schema_version"],
        "schema_version",
        min_value=SCHEMA_VERSION,
        max_value=SCHEMA_VERSION,
    )
    version = _require_pattern(obj["version"], "version", VERSION_RE, "version")
    generated_at = _require_datetime(obj["generated_at"], "generated_at")
    game_version = _require_str(obj["game_version"], "game_version")

    sources_raw = _require_list(obj["sources"], "sources", min_len=1)
    sources = tuple(_parse_source(item, f"sources[{idx}]") for idx, item in enumerate(sources_raw))

    chars_raw = _require_list(obj["characters"], "characters", min_len=1)
    characters: list[MetaCharacter] = []
    seen_names: set[str] = set()
    for idx, item in enumerate(chars_raw):
        char = _parse_character(item, f"characters[{idx}]")
        fold = char.name.casefold()
        if fold in seen_names:
            raise MetaSchemaError(f"characters[{idx}].name: duplicate character {char.name!r}")
        seen_names.add(fold)
        characters.append(char)

    teams_raw = _require_list(obj["teams"], "teams", min_len=1)
    teams: list[MetaTeam] = []
    seen_keys: set[str] = set()
    for idx, item in enumerate(teams_raw):
        team = _parse_team(item, f"teams[{idx}]")
        if team.key in seen_keys:
            raise MetaSchemaError(f"teams[{idx}].key: duplicate team key {team.key!r}")
        seen_keys.add(team.key)
        teams.append(team)

    return MetaData(
        schema_version=schema_version,
        version=version,
        generated_at=generated_at,
        game_version=game_version,
        sources=sources,
        characters=tuple(characters),
        teams=tuple(teams),
    )


def load_meta_file(path: Path) -> MetaData:
    """Read UTF-8 JSON from ``path`` and validate it with ``parse_meta``."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MetaSchemaError(f"{path}: {exc}") from None
    return parse_meta(raw)


_TRAVELER_IDS: frozenset[int] = frozenset({10000005, 10000007})
_TRAVELER_NAMES: frozenset[str] = frozenset({"traveler", "aether", "lumine"})
_ELEMENTS: frozenset[str] = frozenset(
    {"pyro", "hydro", "anemo", "electro", "dendro", "cryo", "geo"}
)
_TRAVELER_PAREN_RE = re.compile(r"^(traveler|aether|lumine)\s*\(([^)]+)\)$")
_TRAVELER_PREFIX_RE = re.compile(r"^([a-z]+)\s+(traveler|aether|lumine)$")

_CHARACTER_ALIASES: dict[str, str] = {
    "kazuha": "kaedehara kazuha",
    "ayaka": "kamisato ayaka",
    "ayato": "kamisato ayato",
    "itto": "arataki itto",
    "sara": "kujou sara",
    "heizou": "shikanoin heizou",
    "kokomi": "sangonomiya kokomi",
    "shinobu": "kuki shinobu",
    "raiden": "raiden shogun",
    "yae": "yae miko",
    "childe": "tartaglia",
}


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _weapon_fallback_key(name: str) -> str:
    key = _norm(name).strip("\"'“”‘’")
    return key[4:].strip() if key.startswith("the ") else key


def _parse_traveler_name(name: str) -> tuple[bool, str | None]:
    folded = _norm(name)
    if folded in _TRAVELER_NAMES:
        return True, None
    paren = _TRAVELER_PAREN_RE.fullmatch(folded)
    if paren:
        elem = paren.group(2).strip()
        return (True, elem.title()) if elem in _ELEMENTS else (True, None)
    prefixed = _TRAVELER_PREFIX_RE.fullmatch(folded)
    if prefixed and prefixed.group(1) in _ELEMENTS:
        return True, prefixed.group(1).title()
    return False, None


def _canonical_char_name(name: str) -> str:
    folded = _norm(name)
    return _CHARACTER_ALIASES.get(folded, folded)


def validate_meta_semantics(
    meta: MetaData,
    ambr_data: AmbrData | None = None,
) -> tuple[str, ...]:
    """Run semantic and optional AmbrData cross-checks on a parsed ``MetaData``.

    Returns a tuple of human-readable issue strings (empty when valid).
    """
    issues: list[str] = []

    char_canon_names = {
        _canonical_char_name(mc.name)
        for mc in meta.characters
        if not _parse_traveler_name(mc.name)[0]
    }
    has_traveler = any(_parse_traveler_name(mc.name)[0] for mc in meta.characters)

    for team in meta.teams:
        for slot in team.slots:
            is_trav, _ = _parse_traveler_name(slot.character)
            resolved = (
                has_traveler
                if is_trav
                else _canonical_char_name(slot.character) in char_canon_names
            )
            if not resolved:
                issues.append(
                    f"Team {team.key!r} slot character {slot.character!r} "
                    "is missing from characters[]."
                )

    if len(meta.teams) >= 3 and len({team.rank for team in meta.teams}) <= 1:
        issues.append(
            f"Teams have degenerate identical rank ({meta.teams[0].rank}); "
            f"expected distinct ranks across {len(meta.teams)} teams."
        )

    meta_weapon_names = {_norm(mw.name) for mc in meta.characters for mw in mc.ranked_weapons}
    ambr_weapon_names: set[str] = set()
    ambr_set_names: set[str] = set()
    exact_weapons: dict[str, list[AmbrWeapon]] = {}
    no_the_weapons: dict[str, list[AmbrWeapon]] = {}
    avatars_by_canon: dict[str, list[AmbrAvatar]] = {}
    traveler_avatars: list[AmbrAvatar] = []

    if ambr_data is not None:
        for aw in ambr_data.weapons.values():
            key = _norm(aw.name)
            ambr_weapon_names.add(key)
            exact_weapons.setdefault(key, []).append(aw)
            stripped = _weapon_fallback_key(aw.name)
            no_the_weapons.setdefault(stripped, []).append(aw)
        for aset in ambr_data.artifact_sets.values():
            ambr_set_names.add(_norm(aset.name))
        for av in ambr_data.avatars.values():
            if av.id in _TRAVELER_IDS or _parse_traveler_name(av.name)[0]:
                traveler_avatars.append(av)
            else:
                avatars_by_canon.setdefault(_canonical_char_name(av.name), []).append(av)

    known_weapon_names = meta_weapon_names | ambr_weapon_names

    def lookup_weapons(name: str) -> list[AmbrWeapon]:
        key = _norm(name)
        if key in exact_weapons:
            return exact_weapons[key]
        stripped = _weapon_fallback_key(name)
        hits = no_the_weapons.get(stripped, ())
        return list(hits) if len(hits) == 1 else []

    for mc in meta.characters:
        for opt in mc.recommended_sets:
            for piece in opt.pieces:
                set_fold = _norm(piece.set_name)
                if set_fold in known_weapon_names:
                    issues.append(
                        f"{mc.name}: recommended_sets contains weapon name {piece.set_name!r}."
                    )
                elif ambr_data is not None and set_fold not in ambr_set_names:
                    issues.append(
                        f"{mc.name}: unknown artifact set {piece.set_name!r} (not in AmbrData)."
                    )

        if ambr_data is None:
            continue

        is_trav, _ = _parse_traveler_name(mc.name)
        expected_av: AmbrAvatar | None = None
        if mc.hoyo_id is not None:
            id_av = ambr_data.avatars.get(mc.hoyo_id)
            if id_av is None:
                issues.append(f"{mc.name}: hoyo_id {mc.hoyo_id} not found in AmbrData.")
            else:
                id_is_trav = id_av.id in _TRAVELER_IDS or _parse_traveler_name(id_av.name)[0]
                if is_trav:
                    if not id_is_trav:
                        issues.append(
                            f"{mc.name}: hoyo_id {mc.hoyo_id} belongs to "
                            f"{id_av.name!r} in AmbrData."
                        )
                    else:
                        expected_av = id_av
                elif _canonical_char_name(id_av.name) != _canonical_char_name(mc.name):
                    issues.append(
                        f"{mc.name}: hoyo_id {mc.hoyo_id} belongs to {id_av.name!r} in AmbrData."
                    )

        if expected_av is None:
            if is_trav:
                expected_av = traveler_avatars[0] if traveler_avatars else None
            else:
                matches = avatars_by_canon.get(_canonical_char_name(mc.name), ())
                if matches:
                    expected_av = matches[0]
                else:
                    issues.append(f"Unknown character {mc.name!r} (not in AmbrData).")

        for mw in mc.ranked_weapons:
            weapon_matches = lookup_weapons(mw.name)
            if not weapon_matches:
                issues.append(f"{mc.name}: unknown ranked weapon {mw.name!r} (not in AmbrData).")
                continue
            if expected_av is not None:
                expected_wt = expected_av.weapon_type.casefold()
                if not any(
                    aw.weapon_type.casefold() == expected_wt and aw.rarity == mw.rarity
                    for aw in weapon_matches
                ):
                    type_matches = [
                        aw for aw in weapon_matches if aw.weapon_type.casefold() == expected_wt
                    ]
                    if not type_matches:
                        got_types = ", ".join(sorted({aw.weapon_type for aw in weapon_matches}))
                        issues.append(
                            f"{mc.name}: weapon {mw.name!r} has type {got_types}, "
                            f"expected {expected_av.weapon_type}."
                        )
                    else:
                        got_rarities = ", ".join(
                            str(r) for r in sorted({aw.rarity for aw in type_matches})
                        )
                        issues.append(
                            f"{mc.name}: weapon {mw.name!r} has rarity {mw.rarity}*, "
                            f"expected {got_rarities}* in AmbrData."
                        )

    return tuple(issues)
