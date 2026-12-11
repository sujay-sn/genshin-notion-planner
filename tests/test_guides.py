"""guides.json loading: strict checks, and the snapshot block it becomes."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from gplanner.guides import (
    GUIDE_KINDS,
    GuidesError,
    guides_to_dict,
    load_guides,
    parse_guides,
)
from gplanner.models import OCULUS_KINDS

ROOT = Path(__file__).parent.parent
SCHEMA_PATH = ROOT / "meta-n8n" / "schema" / "guides.schema.json"
VALID = Path(__file__).parent / "fixtures" / "guides" / "guides_valid.json"


@pytest.fixture
def raw() -> dict[str, Any]:
    return json.loads(VALID.read_text(encoding="utf-8"))


def test_enums_match_the_schema() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    video = schema["$defs"]["video"]["properties"]
    assert tuple(video["kind"]["enum"]) == GUIDE_KINDS
    assert tuple(video["oculus"]["oneOf"][1]["properties"]["element"]["enum"]) == OCULUS_KINDS


def test_parses_what_the_workflow_writes(raw: dict[str, Any]) -> None:
    data = parse_guides(raw)
    assert data.amber_version == raw["amber_version"]
    assert data.generated_at.isoformat() == "2026-12-11T05:17:00+00:00"
    by_id = data.by_video()
    assert len(by_id) == 17
    chorus = by_id["fxvideo0004"]
    assert chorus.series == "In the Dwelling of Life"
    assert [(q.chapter_id, q.story_id) for q in chorus.quests] == [(10255, 77112)]
    assert chorus.prereq_video_ids == ("fxvideo0003",)
    assert by_id["fxvideo0001"].oculus is not None
    assert by_id["fxvideo0001"].oculus.count == 140
    assert by_id["fxvideo0014"].dropped
    assert by_id["fxvideo0015"].matched_by == "llm"


def test_snapshot_block_keeps_matches_and_leaves_titles_to_d1(raw: dict[str, Any]) -> None:
    block = guides_to_dict(parse_guides(raw))
    assert block["generated_at"] == "2026-12-11T05:17:00+00:00"
    assert len(block["videos"]) == 17
    first = block["videos"][0]
    assert set(first) == {
        "video_id",
        "kind",
        "series",
        "quests",
        "achievement_ids",
        "sub_areas",
        "oculus",
        "prereq_video_ids",
        "dropped_reason",
        "matched_by",
    }
    assert first["oculus"] == {"element": "cryoculus", "count": 140}
    json.dumps(block)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda g: g.update(schema_version=2), "schema_version"),
        (lambda g: g.update(extra=1), "unexpected extra"),
        (lambda g: g["videos"][0].update(kind="boss"), "kind"),
        (lambda g: g["videos"][0].update(video_id="short"), "video_id"),
        (lambda g: g["videos"][0].update(matched_by="guess"), "matched_by"),
        (lambda g: g["videos"][0].update(oculus={"element": "fireculus", "count": 3}), "element"),
        (lambda g: g["videos"][0]["quests"].append({"chapter_id": 0, "story_id": None}), "chapter"),
        (lambda g: g["videos"][0].update(achievement_ids=[5, 5]), "duplicates"),
        (lambda g: g["videos"][0].update(prereq_video_ids=["not a video"]), "prereq"),
        (lambda g: g["videos"][0].update(changed_at="yesterday"), "timestamp"),
        (lambda g: g["videos"].append(copy.deepcopy(g["videos"][0])), "twice"),
        (lambda g: g["stats"].update(videos=3), "stats.videos"),
        (lambda g: g.update(amber_version="v1"), "amber_version"),
    ],
)
def test_refuses_a_malformed_file(raw: dict[str, Any], change: Any, message: str) -> None:
    change(raw)
    with pytest.raises(GuidesError, match=message):
        parse_guides(raw)


def test_load_reports_a_missing_or_unreadable_file(tmp_path: Path) -> None:
    with pytest.raises(GuidesError, match="not found"):
        load_guides(tmp_path / "guides.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(GuidesError, match="couldn't be read"):
        load_guides(bad)
