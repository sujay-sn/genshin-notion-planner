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
