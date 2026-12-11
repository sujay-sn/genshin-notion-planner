"""Exploration: the account's numbers, and what changed since the last run.

Pure: no network, filesystem or clock. The CLI keeps the previous run's numbers
in ``.cache/exploration/`` and passes both runs in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from gplanner.models import (
    OCULUS_KINDS,
    AreaProgress,
    ChestCounts,
    ExplorationStats,
    Offering,
    RegionExploration,
)

# Changes smaller than this (in percent) are rounding noise, not progress.
_MIN_PERCENT_CHANGE = 0.05


@dataclass(frozen=True)
class PercentChange:
    region: str
    area: str | None  # None for the region as a whole
    before: float
    after: float


@dataclass(frozen=True)
class ExplorationChanges:
    since_utc: str
    chests_opened: int
    oculi: tuple[tuple[str, int], ...]  # (kind, gained), only kinds that went up
    achievements: int
    percents: tuple[PercentChange, ...]

    @property
    def empty(self) -> bool:
        return not (self.chests_opened or self.oculi or self.achievements or self.percents)


def exploration_to_dict(stats: ExplorationStats) -> dict[str, Any]:
    """The cache and snapshot shape of the account's numbers."""
    return {
        "achievements": stats.achievements,
        "waypoints": stats.waypoints,
        "domains": stats.domains,
        "chests": {
            "common": stats.chests.common,
            "exquisite": stats.chests.exquisite,
            "precious": stats.chests.precious,
            "luxurious": stats.chests.luxurious,
            "remarkable": stats.chests.remarkable,
            "total": stats.chests.total,
        },
        "oculi": [{"kind": kind, "count": count} for kind, count in stats.oculi],
        "regions": [
            {
                "id": r.region_id,
                "parent_id": r.parent_id,
                "name": r.name,
                "explored": r.explored,
                "icon": r.icon,
                "background": r.background,
                "offerings": [{"name": o.name, "level": o.level} for o in r.offerings],
                "areas": [{"name": a.name, "explored": a.explored} for a in r.areas],
            }
            for r in stats.regions
        ],
    }


def exploration_from_dict(raw: Mapping[str, Any]) -> ExplorationStats | None:
    """Read back what ``exploration_to_dict`` wrote. ``None`` if it doesn't fit."""
    try:
        chests = raw["chests"]
        oculi = {str(o["kind"]): int(o["count"]) for o in raw["oculi"]}
        regions = tuple(
            RegionExploration(
                region_id=int(r["id"]),
                parent_id=int(r["parent_id"]),
                name=str(r["name"]),
                explored=float(r["explored"]),
                offerings=tuple(Offering(str(o["name"]), int(o["level"])) for o in r["offerings"]),
                areas=tuple(AreaProgress(str(a["name"]), float(a["explored"])) for a in r["areas"]),
                icon=str(r.get("icon", "")),
                background=str(r.get("background", "")),
            )
            for r in raw["regions"]
        )
        return ExplorationStats(
            regions=regions,
            oculi=tuple((kind, oculi.get(kind, 0)) for kind in OCULUS_KINDS),
            chests=ChestCounts(
                common=int(chests["common"]),
                exquisite=int(chests["exquisite"]),
                precious=int(chests["precious"]),
                luxurious=int(chests["luxurious"]),
                remarkable=int(chests["remarkable"]),
            ),
            achievements=int(raw["achievements"]),
            waypoints=int(raw["waypoints"]),
            domains=int(raw["domains"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def exploration_changes(
    previous: ExplorationStats | None,
    current: ExplorationStats,
    *,
    previous_at_utc: str | None,
) -> ExplorationChanges | None:
    """What went up between two runs. ``None`` when there's no earlier run to compare."""
    if previous is None or previous_at_utc is None:
        return None
    oculi = tuple(
        (kind, current.oculus(kind) - previous.oculus(kind))
        for kind in OCULUS_KINDS
        if current.oculus(kind) > previous.oculus(kind)
    )
    percents: list[PercentChange] = []
    before_regions = {r.region_id: r for r in previous.regions}
    for region in current.regions:
        old = before_regions.get(region.region_id)
        if old is None:
            continue
        if region.explored - old.explored >= _MIN_PERCENT_CHANGE:
            percents.append(PercentChange(region.name, None, old.explored, region.explored))
        old_areas = {a.name: a.explored for a in old.areas}
        for area in region.areas:
            before = old_areas.get(area.name)
            if before is not None and area.explored - before >= _MIN_PERCENT_CHANGE:
                percents.append(PercentChange(region.name, area.name, before, area.explored))
    return ExplorationChanges(
        since_utc=previous_at_utc,
        chests_opened=max(current.chests.total - previous.chests.total, 0),
        oculi=oculi,
        achievements=max(current.achievements - previous.achievements, 0),
        percents=tuple(percents),
    )


def changes_to_dict(changes: ExplorationChanges | None) -> dict[str, Any] | None:
    if changes is None:
        return None
    return {
        "since_utc": changes.since_utc,
        "chests_opened": changes.chests_opened,
        "oculi": [{"kind": kind, "gained": gained} for kind, gained in changes.oculi],
        "achievements": changes.achievements,
        "percents": [
            {"region": p.region, "area": p.area, "before": p.before, "after": p.after}
            for p in changes.percents
        ],
    }
