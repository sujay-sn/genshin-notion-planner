# genshin-notion-planner

Plans what to farm today on a Genshin Impact account (Asia server): who you're building, what materials they still need, and where to spend resin. The plan shows up in a small web app, where you also set your own builds and team pins.

**Status:** M0–M13 implemented and verified locally: the web app is the interface, D1 holds your settings, and Notion is an optional copy. M11b (Cloudflare deployment) is on hold. Start with [docs/DESIGN.md](docs/DESIGN.md).

Commands: `gplanner run` plans the day from HoYoLAB, the weekly meta and the settings you made in the web app, writes `snapshot.json` and pushes it to `WEB_INGEST_URL`. When Notion is set up, it then copies the plan there; edits made in Notion are overwritten, so make changes in the app (`--no-notion` skips the copy). `refresh-map`, `refresh-ambr` and `sync-meta` refresh their caches, `push-web` pushes a saved snapshot, and `init-notion` sets up the Notion databases for that copy. Each takes `--dry-run`.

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
| [docs/DESIGN.md](docs/DESIGN.md) | The design: architecture, the optional Notion copy, time model, failure handling, build plan |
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

Credentials go in `.env`, copied from `.env.example`. Only the HoYoLAB keys and `GENSHIN_UID` are required; the web app and Notion keys are optional. `.env`, `*.har`, `.cache/` and `logs/` are all gitignored. HoYoLAB cookies work like a login, so never commit them or paste them anywhere.

## Note

This uses unofficial HoYoLAB endpoints, through genshin.py and the interactive map's own API. It isn't affiliated with HoYoverse and is meant for personal use. Those endpoints can change with any game update.
