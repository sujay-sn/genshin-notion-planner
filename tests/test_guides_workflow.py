"""Offline checks for the guides-match n8n workflow: its build, wiring and Code nodes.

The Code nodes run under node with a small stand-in for n8n's `$`, `$input` and
`$env`, on a fixture cut down from Project Amber's quest and achievement lists.
Video IDs in the fixture are made up.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gplanner.guides import parse_guides
from test_meta_workflow import _validate_against_schema

ROOT = Path(__file__).parent.parent
META_N8N = ROOT / "meta-n8n"
SOURCES = META_N8N / "guides-match"
WORKFLOW_PATH = META_N8N / "workflows" / "guides-match.json"
SCHEMA_PATH = META_N8N / "schema" / "guides.schema.json"
FIXTURES = Path(__file__).parent / "fixtures" / "guides"

RUNNER_JS = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const items = (list) => list.map((json) => ({ json }));
const $ = (name) => {
  if (!(name in input.nodes)) throw new Error(`node ${name} has not run`);
  const list = items(input.nodes[name]);
  return { first: () => list[0], all: () => list };
};
const $input = { first: () => items(input.input)[0], all: () => items(input.input) };
const body = `return (async () => {${input.jsCode}})();`;
const fn = new Function('$', '$input', '$env', 'require', body);
fn($, $input, input.env, require)
  .then((out) => process.stdout.write(JSON.stringify({ ok: out.map((i) => i.json) })))
  .catch((err) => process.stdout.write(JSON.stringify({ error: err.message })));
"""

CONFIG = {
    "apiUrl": "http://worker.invalid",
    "ambrBaseUrl": "https://ambr.invalid/api/v2/en",
    "outputPath": "/tmp/unused/guides.json",
    "minVersion": "7.0",
    "maxCandidates": 15,
    "maxDescriptionChars": 3000,
    "llmBaseUrl": "https://llm.invalid/v1",
    "llmModel": "test-model",
    "llmMaxTokens": None,
    "previous": None,
}


def _workflow() -> dict[str, Any]:
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


def _code(name: str) -> str:
    node = next(n for n in _workflow()["nodes"] if n["name"] == name)
    return node["parameters"]["jsCode"]


@pytest.fixture
def run_node(tmp_path: Path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node executable not available")
    runner = tmp_path / "runner.js"
    runner.write_text(RUNNER_JS, encoding="utf-8")

    def run(
        name: str,
        nodes: dict[str, list[Any]],
        inputs: list[Any] | None = None,
        env: dict[str, str] | None = None,
    ) -> Any:
        data = tmp_path / f"{re.sub(r'[^a-z]+', '-', name.lower())}.json"
        data.write_text(
            json.dumps(
                {"jsCode": _code(name), "nodes": nodes, "input": inputs or [{}], "env": env or {}}
            ),
            encoding="utf-8",
        )
        out = subprocess.run(
            [node, str(runner), str(data)], capture_output=True, text=True, check=True
        )
        return json.loads(out.stdout)

    return run


@pytest.fixture
def amber() -> dict[str, Any]:
    return json.loads((FIXTURES / "amber.json").read_text(encoding="utf-8"))


@pytest.fixture
def videos() -> dict[str, Any]:
    return json.loads((FIXTURES / "videos.json").read_text(encoding="utf-8"))


def _plain(run_node, amber, videos, config=CONFIG) -> dict[str, Any]:
    nodes = {
        "Config": [config],
        "Fetch Amber Quests": [amber["quests"]],
        "Fetch Amber Achievements": [amber["achievements"]],
    }
    picks = run_node("Pick Quest Details", nodes)["ok"]
    nodes |= {"Pick Quest Details": picks, "Fetch Guide Videos": [videos]}
    result = run_node("Plain Match", nodes, amber["details"])
    assert "ok" in result, result
    return result["ok"][0]


def _assemble(run_node, plain: dict[str, Any], llm: dict[str, Any] | None) -> dict[str, Any]:
    nodes = {"Config": [CONFIG], "Plain Match": [plain]}
    return run_node("Assemble guides.json", nodes, [llm if llm is not None else plain])


def _llm(results: list[dict[str, Any]], finish: str = "stop", fenced: bool = True) -> dict:
    content = json.dumps({"results": results})
    if fenced:
        content = f"```json\n{content}\n```"
    return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}


