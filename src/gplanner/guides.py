"""Reads ``guides.json``, what the guides-match workflow found each guide video covers.

The file is checked as strictly as ``meta.json``: a malformed one is refused whole
rather than half-used. Reading it needs no network; it sits next to ``meta.json``
in ``meta-n8n/output/``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from gplanner.config import project_root
from gplanner.models import OCULUS_KINDS

GUIDES_SCHEMA_VERSION = 1
GUIDE_KINDS: tuple[str, ...] = (
    "world_quest",
    "puzzle",
    "achievement",
    "chest_route",
    "oculus_route",
    "shrine",
    "collectible",
    "local_legend",
    "unlock",
    "other",
)
MATCHED_BY: tuple[str, ...] = ("plain", "llm", "none")
PREREQ_FROM: tuple[str | None, ...] = ("description", "llm", None)
DROPPED_REASONS: tuple[str | None, ...] = ("archon", None)

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
AMBER_VERSION_RE = re.compile(r"^[0-9a-f]{12}$")
GAME_VERSION_RE = re.compile(r"^\d+\.\d+$")

MAX_VIDEOS = 2000
MAX_SUB_AREAS = 12
MAX_TEXT = 300


class GuidesError(ValueError):
    """``guides.json`` is missing, unreadable or doesn't match its schema."""


@dataclass(frozen=True)
class GuideQuest:
    chapter_id: int
    story_id: int | None


@dataclass(frozen=True)
class GuideOculus:
    element: str
    count: int


@dataclass(frozen=True)
class GuideMatch:
    video_id: str
    playlist_id: str
    version: str | None
    region: str | None
    title: str
    kind: str
    quests: tuple[GuideQuest, ...]
    series: str | None
    achievement_ids: tuple[int, ...]
    sub_areas: tuple[str, ...]
    oculus: GuideOculus | None
    prereq_video_ids: tuple[str, ...]
    prereq_from: str | None
    dropped_reason: str | None
    matched_by: str

    @property
    def dropped(self) -> bool:
        return self.dropped_reason is not None


@dataclass(frozen=True)
class GuidesData:
    generated_at: datetime
    amber_version: str
    min_version: str
    videos: tuple[GuideMatch, ...]

    def by_video(self) -> dict[str, GuideMatch]:
        return {m.video_id: m for m in self.videos}


def default_guides_path() -> Path:
    return project_root() / "meta-n8n" / "output" / "guides.json"


def _fail(path: str, message: str) -> GuidesError:
    return GuidesError(f"guides.json {path}: {message}")


