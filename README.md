# Leyline

**AI-assisted recommendation and planning app for Genshin Impact.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-React%2019-3178C6?logo=typescript&logoColor=white)
![Cloudflare Workers](https://img.shields.io/badge/Cloudflare-Workers%20%2B%20D1%20%2B%20R2-F38020?logo=cloudflare&logoColor=white)
![n8n](https://img.shields.io/badge/n8n-LLM%20pipeline-EA4B71?logo=n8n&logoColor=white)

Leyline reads a live Genshin Impact account and the current meta, then answers the question you open the game with: what should I do today? It works out which teams and characters are worth building, which materials they're still short on, and how to spend the day's resin, run by run. The plan lives in a mobile-first web app where you tick things off as you go.

<!-- Screenshots go here: docs/images/today.png (phone) and docs/images/character.png (desktop). -->

## What it does

- **Today.** The server day, your resin and when it fills, and the reset countdown. Below that, the day's resin runs and the free overworld pickups worth grabbing. Tick each one off as you go. Ticking a local specialty starts its 48-hour respawn timer.
- **Recommendations.** The weekly meta is matched against the characters, constellations, weapons and artifacts you actually own. Leyline ranks the teams you can field, picks substitutes when someone's missing, and sets level, talent and weapon targets for each build.
- **Exact material needs.** Live shortages come straight from HoYoLAB for every character you're building, so there's no inventory to type in.
- **Your overrides.** Take over any build, pin a team or change a target in the app. The next run plans around what you set, and everything else stays on auto-pilot.
- **Roster, Character, Teams and Log pages** for the details, with official character art.

## How it works

```mermaid
flowchart LR
    guides["Community build guides"] --> n8n["n8n + LLM<br/>weekly meta pipeline"]
    amber[("Project Amber<br/>game data")] --> n8n
    n8n -->|"meta.json, schema-checked"| run
    hoyo[("HoYoLAB<br/>live account")] --> run["gplanner run<br/>Python planning engine"]
    amber --> run
    worker -->|"your settings"| run
    run -->|"daily snapshot"| worker["Hono API<br/>Cloudflare Workers"]
    worker <--> d1[("D1<br/>settings, ticks, plans")]
    worker <--> r2[("R2<br/>snapshots, meta")]
    app["React web app"] <--> worker
    run -.->|"optional, one way"| notion[("Notion copy")]
```

1. Once a week, an n8n workflow collects team and build guides from community sites and runs them through an LLM in two passes. The first pass pulls out the meta teams and the second writes per-character builds, both forced into a JSON schema. The result is checked against Project Amber's game data, so a weapon or artifact set that doesn't exist is dropped before it can reach the planner.
2. `gplanner run` pulls your roster, equipped gear and live material shortages from HoYoLAB, reads your settings from the app, and plans the whole day in memory: recommendations, build targets, material costs and the resin plan.
3. The plan goes to the Worker as one snapshot. The app reads it from D1, which also stores everything you set, so there's a single source of truth. A one-way copy into Notion is there if you want it.

## Engineering highlights

- **A pure planning engine.** The planning and time code never touches the network, and a test fails if it tries. Everything with I/O sits behind a small adapter, so when an unofficial API changes, one module breaks instead of the planner.
- **Time handled in one place.** Game logic runs on Asia server time (UTC+8, 04:00 reset) and the app shows Boston time, daylight saving included. All of it lives in one tested module.
- **Resin budgeting.** A two-pass allocator spends what you have plus what regenerates before reset. Weekly bosses come first, then day-locked talent and weapon domains, bosses and ley lines, and finally artifact domains. The first pass caps each character's share, so one build can't eat the whole day.
- **LLM output you can check.** Schema-constrained generation, artifact sets pinned to a list of real ones, cross-checks against game data, and a strict mode that refuses a bad meta file instead of planning from it.
- **Fails soft.** HoYoLAB, the meta sources and the Worker can all go down. When one does, the run falls back to cached data and says so on the plan.
- **Repeatable runs.** Running twice changes nothing the second time, Notion copy included.
- **Locked demo mode.** A `demo.` host (or `DEMO_ONLY=1`) serves a bundled, scrubbed snapshot and answers every write with `403`.
- **CI** runs the Python suite on Ubuntu and Windows with Python 3.11 and 3.13, and the web app's typecheck, Worker and UI tests and production build.

## Tech stack

| Part | Built with |
|---|---|
| Planning engine | Python 3.11+, asyncio, genshin.py, pytest, ruff |
| Web app | React 19, TypeScript, Vite, React Router |
| API and storage | Hono on Cloudflare Workers, D1 (SQLite), R2 |
| Meta pipeline | n8n, Postgres, LLM structured output, Docker Compose |
| Optional copy | Notion API |

## Run it locally

You'll need Python 3.11+ and Node 22. Docker Desktop is only needed for the meta pipeline.

```bash
git clone https://github.com/sujay-sn/leyline.git
cd leyline
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env             # add your HoYoLAB cookies and UID
```

Start the web app:

```bash
cd web
npm ci
cp .dev.vars.example .dev.vars   # pick a WEB_INGEST_TOKEN
npm run db:migrate:local
npm run dev
```

Then set `WEB_INGEST_URL=http://localhost:5173` and the same `WEB_INGEST_TOKEN` in `.env`, and plan the day:

```bash
gplanner run
```

Without the web app keys, `run` plans on auto-pilot and only writes `out/snapshot.json`. `--dry-run` prints the plan without writing anything, and `--no-notion` skips the Notion copy. The other commands refresh caches or push a saved snapshot: `refresh-map`, `refresh-ambr`, `sync-meta`, `push-web` and `init-notion`.

The meta pipeline has its own setup in [meta-n8n/README.md](meta-n8n/README.md). The planner reads the meta from `META_URL` or `META_FILE`, and falls back to the pipeline's local output in `meta-n8n/output/meta.json`.

### Optional: a daily run on Windows

You can keep running `gplanner run` by hand. If you'd rather have it run itself every day, register a Task Scheduler task:

```powershell
powershell -ExecutionPolicy Bypass -File tools\schedule_windows.ps1
```

It runs at 4:10 PM local time, after the server reset all year. `-At` picks another time and `-Unregister` removes the task. Each run appends to `logs/run.log`.

### Tests

```bash
pytest
ruff check . && ruff format --check .

cd web
npm run typecheck
npm test
npm run build
```

Tests never touch the network. The few that call real APIs are marked `@pytest.mark.live` and only run with `pytest -m live`.

## Project layout

| Path | What's there |
|---|---|
| [src/gplanner/](src/gplanner/) | The planning engine: HoYoLAB, Amber and meta clients, the pure `planner/` package, `clock.py`, the web app client and the optional Notion copy |
| [web/](web/) | The React app, the Hono Worker and the D1 migrations |
| [meta-n8n/](meta-n8n/) | The weekly meta pipeline: n8n workflow, JSON schema and Docker Compose setup |
| [data/](data/) | Hand-kept game data: domain days, artifact domains and material overrides |
| [tools/schedule_windows.ps1](tools/schedule_windows.ps1) | Optional: registers a daily Task Scheduler run |
| [tools/har_summary.py](tools/har_summary.py) | Turns a browser HAR capture into the scrubbed endpoint notes in [docs/endpoints.md](docs/endpoints.md) |
| [docs/DESIGN.md](docs/DESIGN.md) | The full design |

## Status

Everything runs end to end on my machine. Next up is deploying the app and the meta pipeline to Cloudflare behind Cloudflare Access, with a public read-only demo.

## Secrets and disclaimer

Credentials live in `.env` and `web/.dev.vars`. Both are gitignored, along with `*.har` captures, `.cache/`, `logs/` and `out/`. HoYoLAB cookies work like a login, so never commit them or paste them anywhere.

Leyline isn't affiliated with HoYoverse. It uses unofficial HoYoLAB endpoints, through genshin.py and the interactive map's own API, and those can change with any game update. Genshin Impact and its art belong to HoYoverse.