def _by_id(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["video_id"]: e for e in entries}


# ---------- build and wiring ----------


def test_checked_in_workflow_matches_its_sources() -> None:
    spec = importlib.util.spec_from_file_location("guides_build", SOURCES / "build.py")
    assert spec and spec.loader
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert WORKFLOW_PATH.read_text(encoding="utf-8") == build.render(), (
        "Run python meta-n8n/guides-match/build.py and commit the result"
    )


def test_workflow_wiring_and_secret_hygiene() -> None:
    workflow = _workflow()
    assert workflow["active"] is False
    names = [n["name"] for n in workflow["nodes"]]
    assert len(names) == len(set(names))
    assert len({n["id"] for n in workflow["nodes"]}) == len(names)
    allowed = {
        "n8n-nodes-base.code",
        "n8n-nodes-base.httpRequest",
        "n8n-nodes-base.merge",
        "n8n-nodes-base.if",
        "n8n-nodes-base.manualTrigger",
        "n8n-nodes-base.scheduleTrigger",
    }
    assert {n["type"] for n in workflow["nodes"]} <= allowed

    for source, outputs in workflow["connections"].items():
        assert source in names
        for branch in outputs["main"]:
            for link in branch:
                assert link["node"] in names

    def targets(name: str, branch: int = 0) -> list[str]:
        return [link["node"] for link in workflow["connections"][name]["main"][branch]]

    assert targets("Plain Match") == ["If Needs LLM"]
    assert targets("If Needs LLM", 0) == ["LLM: Match Leftovers"]
    assert targets("If Needs LLM", 1) == ["Assemble guides.json"]
    assert targets("Assemble guides.json") == ["If Publish Local", "If Publish to App"]
    assert targets("If Publish Local", 0) == ["Write guides.json"]
    assert targets("If Publish Local", 1) == []
    assert targets("If Publish to App", 0) == ["Upload guides.json"]
    assert targets("If Publish to App", 1) == []

    # Tokens come from the environment at request time and never sit in the file.
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    for token, readers in (
        ("GUIDES_SYNC_TOKEN", 1),
        ("META_LLM_API_KEY", 1),
        ("META_R2_UPLOAD_TOKEN", 1),
        # Both calls to the app: the video fetch and the upload.
        ("CF_ACCESS_CLIENT_ID", 2),
        ("CF_ACCESS_CLIENT_SECRET", 2),
    ):
        uses = re.findall(rf"\$env(?:\.|\[['\"]){token}", text)
        assert len(uses) == readers, f"{token} should only be read by its request headers"
    assert not re.search(r"Bearer [A-Za-z0-9_-]{16,}", text)
    fetch = next(n for n in workflow["nodes"] if n["name"] == "Fetch Guide Videos")
    assert "onError" not in fetch, "a failed video fetch must stop the run"

    # Only the calls to the app carry the Access service token, and they never follow
    # a redirect to Access's login page.
    app_calls = {"Fetch Guide Videos", "Upload guides.json"}
    for node in workflow["nodes"]:
        if node["type"] != "n8n-nodes-base.httpRequest":
            continue
        headers = {h["name"] for h in node["parameters"]["headerParameters"]["parameters"]}
        has_access = {"CF-Access-Client-Id", "CF-Access-Client-Secret"} <= headers
        assert has_access == (node["name"] in app_calls), node["name"]
        if node["name"] in app_calls:
            assert node["parameters"]["options"]["redirect"] == {
                "redirect": {"followRedirects": False}
            }

    # The upload sends the assembled file to the app, on the same host it reads from.
    upload = next(n for n in workflow["nodes"] if n["name"] == "Upload guides.json")
    assert upload["parameters"]["method"] == "PUT"
    assert "/api/guides/matches" in upload["parameters"]["url"]
    assert "apiUrl" in upload["parameters"]["url"]
    assert upload["parameters"]["body"] == "={{ $json.guidesJson }}"
    assert "onError" not in upload, "a failed upload must fail the run"

    # Each publish branch checks the mode Config read.
    modes = {
        n["name"]: n["parameters"]["conditions"]["conditions"][0]["rightValue"]
        for n in workflow["nodes"]
        if n["name"].startswith("If Publish")
    }
    assert modes == {
        "If Publish Local": "^(local|both)$",
        "If Publish to App": "^(r2_worker|both)$",
    }


