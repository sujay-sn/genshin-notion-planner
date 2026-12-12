"""Builds workflows/guides-match.json from the Code node sources in this folder.

n8n keeps each Code node's script inside the workflow JSON, which is hard to read,
test or review. The scripts live here as plain .js files instead; lib.js goes in
front of each one. Run from the repo root after changing any of them:

    python meta-n8n/guides-match/build.py

tests/test_guides_workflow.py fails if the checked-in JSON is out of date.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / "workflows" / "guides-match.json"

USER_AGENT = "Leyline guides-match (n8n)"


def _id(n: int) -> str:
    return f"b2000001-0000-4000-8000-{n:012d}"


def _code(name: str, n: int, source: str, position: list[int]) -> dict[str, Any]:
    lib = (HERE / "lib.js").read_text(encoding="utf-8")
    body = (HERE / source).read_text(encoding="utf-8")
    return {
        "parameters": {"mode": "runOnceForAllItems", "jsCode": f"{lib}\n{body}"},
        "id": _id(n),
        "name": name,
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": position,
    }


def _get(
    name: str,
    n: int,
    url: str,
    position: list[int],
    *,
    auth: str | None = None,
    access: bool = False,
) -> dict[str, Any]:
    headers = [{"name": "User-Agent", "value": USER_AGENT}]
    if auth:
        headers.append({"name": "Authorization", "value": auth})
    options: dict[str, Any] = {
        "response": {"response": {"responseFormat": "json"}},
        "timeout": 30000,
    }
    if access:
        # The deployed app sits behind Cloudflare Access: send the service token, and
        # don't follow a redirect, which only leads to Access's login page.
        headers += _access_headers()
        options["redirect"] = {"redirect": {"followRedirects": False}}
    return {
        "parameters": {
            "method": "GET",
            "url": url,
            "sendHeaders": True,
            "headerParameters": {"parameters": headers},
            "options": options,
        },
        "id": _id(n),
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": position,
        "retryOnFail": True,
        "maxTries": 3,
        "waitBetweenTries": 2000,
    }


def _access_headers() -> list[dict[str, str]]:
    """The deployed app sits behind Cloudflare Access: these carry n8n's service token."""
    return [
        {"name": "CF-Access-Client-Id", "value": "={{ $env.CF_ACCESS_CLIENT_ID || '' }}"},
        {"name": "CF-Access-Client-Secret", "value": "={{ $env.CF_ACCESS_CLIENT_SECRET || '' }}"},
    ]


def _if_publish(name: str, n: int, modes: str, position: list[int]) -> dict[str, Any]:
    """Passes the item on when GUIDES_PUBLISH_MODE is one of ``modes`` (a regex)."""
    return {
        "parameters": {
            "conditions": {
                "options": {
                    "caseSensitive": False,
                    "leftValue": "",
                    "typeValidation": "strict",
                    "version": 2,
                },
                "conditions": [
                    {
                        "id": f"cond-{name.lower().replace(' ', '-')}",
                        "leftValue": "={{ $('Config').first().json.publishMode }}",
                        "rightValue": f"^({modes})$",
                        "operator": {"type": "string", "operation": "regex"},
                    }
                ],
                "combinator": "and",
            },
            "options": {},
        },
        "id": _id(n),
        "name": name,
        "type": "n8n-nodes-base.if",
        "typeVersion": 2.2,
        "position": position,
    }


def _merge(name: str, n: int, position: list[int]) -> dict[str, Any]:
    return {
        "parameters": {"mode": "append"},
        "id": _id(n),
        "name": name,
        "type": "n8n-nodes-base.merge",
        "typeVersion": 3,
        "position": position,
    }


def _link(*targets: tuple[str, int]) -> dict[str, Any]:
    return {"main": [[{"node": t, "type": "main", "index": i} for t, i in targets]]}


