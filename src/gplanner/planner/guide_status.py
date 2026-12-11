"""Which guide videos the account's own numbers prove done. Pure: no I/O, no clock.

HoYoLAB gives area percentages and oculus counts, never which quest or chest is
finished. So a video is only marked done here when those numbers settle it:

- **Oculus routes:** once the account holds at least as many of an element as all
  tracked routes for it add up to (Cryoculi: 140 + 90), every one of those routes
  is done. Short of that, nothing is, because the count doesn't say which ones.
- **Chest routes:** done when every sub-area the title names is at 100%.
- **A whole playlist:** when every area the playlist covers is at 100%, its
  exploration videos are done. Achievements and local legends don't move the
  percentage, so they're left to you.

A playlist covers the areas its chest routes name. The region's areas that no
playlist names go to its oldest playlist, since a new version adds new map
areas and its own chest routes name them (7.2 names Novokitezhgrad and Wingspan
Peak, so 7.0 gets the rest of Snezhnaya). Your own ticks always win over all of
this; the app applies them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from gplanner.guides import GuideMatch, GuidesData
from gplanner.models import ExplorationStats, RegionExploration

FULL = 100.0
NOT_EXPLORATION = frozenset({"achievement", "local_legend"})


@dataclass(frozen=True)
class OculusProgress:
    element: str
    collected: int
    tracked_total: int
    routes: int

    @property
    def complete(self) -> bool:
        return self.collected >= self.tracked_total


@dataclass(frozen=True)
class GuideFacts:
    auto_done: Mapping[str, str]  # video_id -> why it's done
    oculi: tuple[OculusProgress, ...]
    playlist_areas: Mapping[str, tuple[str, ...]]  # playlist_id -> area names it covers
    unmatched_areas: tuple[str, ...]  # "Region: Name" from titles HoYoLAB doesn't list


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _version_key(version: str | None) -> tuple[int, int]:
    if not version:
        return (0, 0)
    major, _, minor = version.partition(".")
    return (int(major or 0), int(minor or 0))


def _join(names: Iterable[str]) -> str:
    items = list(names)
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _oculus_label(element: str) -> str:
    # cryoculus -> Cryoculi
    return element[:-2].capitalize() + "i" if element.endswith("us") else element.capitalize()


def guide_facts(guides: GuidesData, stats: ExplorationStats | None) -> GuideFacts:
    live = [m for m in guides.videos if not m.dropped]
    regions: dict[str, RegionExploration] = {}
    if stats is not None:
        regions = {_key(r.name): r for r in stats.regions}

    def areas_of(region: str | None) -> dict[str, tuple[str, float]]:
        r = regions.get(_key(region)) if region else None
        return {} if r is None else {_key(a.name): (a.name, a.explored) for a in r.areas}

    # Which areas each playlist covers.
    by_playlist: dict[str, list[GuideMatch]] = {}
    for m in live:
        by_playlist.setdefault(m.playlist_id, []).append(m)
    unmatched: list[str] = []
    playlist_areas: dict[str, tuple[str, ...]] = {}
    by_region: dict[str, list[str]] = {}
    for pid, videos in by_playlist.items():
        region = videos[0].region
        if region:
            by_region.setdefault(_key(region), []).append(pid)
    for pids in by_region.values():
        region_name = by_playlist[pids[0]][0].region
        known = areas_of(region_name)
        claimed: set[str] = set()
        ordered = sorted(pids, key=lambda p: _version_key(by_playlist[p][0].version), reverse=True)
        named_per: dict[str, list[str]] = {}
        for pid in ordered:
            named: list[str] = []
            for m in by_playlist[pid]:
                if m.kind != "chest_route":
                    continue
                for area in m.sub_areas:
                    k = _key(area)
                    if k not in known:
                        label = f"{region_name}: {area}"
                        if known and label not in unmatched:
                            unmatched.append(label)
                        continue
                    if k not in claimed:
                        claimed.add(k)
                        named.append(k)
            named_per[pid] = named
        if known:
            oldest = ordered[-1]
            named_per[oldest] += [k for k in known if k not in claimed]
        for pid in ordered:
            playlist_areas[pid] = tuple(known[k][0] for k in named_per[pid] if k in known)

    auto: dict[str, str] = {}

    # Oculus routes, all or nothing per element.
    oculi: list[OculusProgress] = []
    if stats is not None:
        routes_by_element: dict[str, list[GuideMatch]] = {}
        for m in live:
            if m.oculus is not None:
                routes_by_element.setdefault(m.oculus.element, []).append(m)
        for element, routes in routes_by_element.items():
            progress = OculusProgress(
                element=element,
                collected=stats.oculus(element),
                tracked_total=sum(r.oculus.count for r in routes if r.oculus is not None),
                routes=len(routes),
            )
            oculi.append(progress)
            if progress.complete:
                reason = (
                    f"{progress.collected} of {progress.tracked_total} "
                    f"{_oculus_label(element)} collected"
                )
                for r in routes:
                    auto.setdefault(r.video_id, reason)

    # Chest routes whose named sub-areas are all at 100%.
    for m in live:
        if m.kind != "chest_route" or not m.sub_areas:
            continue
        known = areas_of(m.region)
        found = [known[_key(a)] for a in m.sub_areas if _key(a) in known]
        if len(found) == len(m.sub_areas) and all(pct >= FULL for _, pct in found):
            auto.setdefault(m.video_id, f"{_join(n for n, _ in found)} at 100%")

    # Whole playlists whose areas are all at 100%.
    for pid, videos in by_playlist.items():
        names = playlist_areas.get(pid, ())
        known = areas_of(videos[0].region)
        if not names:
            continue
        if all(known[_key(n)][1] >= FULL for n in names):
            where = f"{videos[0].region} {videos[0].version}".strip()
            for m in videos:
                if m.kind not in NOT_EXPLORATION:
                    auto.setdefault(m.video_id, f"every {where} area at 100%")

    return GuideFacts(
        auto_done=auto,
        oculi=tuple(sorted(oculi, key=lambda o: o.element)),
        playlist_areas=playlist_areas,
        unmatched_areas=tuple(unmatched),
    )