def test_schema_enums_match_the_code_nodes() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    video = schema["$defs"]["video"]["properties"]
    lib = (SOURCES / "lib.js").read_text(encoding="utf-8")

    def js_list(name: str) -> list[str]:
        block = re.search(rf"const {name} = \[(.*?)\];", lib, re.S)
        assert block
        return re.findall(r"'([a-z_]+)'", block.group(1))

    assert video["kind"]["enum"] == js_list("GUIDE_KINDS")
    oculus = video["oculus"]["oneOf"][1]["properties"]["element"]["enum"]
    assert oculus == js_list("OCULUS_KINDS")


# ---------- Code nodes ----------


def test_config_reads_settings_and_last_run(run_node, tmp_path: Path) -> None:
    out = tmp_path / "guides.json"
    out.write_text(
        json.dumps(
            {"schema_version": 1, "amber_version": "abcdef012345", "videos": [{"video_id": "x"}]}
        ),
        encoding="utf-8",
    )
    env = {
        "GUIDES_OUTPUT_PATH": str(out),
        "GUIDES_API_URL": "http://worker.invalid/",
        "META_LLM_MODEL": "base-model",
        "GUIDES_MAX_CANDIDATES": "99",
        "GUIDES_SYNC_TOKEN": "sentinel-sync-value",
        "META_LLM_API_KEY": "sentinel-llm-value",
    }
    cfg = run_node("Config", {}, env=env)["ok"][0]
    assert cfg["apiUrl"] == "http://worker.invalid"
    assert cfg["llmModel"] == "base-model"
    assert cfg["maxCandidates"] == 30
    assert cfg["minVersion"] == "7.0"
    assert cfg["previous"] == {"amber_version": "abcdef012345", "videos": {"x": {"video_id": "x"}}}
    assert cfg["publishMode"] == "local"
    both = run_node("Config", {}, env={**env, "GUIDES_PUBLISH_MODE": " Both "})
    assert both["ok"][0]["publishMode"] == "both"
    wrong = run_node("Config", {}, env={**env, "GUIDES_PUBLISH_MODE": "r2"})
    assert "GUIDES_PUBLISH_MODE" in wrong["error"]
    # Secrets stay in the environment: nothing downstream can log them.
    assert "sentinel" not in json.dumps(cfg)

    bad = run_node("Config", {}, env={**env, "GUIDES_MIN_VERSION": "seven"})
    assert "GUIDES_MIN_VERSION" in bad["error"]


def test_pick_details_expands_series_from_tracked_regions(run_node, amber) -> None:
    nodes = {
        "Config": [CONFIG],
        "Fetch Amber Quests": [amber["quests"]],
        "Fetch Amber Achievements": [amber["achievements"]],
    }
    picks = run_node("Pick Quest Details", nodes)["ok"]
    # Nod-Krai's series (10260) has no achievement in 7.0 or later in the fixture.
    assert [p["id"] for p in picks] == [10187, 10255, 10283]
    assert picks[0]["recentIcons"] == ["UI_ChapterIcon_Snezhnaya"]