def _obj(value: Any, path: str, keys: Sequence[str]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _fail(path, "must be an object")
    missing = [k for k in keys if k not in value]
    extra = sorted(set(value) - set(keys))
    if missing:
        raise _fail(path, f"missing {', '.join(missing)}")
    if extra:
        raise _fail(path, f"unexpected {', '.join(extra)}")
    return value


def _int(value: Any, path: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _fail(path, f"must be an integer of at least {minimum}")
    return value


def _str(
    value: Any, path: str, max_len: int = MAX_TEXT, pattern: re.Pattern[str] | None = None
) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise _fail(path, f"must be text of 1 to {max_len} characters")
    if pattern is not None and not pattern.match(value):
        raise _fail(path, f"{value!r} doesn't match {pattern.pattern}")
    return value


def _opt_str(value: Any, path: str, pattern: re.Pattern[str] | None = None) -> str | None:
    return None if value is None else _str(value, path, pattern=pattern)


def _choice(value: Any, path: str, allowed: Sequence[Any]) -> Any:
    if value not in allowed:
        raise _fail(path, f"{value!r} is not one of {list(allowed)!r}")
    return value


def _list(value: Any, path: str, max_items: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > max_items:
        raise _fail(path, f"must be a list of at most {max_items}")
    return value


def _timestamp(value: Any, path: str) -> datetime:
    text = _str(value, path, 40)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _fail(path, f"{text!r} is not a timestamp") from exc
    if parsed.tzinfo is None:
        raise _fail(path, "needs a time zone")
    return parsed


VIDEO_KEYS = (
    "video_id",
    "playlist_id",
    "version",
    "region",
    "title",
    "changed_at",
    "kind",
    "quests",
    "series",
    "achievement_ids",
    "sub_areas",
    "oculus",
    "prereq_video_ids",
    "prereq_from",
    "dropped_reason",
    "matched_by",
)


def _quest(raw: Any, path: str) -> GuideQuest:
    q = _obj(raw, path, ("chapter_id", "story_id"))
    story = q["story_id"]
    return GuideQuest(
        chapter_id=_int(q["chapter_id"], f"{path}.chapter_id"),
        story_id=None if story is None else _int(story, f"{path}.story_id"),
    )


def _unique(values: tuple[Any, ...], path: str) -> tuple[Any, ...]:
    if len(set(values)) != len(values):
        raise _fail(path, "has duplicates")
    return values


def _video(raw: Any, path: str) -> GuideMatch:
    v = _obj(raw, path, VIDEO_KEYS)
    _timestamp(v["changed_at"], f"{path}.changed_at")
    quests = tuple(
        _quest(q, f"{path}.quests[{i}]")
        for i, q in enumerate(_list(v["quests"], f"{path}.quests", 20))
    )
    achievements = _unique(
        tuple(
            _int(a, f"{path}.achievement_ids[{i}]")
            for i, a in enumerate(_list(v["achievement_ids"], f"{path}.achievement_ids", 50))
        ),
        f"{path}.achievement_ids",
    )
    sub_areas = tuple(
        _str(s, f"{path}.sub_areas[{i}]", 80)
        for i, s in enumerate(_list(v["sub_areas"], f"{path}.sub_areas", MAX_SUB_AREAS))
    )
    oculus = None
    if v["oculus"] is not None:
        o = _obj(v["oculus"], f"{path}.oculus", ("element", "count"))
        oculus = GuideOculus(
            element=_choice(o["element"], f"{path}.oculus.element", OCULUS_KINDS),
            count=_int(o["count"], f"{path}.oculus.count"),
        )
    prereqs = _unique(
        tuple(
            _str(p, f"{path}.prereq_video_ids[{i}]", 11, VIDEO_ID_RE)
            for i, p in enumerate(_list(v["prereq_video_ids"], f"{path}.prereq_video_ids", 30))
        ),
        f"{path}.prereq_video_ids",
    )
    return GuideMatch(
        video_id=_str(v["video_id"], f"{path}.video_id", 11, VIDEO_ID_RE),
        playlist_id=_str(v["playlist_id"], f"{path}.playlist_id", 64, PLAYLIST_ID_RE),
        version=_opt_str(v["version"], f"{path}.version", GAME_VERSION_RE),
        region=_opt_str(v["region"], f"{path}.region"),
        title=_str(v["title"], f"{path}.title"),
        kind=_choice(v["kind"], f"{path}.kind", GUIDE_KINDS),
        quests=quests,
        series=_opt_str(v["series"], f"{path}.series"),
        achievement_ids=achievements,
        sub_areas=sub_areas,
        oculus=oculus,
        prereq_video_ids=prereqs,
        prereq_from=_choice(v["prereq_from"], f"{path}.prereq_from", PREREQ_FROM),
        dropped_reason=_choice(v["dropped_reason"], f"{path}.dropped_reason", DROPPED_REASONS),
        matched_by=_choice(v["matched_by"], f"{path}.matched_by", MATCHED_BY),
    )


def parse_guides(raw: Any) -> GuidesData:
    top = _obj(
        raw,
        "$",
        ("schema_version", "generated_at", "amber_version", "min_version", "stats", "videos"),
    )
    version = top["schema_version"]
    if isinstance(version, bool) or version != GUIDES_SCHEMA_VERSION:
        raise _fail("$.schema_version", f"must be {GUIDES_SCHEMA_VERSION}")
    stats = _obj(top["stats"], "$.stats", ("videos", "plain", "llm", "none", "dropped"))
    for key, value in stats.items():
        _int(value, f"$.stats.{key}", 0)
    videos = tuple(
        _video(v, f"$.videos[{i}]")
        for i, v in enumerate(_list(top["videos"], "$.videos", MAX_VIDEOS))
    )
    ids = [v.video_id for v in videos]
    if len(set(ids)) != len(ids):
        raise _fail("$.videos", "lists a video twice")
    if stats["videos"] != len(videos):
        raise _fail("$.stats.videos", f"says {stats['videos']} but there are {len(videos)}")
    return GuidesData(
        generated_at=_timestamp(top["generated_at"], "$.generated_at"),
        amber_version=_str(top["amber_version"], "$.amber_version", 12, AMBER_VERSION_RE),
        min_version=_str(top["min_version"], "$.min_version", 10, GAME_VERSION_RE),
        videos=videos,
    )


def load_guides(path: Path) -> GuidesData:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GuidesError(f"guides.json not found at {path}") from exc
    except (OSError, ValueError) as exc:
        raise GuidesError(f"guides.json at {path} couldn't be read: {exc}") from exc
    return parse_guides(raw)


def guides_to_dict(data: GuidesData) -> dict[str, Any]:
    """The snapshot's ``guides`` block: what each video covers, minus what D1 already has."""
    return {
        "generated_at": data.generated_at.isoformat(timespec="seconds"),
        "amber_version": data.amber_version,
        "videos": [
            {
                "video_id": m.video_id,
                "kind": m.kind,
                "series": m.series,
                "quests": [{"chapter_id": q.chapter_id, "story_id": q.story_id} for q in m.quests],
                "achievement_ids": list(m.achievement_ids),
                "sub_areas": list(m.sub_areas),
                "oculus": None
                if m.oculus is None
                else {"element": m.oculus.element, "count": m.oculus.count},
                "prereq_video_ids": list(m.prereq_video_ids),
                "dropped_reason": m.dropped_reason,
                "matched_by": m.matched_by,
            }
            for m in data.videos
        ],
    }
