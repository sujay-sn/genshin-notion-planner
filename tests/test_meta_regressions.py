"""Regression tests for M8 Gate 2 challenger findings."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gplanner.meta.client import load_meta
from gplanner.meta.schema import MetaSchemaError, parse_meta

ROOT = Path(__file__).parent.parent
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "meta" / "meta_valid.json"
SCHEMA_PATH = ROOT / "meta-n8n" / "schema" / "meta.schema.json"
WORKFLOW_PATH = ROOT / "meta-n8n" / "workflows" / "weekly-meta.json"


def _valid_raw() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_version_dotdot_rejected_and_does_not_delete_parent_cache(tmp_path: Path) -> None:
    payload = _valid_raw()
    payload["version"] = ".."

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    version_pattern = schema["properties"]["version"]["pattern"]
    assert re.search(version_pattern, "..") is None, (
        "meta.schema.json version pattern must reject '..'"
    )

    with pytest.raises(MetaSchemaError, match="version"):
        parse_meta(payload)

    parent_dir = tmp_path / ".cache"
    cache_dir = parent_dir / "meta"
    cache_dir.mkdir(parents=True)
    canary = parent_dir / "canary.txt"
    canary.write_text("keep", encoding="utf-8")

    async def bad_fetch() -> dict[str, Any]:
        return copy.deepcopy(payload)

    result = asyncio.run(load_meta(cache_dir, fetch=bad_fetch))
    assert result.data is None
    assert canary.is_file()
    assert cache_dir.is_dir()


def test_workflow_validate_js_parity_for_urls_and_calendar_dates(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node executable not available")

    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    validate_node = next(n for n in workflow["nodes"] if n["name"] == "Validate & Normalize")
    validate_js = validate_node["parameters"]["jsCode"]

    base = _valid_raw()
    case_valid = copy.deepcopy(base)

    case_empty_host = copy.deepcopy(base)
    case_empty_host["sources"][0]["url"] = "https://"

    case_bad_date = copy.deepcopy(base)
    case_bad_date["generated_at"] = "2026-02-30T06:00:00Z"

    case_upper_scheme = copy.deepcopy(base)
    case_upper_scheme["sources"][0]["url"] = "HTTPS://example.invalid/abyss"

    runner_js = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fn = new Function('$input', '$env', '$', 'URL', input.jsCode);
const cfg = {
  defaultVersion: '5.3-2026w49',
  gameVersion: '5.3',
  outputPath: '/data/meta/meta.json',
  publishMode: 'local',
};
const out = {};
for (const [name, payload] of Object.entries(input.cases)) {
  const msg = { content: JSON.stringify(payload) };
  const $input = { first: () => ({ json: { choices: [{ message: msg }] } }) };
  const $ = (n) => {
    if (n === 'Config / Context') return { first: () => ({ json: cfg }) };
    if (n === 'Build LLM Prompt') {
      return { first: () => ({ json: { sources: input.promptSources } }) };
    }
    throw new Error('Unexpected node: ' + n);
  };
  try {
    const res = fn($input, { META_PUBLISH_MODE: 'local' }, $, undefined);
    out[name] = { ok: true, meta: res[0].json.meta };
  } catch (err) {
    out[name] = { ok: false, error: String(err && err.message ? err.message : err) };
  }
}
process.stdout.write(JSON.stringify(out));
"""
    runner_file = tmp_path / "runner.js"
    data_file = tmp_path / "data.json"
    runner_file.write_text(runner_js, encoding="utf-8")
    data_file.write_text(
        json.dumps(
            {
                "jsCode": validate_js,
                "promptSources": base["sources"],
                "cases": {
                    "valid": case_valid,
                    "empty_host": case_empty_host,
                    "bad_date": case_bad_date,
                    "upper_scheme": case_upper_scheme,
                },
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run([node, str(runner_file), str(data_file)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout)

    assert results["valid"]["ok"] is True, f"JS failed valid payload: {results['valid']}"
    parse_meta(results["valid"]["meta"])
    assert results["empty_host"]["ok"] is False, "JS must reject 'https://' without host"
    assert results["bad_date"]["ok"] is False, "JS must reject impossible calendar date 2026-02-30"
    if results["upper_scheme"]["ok"]:
        # If JS accepts uppercase scheme, it must normalize it so parse_meta() also accepts it.
        parse_meta(results["upper_scheme"]["meta"])


def test_workflow_validate_js_normalizes_c0_and_role_synonyms(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node executable not available")

    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    validate_node = next(n for n in workflow["nodes"] if n["name"] == "Validate & Normalize")
    validate_js = validate_node["parameters"]["jsCode"]

    base = _valid_raw()
    case_norm = copy.deepcopy(base)
    case_norm["characters"][0]["key_constellations"] = [0, 2, 1, 2]
    case_norm["characters"][0]["role"] = "Main DPS"
    case_norm["characters"][0]["tier"] = "D"
    case_norm["characters"][0]["hoyo_id"] = 0
    case_norm["characters"][0]["stop_points"]["talent_priority"] = ["Normal", "Skill", "Burst"]
    case_norm["characters"][0]["ranked_weapons"][0]["rank"] = 1
    case_norm["characters"][0]["ranked_weapons"][1]["rank"] = 1
    case_norm["characters"][0]["ranked_weapons"][0]["refinement"] = 0
    case_norm["teams"][0]["key"] = "Flins_Lunar Team!"
    case_norm["teams"][0]["usage_pct"] = ""
    case_norm["teams"][0]["slots"][0]["role"] = "Main DPS"
    case_norm["teams"][0]["slots"][1]["role"] = "Sub DPS"

    case_bad_cons = copy.deepcopy(base)
    case_bad_cons["characters"][0]["key_constellations"] = [7]

    runner_js = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fn = new Function('$input', '$env', '$', 'URL', input.jsCode);
const cfg = {
  defaultVersion: '7.2-2026w49',
  gameVersion: '7.2',
  outputPath: '/data/meta/meta.json',
  publishMode: 'local',
};
const out = {};
for (const [name, payload] of Object.entries(input.cases)) {
  const msg = { content: JSON.stringify(payload) };
  const $input = { first: () => ({ json: { choices: [{ message: msg }] } }) };
  const $ = (n) => {
    if (n === 'Config / Context') return { first: () => ({ json: cfg }) };
    if (n === 'Build LLM Prompt') {
      return { first: () => ({ json: { sources: input.promptSources } }) };
    }
    throw new Error('Unexpected node: ' + n);
  };
  try {
    const res = fn($input, { META_PUBLISH_MODE: 'local' }, $, undefined);
    out[name] = { ok: true, meta: res[0].json.meta };
  } catch (err) {
    out[name] = { ok: false, error: String(err && err.message ? err.message : err) };
  }
}
process.stdout.write(JSON.stringify(out));
"""
    runner_file = tmp_path / "runner.js"
    data_file = tmp_path / "data.json"
    runner_file.write_text(runner_js, encoding="utf-8")
    data_file.write_text(
        json.dumps(
            {
                "jsCode": validate_js,
                "promptSources": base["sources"],
                "cases": {"normalized": case_norm, "bad_cons": case_bad_cons},
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run([node, str(runner_file), str(data_file)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout)

    assert results["normalized"]["ok"] is True, f"Normalization failed: {results['normalized']}"
    parsed = parse_meta(results["normalized"]["meta"])
    c0 = parsed.characters[0]
    assert c0.key_constellations == (1, 2)
    assert c0.role == "On-Field DPS"
    assert c0.tier == "C"
    assert c0.hoyo_id is None
    assert c0.stop_points.talent_priority == ("normal", "skill", "burst")
    assert tuple(w.rank for w in c0.ranked_weapons) == (1, 2, 3)
    assert c0.ranked_weapons[0].refinement is None
    t0 = parsed.teams[0]
    assert t0.key == "flins-lunar-team"
    assert t0.usage_pct is None
    assert t0.slots[0].role == "On-Field DPS"
    assert t0.slots[1].role == "Sub-DPS"

    assert results["bad_cons"]["ok"] is False, "JS must still reject constellation > 6"


def test_workflow_validate_js_semantic_checks(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node executable not available")

    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    validate_node = next(n for n in workflow["nodes"] if n["name"] == "Validate & Normalize")
    validate_js = validate_node["parameters"]["jsCode"]

    base = _valid_raw()

    # 1. Required slot missing from characters[] must fail even on small payloads.
    missing_req = copy.deepcopy(base)
    missing_req["teams"][0]["slots"][0]["character"] = "Zhongli"

    # 2. Full snapshot (>= 10 chars) must reject missing flex slots too,
    #    while resolving Traveler variants and aliases cleanly.
    full_base = copy.deepcopy(base)
    for idx in range(5):
        extra = copy.deepcopy(base["characters"][0])
        extra["name"] = f"Extra Char {idx}"
        extra["hoyo_id"] = None
        full_base["characters"].append(extra)
    kazuha = copy.deepcopy(base["characters"][1])
    kazuha["name"] = "Kaedehara Kazuha"
    kazuha["hoyo_id"] = 10000047
    trav = copy.deepcopy(base["characters"][1])
    trav["name"] = "Traveler (Cryo)"
    trav["hoyo_id"] = None
    full_base["characters"].extend([kazuha, trav])
    full_base["teams"][1]["slots"][2]["character"] = "Kazuha"
    full_base["teams"][1]["slots"][3]["character"] = "Pyro Traveler"

    full_missing_flex = copy.deepcopy(full_base)
    full_missing_flex["teams"][1]["slots"][3]["character"] = "Baizhu"

    # 3. >= 3 teams with identical rank must fail.
    degenerate_ranks = copy.deepcopy(full_base)
    degenerate_ranks["teams"][1]["rank"] = 1
    degenerate_ranks["teams"].append(
        {**copy.deepcopy(full_base["teams"][0]), "key": "t3", "rank": 1}
    )

    # 4. Weapon name inside recommended_sets must fail.
    weapon_as_set = copy.deepcopy(base)
    weapon_as_set["characters"][0]["recommended_sets"][0]["pieces"][0]["set_name"] = (
        "A Thousand Floating Dreams"
    )

    # 5. Local meta-n8n/output/meta.json (gitignored) passes Validate & Normalize when present.
    output_meta_path = ROOT / "meta-n8n" / "output" / "meta.json"
    output_meta = (
        json.loads(output_meta_path.read_text(encoding="utf-8"))
        if output_meta_path.is_file()
        else None
    )

    runner_js = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fn = new Function('$input', '$env', '$', 'URL', input.jsCode);
const cfg = {
  defaultVersion: '7.2-2026w49',
  gameVersion: '7.2',
  outputPath: '/data/meta/meta.json',
  publishMode: 'local',
};
const out = {};
for (const [name, payload] of Object.entries(input.cases)) {
  const msg = { content: JSON.stringify(payload) };
  const $input = { first: () => ({ json: { choices: [{ message: msg }] } }) };
  const $ = (n) => {
    if (n === 'Config / Context') return { first: () => ({ json: cfg }) };
    if (n === 'Build LLM Prompt') {
      return { first: () => ({ json: { sources: input.promptSources } }) };
    }
    throw new Error('Unexpected node: ' + n);
  };
  try {
    const res = fn($input, { META_PUBLISH_MODE: 'local' }, $, undefined);
    out[name] = { ok: true, meta: res[0].json.meta };
  } catch (err) {
    out[name] = { ok: false, error: String(err && err.message ? err.message : err) };
  }
}
process.stdout.write(JSON.stringify(out));
"""
    cases: dict[str, Any] = {
        "missing_req": missing_req,
        "full_valid": full_base,
        "full_missing_flex": full_missing_flex,
        "degenerate_ranks": degenerate_ranks,
        "weapon_as_set": weapon_as_set,
    }
    if output_meta is not None:
        cases["output_meta"] = output_meta

    runner_file = tmp_path / "sem_runner.js"
    data_file = tmp_path / "sem_data.json"
    runner_file.write_text(runner_js, encoding="utf-8")
    data_file.write_text(
        json.dumps(
            {
                "jsCode": validate_js,
                "promptSources": base["sources"],
                "cases": cases,
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run([node, str(runner_file), str(data_file)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout)

    assert results["missing_req"]["ok"] is False
    assert "Zhongli" in results["missing_req"]["error"]
    assert results["full_valid"]["ok"] is True, results["full_valid"]
    assert results["full_missing_flex"]["ok"] is False
    assert "Baizhu" in results["full_missing_flex"]["error"]
    assert results["degenerate_ranks"]["ok"] is False
    assert "distinct rank" in results["degenerate_ranks"]["error"]
    assert results["weapon_as_set"]["ok"] is False
    assert "weapon name" in results["weapon_as_set"]["error"]
    if output_meta is not None:
        assert results["output_meta"]["ok"] is True, results["output_meta"]