def build() -> dict[str, Any]:
    cfg = "$('Config').first().json"
    detail = _get(
        "Fetch Quest Detail",
        11,
        f"={{{{ {cfg}.ambrBaseUrl + '/quest/' + $json.id }}}}",
        [1560, 420],
    )
    # One request per chapter, a few at a time; a missing chapter only loses its sub-quests.
    detail["parameters"]["options"]["batching"] = {"batch": {"batchSize": 4, "batchInterval": 300}}
    detail["onError"] = "continueRegularOutput"

    nodes = [
        {
            "parameters": {
                "rule": {"interval": [{"field": "days", "triggerAtHour": 5, "triggerAtMinute": 17}]}
            },
            "id": _id(1),
            "name": "Schedule Trigger",
            "type": "n8n-nodes-base.scheduleTrigger",
            "typeVersion": 1.2,
            "position": [140, 300],
        },
        {
            "parameters": {},
            "id": _id(2),
            "name": "Manual Trigger",
            "type": "n8n-nodes-base.manualTrigger",
            "typeVersion": 1,
            "position": [140, 520],
        },
        _code("Config", 3, "config.js", [380, 420]),
        _get(
            "Fetch Guide Videos",
            4,
            "={{ $json.apiUrl + '/api/guides/videos' }}",
            [640, 220],
            auth="={{ 'Bearer ' + $env.GUIDES_SYNC_TOKEN }}",
            access=True,
        ),
        _get("Fetch Amber Quests", 5, "={{ $json.ambrBaseUrl + '/quest' }}", [640, 420]),
        _get(
            "Fetch Amber Achievements", 6, "={{ $json.ambrBaseUrl + '/achievement' }}", [640, 620]
        ),
        _merge("Merge Fetches A", 7, [900, 320]),
        _merge("Merge Fetches", 8, [1100, 420]),
        _code("Pick Quest Details", 9, "pick-details.js", [1320, 420]),
        detail,
        _code("Plain Match", 12, "plain-match.js", [1800, 420]),
        {
            "parameters": {
                "conditions": {
                    "options": {
                        "caseSensitive": True,
                        "leftValue": "",
                        "typeValidation": "strict",
                        "version": 2,
                    },
                    "conditions": [
                        {
                            "id": "cond-needs-llm",
                            "leftValue": "={{ $json.needsLlm }}",
                            "rightValue": "",
                            "operator": {
                                "type": "boolean",
                                "operation": "true",
                                "singleValue": True,
                            },
                        }
                    ],
                    "combinator": "and",
                },
                "options": {},
            },
            "id": _id(13),
            "name": "If Needs LLM",
            "type": "n8n-nodes-base.if",
            "typeVersion": 2.2,
            "position": [2040, 420],
        },
        {
            "parameters": {
                "method": "POST",
                "url": f"={{{{ {cfg}.llmBaseUrl + '/chat/completions' }}}}",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [
                        {
                            "name": "Authorization",
                            "value": "={{ 'Bearer ' + $env.META_LLM_API_KEY }}",
                        },
                        {"name": "Content-Type", "value": "application/json"},
                    ]
                },
                "sendBody": True,
                "specifyBody": "json",
                "jsonBody": "={{ JSON.stringify($json.llmRequestBody) }}",
                "options": {"timeout": 180000},
            },
            "id": _id(14),
            "name": "LLM: Match Leftovers",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [2280, 320],
            "retryOnFail": True,
            "maxTries": 2,
            "waitBetweenTries": 3000,
        },
        _code("Assemble guides.json", 15, "assemble.js", [2520, 420]),
        _if_publish("If Publish Local", 17, "local|both", [2760, 320]),
        _code("Write guides.json", 16, "write.js", [3000, 320]),
        _if_publish("If Publish to App", 18, "r2_worker|both", [2760, 540]),
        {
            # The app keeps it in R2 for gplanner, which no longer runs next to n8n.
            "parameters": {
                "method": "PUT",
                "url": f"={{{{ {cfg}.apiUrl + '/api/guides/matches' }}}}",
                "sendHeaders": True,
                "headerParameters": {
                    "parameters": [
                        {
                            "name": "Authorization",
                            "value": "={{ 'Bearer ' + $env.META_R2_UPLOAD_TOKEN }}",
                        },
                        {"name": "Content-Type", "value": "application/json"},
                        *_access_headers(),
                    ]
                },
                "sendBody": True,
                "contentType": "raw",
                "rawContentType": "application/json",
                "body": "={{ $json.guidesJson }}",
                "options": {
                    "timeout": 30000,
                    "redirect": {"redirect": {"followRedirects": False}},
                },
            },
            "id": _id(19),
            "name": "Upload guides.json",
            "type": "n8n-nodes-base.httpRequest",
            "typeVersion": 4.2,
            "position": [3000, 540],
            "retryOnFail": True,
            "maxTries": 3,
            "waitBetweenTries": 2000,
        },
    ]
    connections = {
        "Schedule Trigger": _link(("Config", 0)),
        "Manual Trigger": _link(("Config", 0)),
        "Config": _link(
            ("Fetch Guide Videos", 0), ("Fetch Amber Quests", 0), ("Fetch Amber Achievements", 0)
        ),
        "Fetch Guide Videos": _link(("Merge Fetches A", 0)),
        "Fetch Amber Quests": _link(("Merge Fetches A", 1)),
        "Merge Fetches A": _link(("Merge Fetches", 0)),
        "Fetch Amber Achievements": _link(("Merge Fetches", 1)),
        "Merge Fetches": _link(("Pick Quest Details", 0)),
        "Pick Quest Details": _link(("Fetch Quest Detail", 0)),
        "Fetch Quest Detail": _link(("Plain Match", 0)),
        "Plain Match": _link(("If Needs LLM", 0)),
        "If Needs LLM": {
            "main": [
                [{"node": "LLM: Match Leftovers", "type": "main", "index": 0}],
                [{"node": "Assemble guides.json", "type": "main", "index": 0}],
            ]
        },
        "LLM: Match Leftovers": _link(("Assemble guides.json", 0)),
        "Assemble guides.json": _link(("If Publish Local", 0), ("If Publish to App", 0)),
        "If Publish Local": {
            "main": [[{"node": "Write guides.json", "type": "main", "index": 0}], []]
        },
        "If Publish to App": {
            "main": [[{"node": "Upload guides.json", "type": "main", "index": 0}], []]
        },
    }
    return {
        "name": "Exploration Guides Matching",
        "active": False,
        "settings": {"executionOrder": "v1", "timezone": "UTC"},
        "meta": {"instanceId": "genshin-notion-planner-guides-match"},
        "tags": [],
        "pinData": {},
        "versionId": "1",
        "nodes": nodes,
        "connections": connections,
    }


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(HERE.parent.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
