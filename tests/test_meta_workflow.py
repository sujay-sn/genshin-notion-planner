"""Offline structural checks for meta-n8n/ schema, workflow JSON, and Compose YAML."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from gplanner.ambr.client import _read_cached
from gplanner.meta.schema import (
    SCHEMA_VERSION,
    TEAM_KEY_RE,
    VALID_ROLES,
    VALID_SOURCE_KINDS,
    VALID_TALENT_SLOTS,
    VALID_TEAM_MODES,
    VALID_TIERS,
    VERSION_RE,
    parse_meta,
    validate_meta_semantics,
)

ROOT = Path(__file__).parent.parent
META_N8N = ROOT / "meta-n8n"
SCHEMA_PATH = META_N8N / "schema" / "meta.schema.json"
WORKFLOW_PATH = META_N8N / "workflows" / "weekly-meta.json"
OUTPUT_META_PATH = META_N8N / "output" / "meta.json"
AMBR_72F1_DIR = ROOT / ".cache" / "ambr" / "72f1"
COMPOSE_PATH = META_N8N / "docker-compose.yml"
VALID_FIXTURE = Path(__file__).parent / "fixtures" / "meta" / "meta_valid.json"


def _resolve_ref(root_schema: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        ref = schema["$ref"]
        assert isinstance(ref, str) and ref.startswith("#/$defs/"), f"Unexpected $ref: {ref}"
        key = ref.removeprefix("#/$defs/")
        schema = root_schema["$defs"][key]
    return schema


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return False


def _validate_against_schema(
    value: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any],
    path: str = "$",
) -> None:
    schema = _resolve_ref(root_schema, schema)

    if "allOf" in schema:
        for sub in schema["allOf"]:
            _validate_against_schema(value, sub, root_schema, path)
    if "anyOf" in schema:
        errors = 0
        for sub in schema["anyOf"]:
            try:
                _validate_against_schema(value, sub, root_schema, path)
            except AssertionError:
                errors += 1
        assert errors < len(schema["anyOf"]), f"{path}: did not match anyOf"
    if "oneOf" in schema:
        matches = 0
        for sub in schema["oneOf"]:
            try:
                _validate_against_schema(value, sub, root_schema, path)
                matches += 1
            except AssertionError:
                pass
        assert matches == 1, f"{path}: matched {matches} branches of oneOf"

    if "type" in schema:
        expected = schema["type"]
        types = [expected] if isinstance(expected, str) else expected
        assert any(_matches_type(value, t) for t in types), (
            f"{path}: expected type {types}, got {type(value).__name__}"
        )

    if "const" in schema:
        assert value == schema["const"] and type(value) is type(schema["const"]), (
            f"{path}: expected const {schema['const']!r}, got {value!r}"
        )

    if "enum" in schema:
        assert value in schema["enum"], f"{path}: {value!r} not in enum {schema['enum']!r}"

    if isinstance(value, str):
        if "minLength" in schema:
            assert len(value) >= schema["minLength"], f"{path}: string shorter than minLength"
        if "pattern" in schema:
            assert re.search(schema["pattern"], value) is not None, (
                f"{path}: {value!r} did not match pattern {schema['pattern']!r}"
            )

    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema:
            assert value >= schema["minimum"], f"{path}: {value} < minimum {schema['minimum']}"
        if "maximum" in schema:
            assert value <= schema["maximum"], f"{path}: {value} > maximum {schema['maximum']}"

    if isinstance(value, list):
        if "minItems" in schema:
            assert len(value) >= schema["minItems"], f"{path}: fewer items than minItems"
        if "maxItems" in schema:
            assert len(value) <= schema["maxItems"], f"{path}: more items than maxItems"
        if "items" in schema:
            for idx, item in enumerate(value):
                _validate_against_schema(item, schema["items"], root_schema, f"{path}[{idx}]")

    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", ()):
            assert req in value, f"{path}: missing required key {req!r}"
        if schema.get("additionalProperties") is False:
            unknown = set(value) - set(props)
            assert not unknown, f"{path}: unexpected additionalProperties {sorted(unknown)}"
        for key, item in value.items():
            if key in props:
                _validate_against_schema(item, props[key], root_schema, f"{path}.{key}")


def _collect_object_schemas(schema: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            out.append(schema)
        for v in schema.values():
            _collect_object_schemas(v, out)
    elif isinstance(schema, list):
        for item in schema:
            _collect_object_schemas(item, out)


def _find_schema_node(schema: Any, prop_name: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict) and prop_name in props and isinstance(props[prop_name], dict):
            found.append(props[prop_name])
        for v in schema.values():
            found.extend(_find_schema_node(v, prop_name))
    elif isinstance(schema, list):
        for item in schema:
            found.extend(_find_schema_node(item, prop_name))
    return found


def test_meta_json_schema_contract_and_fixture_crosscheck() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    fixture = json.loads(VALID_FIXTURE.read_text(encoding="utf-8"))

    assert "2020-12" in schema["$schema"]
    assert set(schema["required"]) >= {
        "schema_version",
        "version",
        "generated_at",
        "game_version",
        "sources",
        "characters",
        "teams",
    }

    object_schemas: list[dict[str, Any]] = []
    _collect_object_schemas(schema, object_schemas)
    assert object_schemas
    for obj in object_schemas:
        assert obj.get("additionalProperties") is False, (
            f"Object schema missing additionalProperties: false: {list(obj.get('properties', ()))}"
        )

    assert schema["properties"]["schema_version"].get("const") == SCHEMA_VERSION or (
        schema["properties"]["schema_version"].get("enum") == [SCHEMA_VERSION]
    )
    assert schema["properties"]["version"]["pattern"] == VERSION_RE.pattern

    def check_enum(prop: str, expected: tuple[str, ...]) -> None:
        nodes = [_resolve_ref(schema, n) for n in _find_schema_node(schema, prop)]
        assert nodes, f"Schema property {prop!r} not found"
        assert any(tuple(n.get("enum", ())) == expected for n in nodes), (
            f"{prop}: expected enum {expected!r} in {nodes!r}"
        )

    check_enum("tier", VALID_TIERS)
    check_enum("kind", VALID_SOURCE_KINDS)
    check_enum("mode", VALID_TEAM_MODES)
    role_nodes = [_resolve_ref(schema, n) for n in _find_schema_node(schema, "role")]
    assert len(role_nodes) >= 2
    assert all(tuple(n.get("enum", ())) == VALID_ROLES for n in role_nodes)

    tp_nodes = [_resolve_ref(schema, n) for n in _find_schema_node(schema, "talent_priority")]
    assert tp_nodes
    assert tuple(tp_nodes[0]["items"]["enum"]) == VALID_TALENT_SLOTS

    team_key_nodes = [_resolve_ref(schema, n) for n in _find_schema_node(schema, "key")]
    assert any(n.get("pattern") == TEAM_KEY_RE.pattern for n in team_key_nodes)

    slots_nodes = [_resolve_ref(schema, n) for n in _find_schema_node(schema, "slots")]
    assert slots_nodes
    assert slots_nodes[0]["minItems"] == 4 and slots_nodes[0]["maxItems"] == 4

    # Cross-check canonical fixture against both JSON Schema and Python parse_meta().
    _validate_against_schema(fixture, schema, schema)
    parsed = parse_meta(fixture)
    assert parsed.version == fixture["version"]


def test_weekly_workflow_structure_wiring_and_secret_hygiene() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    workflow = json.loads(text)

    assert isinstance(workflow.get("name"), str) and workflow["name"].strip()
    assert workflow.get("active") is False
    assert workflow.get("settings", {}).get("executionOrder") == "v1"

    nodes = workflow.get("nodes")
    connections = workflow.get("connections")
    assert isinstance(nodes, list) and len(nodes) >= 8
    assert isinstance(connections, dict) and connections

    node_names: set[str] = set()
    node_ids: set[str] = set()
    node_types: set[str] = set()
    code_bodies: list[str] = []
    http_urls: list[str] = []

    for node in nodes:
        assert isinstance(node.get("id"), str) and node["id"].strip()
        assert isinstance(node.get("name"), str) and node["name"].strip()
        assert isinstance(node.get("type"), str) and node["type"].strip()
        assert isinstance(node.get("typeVersion"), int | float)
        assert isinstance(node.get("position"), list) and len(node["position"]) == 2
        assert node["id"] not in node_ids
        assert node["name"] not in node_names
        node_ids.add(node["id"])
        node_names.add(node["name"])
        node_types.add(node["type"])

        params = node.get("parameters", {})
        if isinstance(params, dict):
            js = params.get("jsCode")
            if isinstance(js, str):
                code_bodies.append(js)
            url = params.get("url")
            if isinstance(url, str):
                http_urls.append(url)

    assert "n8n-nodes-base.scheduleTrigger" in node_types
    assert "n8n-nodes-base.manualTrigger" in node_types
    assert "n8n-nodes-base.httpRequest" in node_types
    assert "n8n-nodes-base.merge" in node_types
    assert "n8n-nodes-base.code" in node_types
    assert "n8n-nodes-base.if" in node_types or "n8n-nodes-base.switch" in node_types

    all_code = "\n".join(code_bodies)
    # Prompt/validation code checks: fence stripping, schema_version 1, atomic write.
    assert "JSON.parse" in all_code
    assert "```" in all_code
    assert "schema_version" in all_code
    assert "renameSync" in all_code
    assert "mkdirSync" in all_code

    # Publish routing & env var references (no hardcoded secrets).
    assert "META_PUBLISH_MODE" in text
    assert "META_OUTPUT_PATH" in text
    assert "META_R2_UPLOAD_URL" in text
    assert "META_R2_UPLOAD_TOKEN" in text
    assert "META_LLM_BASE_URL" in text
    assert "META_LLM_API_KEY" in text
    assert "META_GAME8_TEAMS_SOURCE_URL" in text
    assert "META_PRYDWEN_CHARS_SOURCE_URL" in text
    http_nodes = [n for n in nodes if n.get("type") == "n8n-nodes-base.httpRequest"]
    assert len(http_nodes) >= 7  # 6 source fetches + LLM + optional R2 PUT
    assert any("PUT" == node.get("parameters", {}).get("method") for node in nodes)
    assert not re.search(r"sk-[A-Za-z0-9]{16,}", text)
    assert not re.search(r"Bearer\s+[A-Za-z0-9._-]{16,}", text)

    # Every connection target references a real node in the workflow.
    for source_name, outputs in connections.items():
        assert source_name in node_names
        main_branches = outputs.get("main", [])
        for branch in main_branches:
            for edge in branch:
                assert edge["node"] in node_names


def test_docker_compose_defines_postgres_and_n8n_services() -> None:
    compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    services = compose["services"]
    assert "postgres" in services
    assert "n8n" in services

    pg = services["postgres"]
    assert pg["image"].startswith("postgres:16")
    assert "healthcheck" in pg
    assert any("pg_isready" in str(part) for part in pg["healthcheck"]["test"])
    assert pg.get("volumes")

    n8n = services["n8n"]
    assert "n8n" in n8n["image"]
    assert n8n["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert any(":5678" in str(p) for p in n8n["ports"])

    volumes = [str(v) for v in n8n["volumes"]]
    assert any("./output:/data/meta" in v for v in volumes)
    assert any("./workflows:/data/workflows" in v for v in volumes)
    assert any("./schema:/data/schema" in v for v in volumes)

    env = n8n["environment"]
    env_text = (
        "\n".join(f"{k}={v}" for k, v in env.items()) if isinstance(env, dict) else "\n".join(env)
    )
    for required_var in (
        "DB_TYPE",
        "N8N_BLOCK_ENV_ACCESS_IN_NODE",
        "N8N_SECURE_COOKIE",
        "META_OUTPUT_PATH",
        "META_PUBLISH_MODE",
        "META_R2_UPLOAD_URL",
        "META_R2_UPLOAD_TOKEN",
    ):
        assert required_var in env_text

    if isinstance(env, dict):
        assert str(env["N8N_BLOCK_ENV_ACCESS_IN_NODE"]).lower() == "false"
        assert str(env["DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED"]).endswith(":-true}")
    else:
        assert any(str(item).startswith("N8N_BLOCK_ENV_ACCESS_IN_NODE=false") for item in env)
        assert any(
            str(item).startswith("DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED=")
            and str(item).endswith(":-true}")
            for item in env
        )


@pytest.mark.skipif(
    not OUTPUT_META_PATH.is_file(),
    reason="Local gitignored meta-n8n/output/meta.json not present",
)
def test_checked_in_output_meta_json_passes_schema_and_ambr_semantics() -> None:
    assert OUTPUT_META_PATH.is_file()
    raw = json.loads(OUTPUT_META_PATH.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    _validate_against_schema(raw, schema, schema)
    meta = parse_meta(raw)

    assert len(meta.characters) >= 30
    assert len(meta.teams) >= 15
    assert len({t.rank for t in meta.teams}) >= 10
    assert {t.mode for t in meta.teams} >= {"abyss", "stygian", "theater"}
    assert {c.tier for c in meta.characters} == set(VALID_TIERS)

    if AMBR_72F1_DIR.is_dir():
        ambr = _read_cached(AMBR_72F1_DIR)
        assert validate_meta_semantics(meta, ambr) == ()
    else:
        assert validate_meta_semantics(meta) == ()


def test_workflow_build_llm_prompt_js_extracts_next_data_and_fails_on_empty_sources(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node executable not available")

    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    prompt_node = next(n for n in workflow["nodes"] if n["name"] == "Build LLM Prompt")
    prompt_js = prompt_node["parameters"]["jsCode"]

    next_data_payload = {
        "props": {
            "pageProps": {
                "tierList": [
                    {"name": "Mavuika", "tier": "S+", "role": "On-Field DPS", "notes": "Melt"},
                    {"name": "Skirk", "tier": "S+", "role": "On-Field DPS", "notes": "Freeze"},
                    {"name": "Escoffier", "tier": "S+", "role": "Sub-DPS", "notes": "Cryo shred"},
                ]
                * 3
            }
        }
    }
    html_next_data = (
        '<html><head><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(next_data_payload)
        + "</script></head><body><main>Fallback text</main></body></html>"
    )
    flight_blob = '1:[{"team":"Flins Ineffa Columbina Sucrose","mode":"abyss","usage":39.4}]' * 4
    html_flight = (
        "<html><body><script>self.__next_f.push([1,"
        + json.dumps(flight_blob)
        + "])</script></body></html>"
    )

    runner_js = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const fn = new Function('$input', '$', 'require', input.jsCode);
const cfg = {
  defaultVersion: '7.2-2026w49',
  gameVersion: '7.2',
  outputPath: '/data/meta/meta.json',
  publishMode: 'local',
  llmModel: 'gpt-4o-mini',
  abyssUrl: 'https://genshin.gg/tier-list/',
  theaterUrl: 'https://genshin.gg/teams/',
  kqmUrl: 'https://genshin.gg/builds/',
  helperUrl: 'https://genshin-builds.com/en/teams',
};
const fakeRequire = (mod) => {
  if (mod === 'fs') return { readFileSync: () => '{}' };
  throw new Error('Unexpected require: ' + mod);
};

const results = {};
for (const [caseName, nodes] of Object.entries(input.cases)) {
  const $input = { all: () => [{ json: { ok: true } }] };
  const $ = (name) => {
    if (name === 'Config / Context') return { first: () => ({ json: cfg }) };
    if (nodes[name]) return { all: () => [{ json: nodes[name] }] };
    return { all: () => [{ json: { statusCode: 404, data: '' } }] };
  };
  try {
    const out = fn($input, $, fakeRequire);
    const body = out[0].json.llmRequestBody;
    results[caseName] = {
      ok: true,
      validSourceCount: out[0].json.validSourceCount,
      systemPrompt: body.messages[0].content,
      userPrompt: JSON.parse(body.messages[1].content),
    };
  } catch (err) {
    results[caseName] = { ok: false, error: String(err && err.message ? err.message : err) };
  }
}
process.stdout.write(JSON.stringify(results));
"""
    runner_file = tmp_path / "prompt_runner.js"
    data_file = tmp_path / "prompt_data.json"
    runner_file.write_text(runner_js, encoding="utf-8")
    data_file.write_text(
        json.dumps(
            {
                "jsCode": prompt_js,
                "cases": {
                    "structured": {
                        "Fetch Spiral Abyss Usage": {"statusCode": 200, "data": html_next_data},
                        "Fetch Imaginarium Theater Usage": {"statusCode": 200, "data": html_flight},
                        "Fetch KeqingMains Guides": {
                            "statusCode": 500,
                            "data": "Server Error" * 40,
                        },
                        "Fetch Helper Team Guides": {"statusCode": 200, "data": "short"},
                    },
                    "all_failed": {
                        "Fetch Spiral Abyss Usage": {
                            "statusCode": 503,
                            "data": "Service Unavailable",
                        },
                        "Fetch Imaginarium Theater Usage": {"error": "ETIMEDOUT"},
                        "Fetch KeqingMains Guides": {"statusCode": 200, "data": "<html></html>"},
                        "Fetch Helper Team Guides": {"statusCode": 404, "data": ""},
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run([node, str(runner_file), str(data_file)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    results = json.loads(proc.stdout)

    ok_res = results["structured"]
    assert ok_res["ok"] is True
    assert ok_res["validSourceCount"] == 2
    assert "Finale of the Deep Galleries" in ok_res["systemPrompt"]
    assert "The Widsith" in ok_res["systemPrompt"]

    excerpts = {e["name"]: e for e in ok_res["userPrompt"]["fetched_excerpts"]}
    assert "[NEXT_DATA]" in excerpts["Prydwen Tier List"]["excerpt"]
    assert "Mavuika" in excerpts["Prydwen Tier List"]["excerpt"]
    assert "[NEXT_FLIGHT]" in excerpts["Genshin.gg Meta Teams"]["excerpt"]
    assert "Flins Ineffa" in excerpts["Genshin.gg Meta Teams"]["excerpt"]
    assert excerpts["KeqingMains Quick Guides"]["error"] == "HTTP 500"
    assert excerpts["KeqingMains Quick Guides"]["excerpt"] == ""
    assert "Excerpt too short" in excerpts["GenshinBuilds Meta Teams"]["error"]
    assert "Game8 Best Teams" in excerpts
    assert "Prydwen Character Builds" in excerpts

    fail_res = results["all_failed"]
    assert fail_res["ok"] is False
    assert "All meta sources failed" in fail_res["error"]