def test_plain_match_places_quests_patterns_and_achievements(run_node, amber, videos) -> None:
    plain = _plain(run_node, amber, videos)
    e = _by_id(plain["entries"])

    def quests(vid: str) -> list[tuple[int, int | None]]:
        return [(q["chapter_id"], q["story_id"]) for q in e[vid]["quests"]]

    assert e["fxvideo0001"]["kind"] == "oculus_route"
    assert e["fxvideo0001"]["oculus"] == {"element": "cryoculus", "count": 140}
    # Sub-quests of a series, one through a typo in the title.
    assert quests("fxvideo0002") == [(10255, 77115)]
    assert quests("fxvideo0003") == [(10255, 77102)]
    assert e["fxvideo0003"]["series"] == "In the Dwelling of Life"
    # Achievements that finish the quest come along.
    assert quests("fxvideo0004") == [(10255, 77112)]
    assert e["fxvideo0004"]["achievement_ids"] == [80519]
    # Only the Pre-Requirements block counts, not the series list below it.
    assert e["fxvideo0004"]["prereq_video_ids"] == ["fxvideo0003"]
    assert e["fxvideo0004"]["prereq_from"] == "description"
    # The part after the dash is a one-quest chapter.
    assert quests("fxvideo0005") == [(10188, None)]
    assert quests("fxvideo0006") == [(77163, None)]
    assert e["fxvideo0006"]["title"] == "The Tides Echo Temselves | World Quests & Puzzles"
    assert quests("fxvideo0007") == [(10283, None)]
    assert e["fxvideo0007"]["achievement_ids"] == [81716]
    assert quests("fxvideo0008") == [(77677, None), (77227, None)]
    assert quests("fxvideo0009") == [(77137, None)]
    # The newer of two achievements with the same title.
    assert (e["fxvideo0010"]["kind"], e["fxvideo0010"]["achievement_ids"]) == (
        "achievement",
        [86115],
    )
    assert e["fxvideo0011"]["achievement_ids"] == [86117]
    assert (e["fxvideo0012"]["kind"], e["fxvideo0012"]["achievement_ids"]) == (
        "collectible",
        [81744],
    )
    assert e["fxvideo0013"]["kind"] == "chest_route"
    assert e["fxvideo0013"]["sub_areas"] == ["Volkodlak Tundra", "Flamefeather Valley"]
    assert e["fxvideo0014"]["dropped_reason"] == "archon"
    assert e["fxvideo0015"]["matched_by"] == "none"

    assert plain["stats"] == {"videos": 17, "plain": 16, "asked": 2, "reused": 0}
    asked = {a["video_id"]: a for a in plain["asked"]}
    assert asked["fxvideo0015"]["ask_quest"] and asked["fxvideo0015"]["candidates"] == ["a:86066"]
    assert asked["fxvideo0016"]["ask_prereq"] and not asked["fxvideo0016"]["ask_quest"]

    body = plain["llmRequestBody"]
    assert body["model"] == "test-model" and body["temperature"] == 0
    user = json.loads(body["messages"][1]["content"])
    assert [v["video_id"] for v in user["videos"]] == ["fxvideo0015", "fxvideo0016"]
    assert len(user["tracked_videos"]) == 17


def test_plain_match_stops_without_a_video_list(run_node, amber) -> None:
    nodes = {
        "Config": [CONFIG],
        "Fetch Amber Quests": [amber["quests"]],
        "Fetch Amber Achievements": [amber["achievements"]],
        "Pick Quest Details": [{"id": None, "recentIcons": []}],
        "Fetch Guide Videos": [{"error": {"message": "401"}}],
    }
    result = run_node("Plain Match", nodes, amber["details"])
    assert "GUIDES_SYNC_TOKEN" in result["error"]


def test_assemble_keeps_valid_answers_and_drops_guesses(run_node, amber, videos) -> None:
    plain = _plain(run_node, amber, videos)
    good = _llm(
        [
            {"video_id": "fxvideo0015", "kind": "other", "picks": ["a:86066"]},
            {"video_id": "fxvideo0016", "prereq_video_ids": ["fxvideo0002", "fxvideo0003"]},
        ]
    )
    result = _assemble(run_node, plain, good)["ok"][0]
    e = _by_id(result["guides"]["videos"])
    assert e["fxvideo0015"]["matched_by"] == "llm"
    assert e["fxvideo0015"]["achievement_ids"] == [86066]
    assert e["fxvideo0016"]["prereq_video_ids"] == ["fxvideo0002", "fxvideo0003"]
    assert e["fxvideo0016"]["prereq_from"] == "llm"
    assert e["fxvideo0016"]["matched_by"] == "plain"
    assert result["rejected"] == []
    assert result["guides"]["stats"] == {
        "videos": 17,
        "plain": 16,
        "llm": 1,
        "none": 0,
        "dropped": 1,
    }

    guesses = _llm(
        [
            # Not one of its candidates.
            {"video_id": "fxvideo0015", "kind": "world_quest", "picks": ["c:10255"]},
            # A video that isn't tracked.
            {"video_id": "fxvideo0016", "prereq_video_ids": ["fxvideo0099"]},
            {"video_id": "fxvideo0001", "kind": "other", "picks": []},
        ],
        fenced=False,
    )
    result = _assemble(run_node, plain, guesses)["ok"][0]
    e = _by_id(result["guides"]["videos"])
    assert e["fxvideo0015"]["matched_by"] == "none" and e["fxvideo0015"]["quests"] == []
    assert e["fxvideo0016"]["prereq_video_ids"] == []
    assert e["fxvideo0001"]["kind"] == "oculus_route"
    reasons = {r["video_id"]: r["reason"] for r in result["rejected"]}
    assert set(reasons) == {"fxvideo0015", "fxvideo0016", "fxvideo0001"}
    assert "candidates" in reasons["fxvideo0015"]

    wrong_kind = _llm([{"video_id": "fxvideo0015", "kind": "boss", "picks": []}])
    result = _assemble(run_node, plain, wrong_kind)["ok"][0]
    assert _by_id(result["guides"]["videos"])["fxvideo0015"]["matched_by"] == "none"


