"""Material classification (DESIGN.md section 5).

Each calculator material gets a type, a source, farm days and a resin cost,
from the first of these that knows it:

1. ``data/domain_schedule.yaml``: talent books and weapon materials, by name.
2. The map's label tree: local specialties, by game item ID. Enemy and boss
   categories carry no item ID, so the map can't name those materials.
3. ``data/material_overrides.yaml``: anything else, by name.
4. Otherwise ``Unclassified``, which the caller flags.

Pure apart from reading the two YAML files: no network calls, no date math.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from gplanner.config import project_root
from gplanner.models import (
    UNCLASSIFIED,
    AmbrData,
    ArtifactDomain,
    BatchMaterialSource,
    MapData,
    Material,
    MaterialCost,
)

DAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SUNDAY = "Sun"  # every domain is open on Sunday (DESIGN.md section 7)

TALENT_BOOK = "Talent book"
WEAPON_MATERIAL = "Weapon material"
LOCAL_SPECIALTY = "Local specialty"
DOMAIN_RESIN = 20
SPECIALTY_GROUP = "Local Specialties"

# Talent books come in three tiers with one naming pattern in every region.
TALENT_BOOK_TIERS = ("Teachings of {}", "Guide to {}", "Philosophies of {}")


class DataFileError(ValueError):
    """A data/*.yaml file is malformed. The message names the file and entry."""


def default_data_dir() -> Path:
    return project_root() / "data"


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _days(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise DataFileError(f"{where}: days must be a non-empty list like [Mon, Thu]")
    unknown = [day for day in value if day not in DAYS]
    if unknown:
        raise DataFileError(f"{where}: unknown days {unknown}; use {', '.join(DAYS)}")
    with_sunday = {*value, SUNDAY}
    return tuple(day for day in DAYS if day in with_sunday)


def _text(entry: Mapping[str, Any], field: str, where: str, *, required: bool = True) -> str:
    value = entry.get(field)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise DataFileError(f"{where}: {field} must be a non-empty string")
    return value.strip()


def _load_yaml(path: Path) -> Mapping[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DataFileError(f"{path.name}: {exc}") from None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise DataFileError(f"{path.name}: expected a mapping at the top level")
    return raw


# Domain schedule


@dataclass(frozen=True)
class DomainFamily:
    family: str
    kind: str  # TALENT_BOOK or WEAPON_MATERIAL
    region: str
    domain: str
    days: tuple[str, ...]  # including Sunday
    names: tuple[str, ...]


@dataclass(frozen=True)
class DomainSchedule:
    families: tuple[DomainFamily, ...]

    def find(self, name: str) -> DomainFamily | None:
        key = _key(name)
        for family in self.families:
            if key in (_key(n) for n in family.names):
                return family
        return None


def parse_domain_schedule(
    raw: Mapping[str, Any], source: str = "domain_schedule.yaml"
) -> DomainSchedule:
    families: list[DomainFamily] = []
    seen: dict[str, str] = {}
    for section, kind in (("talent_books", TALENT_BOOK), ("weapon_materials", WEAPON_MATERIAL)):
        entries = raw.get(section) or []
        if not isinstance(entries, list):
            raise DataFileError(f"{source}: {section} must be a list")
        for index, entry in enumerate(entries):
            where = f"{source}: {section}[{index}]"
            if not isinstance(entry, dict):
                raise DataFileError(f"{where}: expected a mapping")
            family = _text(entry, "family", where)
            if kind == TALENT_BOOK:
                names = tuple(tier.format(family) for tier in TALENT_BOOK_TIERS)
            else:
                listed = entry.get("names")
                if not isinstance(listed, list) or not all(isinstance(n, str) for n in listed):
                    raise DataFileError(f"{where}: names must be a list of item names")
                names = tuple(listed)
            for name in names:
                if _key(name) in seen:
                    raise DataFileError(f"{where}: {name!r} is also in {seen[_key(name)]}")
                seen[_key(name)] = where
            families.append(
                DomainFamily(
                    family=family,
                    kind=kind,
                    region=_text(entry, "region", where),
                    domain=_text(entry, "domain", where),
                    days=_days(entry.get("days"), where),
                    names=names,
                )
            )
    return DomainSchedule(tuple(families))


def load_domain_schedule(path: Path) -> DomainSchedule:
    return parse_domain_schedule(_load_yaml(path), path.name)


# Overrides


@dataclass(frozen=True)
class Override:
    names: tuple[str, ...]
    type: str
    source: str = ""
    region: str | None = None
    farm_days: tuple[str, ...] = ()
    resin_cost: int | None = None
    map_link: str | None = None


@dataclass(frozen=True)
class Overrides:
    entries: tuple[Override, ...] = ()

    def find(self, name: str) -> Override | None:
        key = _key(name)
        for entry in self.entries:
            if key in (_key(n) for n in entry.names):
                return entry
        return None


def parse_overrides(raw: Mapping[str, Any], source: str = "material_overrides.yaml") -> Overrides:
    entries = raw.get("overrides") or []
    if not isinstance(entries, list):
        raise DataFileError(f"{source}: overrides must be a list")
    parsed: list[Override] = []
    seen: dict[str, str] = {}
    for index, entry in enumerate(entries):
        where = f"{source}: overrides[{index}]"
        if not isinstance(entry, dict):
            raise DataFileError(f"{where}: expected a mapping")
        names = entry.get("names")
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise DataFileError(f"{where}: names must be a non-empty list of item names")
        for name in names:
            if _key(name) in seen:
                raise DataFileError(f"{where}: {name!r} is also in {seen[_key(name)]}")
            seen[_key(name)] = where
        resin = entry.get("resin_cost")
        if resin is not None and (not isinstance(resin, int) or resin < 0):
            raise DataFileError(f"{where}: resin_cost must be a whole number")
        days = entry.get("farm_days")
        parsed.append(
            Override(
                names=tuple(names),
                type=_text(entry, "type", where),
                source=_text(entry, "source", where, required=False),
                region=_text(entry, "region", where, required=False) or None,
                farm_days=_days(days, where) if days is not None else (),
                resin_cost=resin,
                map_link=_text(entry, "map_link", where, required=False) or None,
            )
        )
    return Overrides(tuple(parsed))


def load_overrides(path: Path) -> Overrides:
    return parse_overrides(_load_yaml(path), path.name)


# Artifact domains


@dataclass(frozen=True)
class ArtifactDomainMap:
    domains: tuple[ArtifactDomain, ...] = ()

    def find(self, set_name: str) -> ArtifactDomain | None:
        key = _key(set_name)
        if not key:
            return None
        for entry in self.domains:
            if key in (_key(s) for s in entry.sets):
                return entry
        return None


def parse_artifact_domains(
    raw: Mapping[str, Any], source: str = "artifact_domains.yaml"
) -> ArtifactDomainMap:
    entries = raw.get("domains") or []
    if not isinstance(entries, list):
        raise DataFileError(f"{source}: domains must be a list")
    parsed: list[ArtifactDomain] = []
    seen: dict[str, str] = {}
    for index, entry in enumerate(entries):
        where = f"{source}: domains[{index}]"
        if not isinstance(entry, dict):
            raise DataFileError(f"{where}: expected a mapping")
        domain = _text(entry, "domain", where)
        region = _text(entry, "region", where, required=False) or None
        sets = entry.get("sets")
        if (
            not isinstance(sets, list)
            or not sets
            or not all(isinstance(s, str) and s.strip() for s in sets)
        ):
            raise DataFileError(f"{where}: sets must be a non-empty list of set names")
        cleaned_sets = tuple(s.strip() for s in sets)
        for set_name in cleaned_sets:
            k = _key(set_name)
            if k in seen:
                raise DataFileError(f"{where}: {set_name!r} is also in {seen[k]}")
            seen[k] = where
        parsed.append(ArtifactDomain(domain=domain, region=region, sets=cleaned_sets))
    return ArtifactDomainMap(tuple(parsed))


def load_artifact_domains(path: Path) -> ArtifactDomainMap:
    return parse_artifact_domains(_load_yaml(path), path.name)


# Classification


def _with_sunday(days: Sequence[str]) -> tuple[str, ...]:
    if not days:
        return ()
    with_sun = {*days, SUNDAY}
    return tuple(day for day in DAYS if day in with_sun)


def _classify_base(
    cost: MaterialCost,
    schedule: DomainSchedule,
    map_data: MapData | None,
    overrides: Overrides,
    batch_sources: Mapping[int, BatchMaterialSource] | None,
    ambr_data: AmbrData | None,
) -> Material:
    family = schedule.find(cost.name)
    if family is not None:
        return Material(
            item_id=cost.item_id,
            name=cost.name,
            type=family.kind,
            source=family.domain,
            region=family.region,
            farm_days=family.days,
            resin_cost=DOMAIN_RESIN,
        )

    label = map_data.label_for_item(cost.item_id) if map_data else None
    if label is not None and label.group == SPECIALTY_GROUP:
        return Material(
            item_id=cost.item_id,
            name=cost.name,
            type=LOCAL_SPECIALTY,
            source=f"Map: {label.name}",
            region=label.region,
            farm_days=DAYS,
            resin_cost=0,
            spawn_points=label.point_count,
            map_link=label.route_url,
        )

    override = overrides.find(cost.name)
    if override is not None:
        return Material(
            item_id=cost.item_id,
            name=cost.name,
            type=override.type,
            source=override.source,
            region=override.region,
            farm_days=override.farm_days,
            resin_cost=override.resin_cost,
            map_link=override.map_link,
        )

    ambr_domain = ambr_data.domains_by_item.get(cost.item_id) if ambr_data else None
    batch = batch_sources.get(cost.item_id) if batch_sources else None
    if batch is not None:
        if batch.material_source == "MT_DUNGEON":
            kind = (
                ambr_domain.kind
                if ambr_domain is not None
                else (
                    TALENT_BOOK
                    if cost.name.startswith(("Teachings of ", "Guide to ", "Philosophies of "))
                    else WEAPON_MATERIAL
                )
            )
            raw_days = (
                ambr_domain.days
                if (ambr_domain is not None and ambr_domain.days)
                else batch.drop_days
            )
            return Material(
                item_id=cost.item_id,
                name=cost.name,
                type=kind,
                source=batch.domain_name or (ambr_domain.name if ambr_domain else ""),
                region=ambr_domain.region if ambr_domain else None,
                farm_days=_with_sunday(raw_days),
                resin_cost=DOMAIN_RESIN,
            )
        if batch.material_source == "MT_WEEKLY_DUNGEON":
            return Material(
                item_id=cost.item_id,
                name=cost.name,
                type="Weekly boss drop",
                source=batch.monster_name or "",
                farm_days=DAYS,
                resin_cost=60,
            )
        if batch.material_source == "MT_MONSTER":
            if 112_000 <= cost.item_id < 113_000:
                is_boss = False
            elif 113_000 <= cost.item_id < 114_000:
                is_boss = True
            else:
                is_boss = bool(batch.monster_icon)
            return Material(
                item_id=cost.item_id,
                name=cost.name,
                type="Boss drop" if is_boss else "Common enemy drop",
                source=batch.monster_name or "",
                farm_days=DAYS,
                resin_cost=40 if is_boss else 0,
            )
        if batch.material_source == "MT_WORLD":
            return Material(
                item_id=cost.item_id,
                name=cost.name,
                type=LOCAL_SPECIALTY,
                source=f"Map: {cost.name}",
                farm_days=DAYS,
                resin_cost=0,
                map_link=batch.map_url,
            )

    if ambr_domain is not None:
        return Material(
            item_id=cost.item_id,
            name=cost.name,
            type=ambr_domain.kind,
            source=ambr_domain.name,
            region=ambr_domain.region,
            farm_days=ambr_domain.days,
            resin_cost=DOMAIN_RESIN,
        )

    return Material(item_id=cost.item_id, name=cost.name, type=UNCLASSIFIED)


def classify(
    cost: MaterialCost,
    schedule: DomainSchedule,
    map_data: MapData | None,
    overrides: Overrides,
    *,
    batch_sources: Mapping[int, BatchMaterialSource] | None = None,
    ambr_data: AmbrData | None = None,
    owned_by_item: Mapping[int, int] | None = None,
) -> Material:
    material = _classify_base(cost, schedule, map_data, overrides, batch_sources, ambr_data)
    owned = owned_by_item.get(cost.item_id) if owned_by_item is not None else None
    if cost.icon is not None or owned is not None:
        material = replace(
            material,
            icon=cost.icon if cost.icon is not None else material.icon,
            owned=owned if owned is not None else material.owned,
        )
    return material


def classify_all(
    costs: Iterable[MaterialCost],
    schedule: DomainSchedule,
    map_data: MapData | None,
    overrides: Overrides,
    *,
    batch_sources: Mapping[int, BatchMaterialSource] | None = None,
    ambr_data: AmbrData | None = None,
    owned_by_item: Mapping[int, int] | None = None,
) -> dict[int, Material]:
    """Each distinct material once, by item ID."""
    materials: dict[int, Material] = {}
    for cost in costs:
        if cost.item_id not in materials:
            materials[cost.item_id] = classify(
                cost,
                schedule,
                map_data,
                overrides,
                batch_sources=batch_sources,
                ambr_data=ambr_data,
                owned_by_item=owned_by_item,
            )
    return materials


def map_hint(map_data: MapData | None, hoyo_ids: Sequence[int]) -> str:
    """The map's enemy categories for these characters, to help write an override.

    The map links each character to their enemies and boss, but not to which
    material each one drops, so this is a hint, not a classification.
    """
    if map_data is None:
        return ""
    names: list[str] = []
    for hoyo_id in hoyo_ids:
        for label_id in map_data.character_labels.get(hoyo_id, ()):
            label = map_data.labels.get(label_id)
            if label and label.group != SPECIALTY_GROUP and label.name and label.name not in names:
                names.append(label.name)
    return ", ".join(names)
