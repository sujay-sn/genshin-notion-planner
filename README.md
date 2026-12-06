# genshin-notion-planner

Keeps a Notion planner in sync with a Genshin Impact account: who you're building, what materials they still need, and what to farm today on the Asia server. Each daily page has the official Teyvat Interactive Map embedded, so where to go is one tap away.

**Status:** M0–M11a implemented and verified locally (Notion planner + n8n meta pipeline + React/Hono Workers dashboard); M11b (Cloudflare deployment) on hold. Start with [docs/DESIGN.md](docs/DESIGN.md).

Commands: `gplanner init-notion`, `sync-roster`, `refresh-map`, `refresh-ambr`, `sync-meta`, `recommend`, `sync-needs`, `daily`, `push-web`, and `run`, which runs map, roster, recommend, needs, and daily in order (and pushes `snapshot.json` to `WEB_INGEST_URL` when configured). Each takes `--dry-run`.

## Scheduling

Register a daily Windows Task Scheduler run at 4:10 PM local time, after the server reset all year:

```
powershell -ExecutionPolicy Bypass -File tools\schedule_windows.ps1
```

Each run appends to `logs/run.log`. `-Unregister` removes the task, and `-At` picks another time.

## Development

```
python -m venv .venv
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .

cd web
npm ci
npm run typecheck
npm test
npm run build
```

Tests never touch the network. Tests that call real APIs are marked `@pytest.mark.live` and only run with `pytest -m live`.

## What's here

| Path | What it is |
|---|---|
| [docs/DESIGN.md](docs/DESIGN.md) | The design: architecture, Notion schema, time model, failure handling, build plan |
| [docs/endpoints.md](docs/endpoints.md) | Interactive map endpoints, captured and scrubbed |
| [data/](data/) | Domain days and material overrides, edited by hand |
| [tools/har_summary.py](tools/har_summary.py) | Turns a browser HAR export into a scrubbed endpoint summary |
| [tools/schedule_windows.ps1](tools/schedule_windows.ps1) | Registers the daily Task Scheduler run |
| [meta-n8n/](meta-n8n/README.md) | Local-first n8n + Postgres weekly meta pipeline (`meta.json`) |
| [web/](web/package.json) | React + Vite + Hono Cloudflare Workers companion app (D1 + R2) |
| `.env.example` | Every config key the planner will need, with secrets left blank |
| [CLAUDE.md](CLAUDE.md) | Project rules for Claude Code: secrets, time handling, tests, git |

## Capturing endpoints

Record the map in Chrome DevTools (Network tab, "Preserve log" on), export a HAR, then:

```
python tools/har_summary.py path/to/capture.har --out docs/endpoints.md
```

The script hides cookies, tokens, UIDs, device IDs and names. Still review the output before committing it, and keep raw `.har` files out of the repo (they're gitignored).

## Secrets

Credentials go in `.env`, copied from `.env.example`. `.env`, `*.har`, `.cache/` and `logs/` are all gitignored. HoYoLAB cookies work like a login, so never commit them or paste them anywhere.

## Note

This uses unofficial HoYoLAB endpoints, through genshin.py and the interactive map's own API. It isn't affiliated with HoYoverse and is meant for personal use. Those endpoints can change with any game update.