def test_assemble_fails_on_a_cut_off_or_unreadable_answer(run_node, amber, videos) -> None:
    plain = _plain(run_node, amber, videos)
    cut = _assemble(run_node, plain, _llm([], finish="length"))
    assert "cut off" in cut["error"]
    junk = {"choices": [{"finish_reason": "stop", "message": {"content": "Sure! Here you go"}}]}
    assert "not JSON" in _assemble(run_node, plain, junk)["error"]


def test_output_matches_the_schema_and_ids_check_out(run_node, amber, videos) -> None:
    plain = _plain(run_node, amber, videos)
    llm = _llm([{"video_id": "fxvideo0015", "kind": "other", "picks": ["a:86066"]}])
    result = _assemble(run_node, plain, llm)["ok"][0]
    guides = result["guides"]
    assert result["guidesJson"] == json.dumps(guides, indent=2, ensure_ascii=False) + "\n"

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    _validate_against_schema(guides, schema, schema)
    # And gplanner takes it as it is.
    assert len(parse_guides(guides).videos) == 17

    chapters = {int(k) for k in amber["quests"]["data"]["items"]}
    stories = {int(s["id"]) for d in amber["details"] for s in d["data"]["storyList"].values()}
    achievements = {
        a["id"]
        for g in amber["achievements"]["data"].values()
        for a in g["achievementList"].values()
    }
    tracked = {v["video_id"] for v in videos["videos"]}
    for v in guides["videos"]:
        for q in v["quests"]:
            assert q["chapter_id"] in chapters
            assert q["story_id"] is None or q["story_id"] in stories
        assert set(v["achievement_ids"]) <= achievements
        assert set(v["prereq_video_ids"]) <= tracked - {v["video_id"]}


def test_unchanged_videos_keep_last_runs_llm_answer(run_node, amber, videos) -> None:
    first = _plain(run_node, amber, videos)
    llm = _llm([{"video_id": "fxvideo0015", "kind": "other", "picks": ["a:86066"]}])
    guides = _assemble(run_node, first, llm)["ok"][0]["guides"]
    previous = {
        "amber_version": guides["amber_version"],
        "videos": {v["video_id"]: v for v in guides["videos"]},
    }
    again = _plain(run_node, amber, videos, {**CONFIG, "previous": previous})
    assert [a["video_id"] for a in again["asked"]] == ["fxvideo0016"]
    assert _by_id(again["entries"])["fxvideo0015"]["matched_by"] == "llm"

    # New text for that video means asking again.
    changed = json.loads(json.dumps(videos))
    changed["videos"][14]["changed_at"] = "2026-12-02T00:00:00.000Z"
    third = _plain(run_node, amber, changed, {**CONFIG, "previous": previous})
    assert [a["video_id"] for a in third["asked"]] == ["fxvideo0015", "fxvideo0016"]

    # So does new Amber data.
    stale = {**previous, "amber_version": "000000000000"}
    fourth = _plain(run_node, amber, videos, {**CONFIG, "previous": stale})
    assert len(fourth["asked"]) == 2


def test_write_replaces_the_file_in_one_step(run_node, tmp_path: Path) -> None:
    target = tmp_path / "out" / "guides.json"
    payload = {"guides": {"stats": {"videos": 0}}, "guidesJson": '{"x": 1}\n', "rejected": []}
    result = run_node(
        "Write guides.json", {"Config": [{**CONFIG, "outputPath": str(target)}]}, [payload]
    )
    assert result["ok"][0]["status"] == "written"
    assert target.read_text(encoding="utf-8") == '{"x": 1}\n'
    assert [p.name for p in target.parent.iterdir()] == ["guides.json"]
