# Weekly Meta Pipeline (`meta-n8n/`)

Local-first self-hosted **n8n** + **Postgres** pipeline that fetches Genshin Impact endgame usage (Spiral Abyss & Imaginarium Theater) and theorycrafting build guides (KeqingMains & Genshin Helper Team), normalizes them via an OpenAI-compatible LLM into a strict `schema_version: 1` **`meta.json`**, and publishes locally (`meta-n8n/output/meta.json`) or to Cloudflare R2.

The setup runs locally on Docker Desktop for Windows first. In production the same image, workflow JSON and environment run on a Google Cloud e2-micro with SQLite, reached only through a Cloudflare Tunnel behind Cloudflare Access (`n8n.sujaysn.dev`). See [`vm/README.md`](vm/README.md).

---

## Directory Layout

```text
meta-n8n/
├── .env.example              # Environment template (copy to meta-n8n/.env; never commit .env)
├── Dockerfile                # M11b-ready n8n image extending docker.n8n.io/n8nio/n8n:1.80.3
├── docker-compose.yml        # Local-first n8n + Postgres 16 stack
├── output/
│   └── .gitkeep              # Local write target (/data/meta/meta.json -> meta-n8n/output/meta.json)
├── guides-match/             # Code node sources for guides-match.json, plus build.py
├── schema/
│   ├── meta.schema.json      # Strict JSON Schema (Draft 2020-12) shared with gplanner.meta.schema
│   └── guides.schema.json    # Schema for guides.json (exploration guide matching)
└── workflows/
    ├── weekly-meta.json      # Exportable n8n 1.80.3 workflow JSON (active: false)
    └── guides-match.json     # Built from guides-match/; don't edit by hand
```

---

## 1. Local Setup (Docker Desktop on Windows)

1. **Create `meta-n8n/.env`** from the template (never commit `meta-n8n/.env`):
   ```powershell
   Copy-Item meta-n8n\.env.example meta-n8n\.env
   ```
2. **Edit `meta-n8n/.env`**:
   - Set a strong random `N8N_ENCRYPTION_KEY` (keep it safe—changing it invalidates stored n8n credentials).
   - Set `META_LLM_API_KEY` (and adjust `META_LLM_BASE_URL` / `META_LLM_MODEL` if using a different OpenAI-compatible provider).
   - Leave `META_PUBLISH_MODE=local` and `META_OUTPUT_PATH=/data/meta/meta.json` for local output.
3. **Validate Compose configuration**:
   ```powershell
   docker compose -f meta-n8n/docker-compose.yml --env-file meta-n8n/.env config -q
   ```
4. **Start n8n + Postgres**:
   ```powershell
   docker compose -f meta-n8n/docker-compose.yml --env-file meta-n8n/.env up -d
   ```
   n8n UI will be available at `http://localhost:5678`.

---

## 2. Import & Run the Weekly Workflow

1. Open `http://localhost:5678` and complete initial local owner setup.
2. Click **Add workflow → Import from File...** and select `meta-n8n/workflows/weekly-meta.json` (mounted read-only inside the container at `/data/workflows/weekly-meta.json`). If importing via the n8n CLI after owner setup, pass `--separate --input=/data/workflows` (single-workflow object format).
3. Leave the workflow **inactive** during initial testing, then click **Test workflow** (Manual Trigger) to execute:
   - **Config / Context** reads `$env.META_*` configuration, per-stage model settings (`META_LLM_TEAMS_MODEL`, `META_LLM_BUILDS_MODEL`, `META_LLM_MAX_TOKENS`, `META_CHAR_BATCH_SIZE`), and all 14 source URLs.
   - Fourteen parallel **HTTP Request** nodes fetch 11 live v7.2 web sources (`prydwen.gg` tier list & characters, `astravoy.net` team rankings & endgame meta, `genshin.aza.gg/spiral-abyss`, `genshin.gg` teams & builds, KeqingMains quick guides, `genshin-builds.com/en/teams`, and `game8.co` best teams & tier list) plus 3 canonical Project Amber JSON feeds (`gi.yatta.moe/api/v2/en/{avatar,weapon,reliquary}`), all overridable via `META_*` env vars (`retryOnFail` + `continueRegularOutput`).
   - **KeqingMains quick guides:** KQM has no quick-guide index, so the workflow reads `keqingmains.com/` for its `/q/<slug>-quickguide/` links, picks the guides in `META_KQM_GUIDES` (a comma-separated slug list; empty uses the built-in list of main DPS characters), and fetches each one, four at a time. The prompt step keeps each guide's archetype intros, example teams, limited-roster alternatives, ER, stat and set advice, and weapons, skipping the notation legend and teammate notes, and trims each guide to `META_KQM_GUIDE_CHARS` (default 12000). A guide that fails is listed as unavailable without failing the source.
   - **Merge** nodes join all 14 branches before **Build Teams & Roster Prompt**, which strips Next.js flight/HTML CSS & DOM boilerplate without truncating game data.
   - **LLM: Teams & Roster** (Stage 1, configurable via `META_LLM_TEAMS_MODEL`) extracts all distinct meta teams and full roster classification using minified single-line JSON.
   - **Split Character Batches** merges Stage 1 teams/roster with canonical Project Amber avatars and splits the full roster into batches (`META_CHAR_BATCH_SIZE`, default `20`).
   - **LLM: Character Builds Batch** (Stage 2, configurable via `META_LLM_BUILDS_MODEL`) generates build specs per batch grounded against Project Amber's canonical weapons and artifact sets, and **Assemble Meta Payload** merges all batches while checking `finish_reason` (`length`/`MAX_TOKENS`) on every response.
   - **Validate & Normalize** strips any markdown fences, enforces every rule in `meta-n8n/schema/meta.schema.json` + semantic guards (throwing on any violation so invalid output never overwrites `meta.json`), and pretty-prints `meta.json`.
   - **Publish Routing** (`If Publish Local` / `If Publish R2`) routes based on `META_PUBLISH_MODE` (`local`, `r2_worker`, or `both`):
     - `local` / `both`: atomically writes a temp file in `path.dirname(META_OUTPUT_PATH)` and renames it to `/data/meta/meta.json` (`meta-n8n/output/meta.json` on the host).
     - `r2_worker` / `both`: `PUT`s `meta.json` to `META_R2_UPLOAD_URL` with `Authorization: Bearer <META_R2_UPLOAD_TOKEN>`.
4. Verify the generated file with `gplanner` (from the repo root):
   ```powershell
   .venv\Scripts\python.exe -m gplanner.cli sync-meta --dry-run --file meta-n8n/output/meta.json
   ```
   Or set `META_FILE=meta-n8n/output/meta.json` in the repo `.env` and run `gplanner sync-meta`.
5. Once satisfied, toggle the workflow **Active** to enable the weekly Sunday `06:00 UTC` schedule trigger.

---

## 2b. Exploration Guides Matching (`guides-match.json`)

This workflow works out what each tracked KyoStinV guide video covers, so the Explore page can group videos by quest series, drop Archon quests and order videos by their prerequisites. It writes `guides.json` next to `meta.json`.

1. In `meta-n8n/.env`, set `GUIDES_SYNC_TOKEN` to the same value as `GUIDES_SYNC_TOKEN` in `web/.dev.vars`. Leave `GUIDES_API_URL` at `http://host.docker.internal:5173` to reach the Worker that `npm run dev` serves on this PC, or point it at the deployed Worker.
2. Start the Worker (`npm run dev` from `web/`) and open the playlists in Chrome with the Leyline extension, so the videos are in D1.
3. Import `meta-n8n/workflows/guides-match.json` the same way as the weekly workflow and run it with **Test workflow**.

What it does:

- **Fetch Guide Videos** calls `GET /api/guides/videos` with the guides token. **Fetch Amber Quests** and **Fetch Amber Achievements** read Project Amber's lists. A failed video fetch stops the run, so an old `guides.json` is never replaced by an empty one.
- **Pick Quest Details** finds the world quest series from regions that have achievements in `GUIDES_MIN_VERSION` or later (Amber's quest list carries no version, so the chapter's region icon stands in for it), and **Fetch Quest Detail** reads their sub-quest titles.
- **Plain Match** matches titles against chapter titles, sub-quests and achievements, with a small edit-distance fallback for typos, and sorts oculus routes, chest routes, Shrines, collectibles, local legends and unlocks by pattern. Prerequisites come from links in a description's Pre-Requirements block.
- **LLM: Match Leftovers** runs only when something is left: unmatched titles, and Pre-Requirements written as names instead of links. Each video gets up to `GUIDES_MAX_CANDIDATES` Amber candidates and the model may only pick from them. A video whose title, description and Amber data haven't changed keeps last run's answer.
- **Assemble guides.json** drops any answer that names something it wasn't offered, checks every ID against Amber, and marks Archon quests `dropped_reason: "archon"`.
- **If Publish Local** / **If Publish to App** follow `GUIDES_PUBLISH_MODE` (`local`, `r2_worker` or `both`). **Write guides.json** replaces the local file in one step. **Upload guides.json** `PUT`s it to `GUIDES_API_URL/api/guides/matches` with `META_R2_UPLOAD_TOKEN` and the Access service token, so gplanner can read it with `GUIDES_URL` when n8n runs elsewhere. On the VM use `both`: the next run reuses earlier LLM answers from the local copy.

The Code node scripts live in `meta-n8n/guides-match/` as plain `.js` files. After changing one, rebuild the workflow from the repo root:

```powershell
.venv\Scripts\python.exe meta-n8n/guides-match/build.py
```

`tests/test_guides_workflow.py` runs each Code node under node against a fixture and fails if the checked-in workflow is out of date.

---

## 3. Environment Reference

| Variable | Local Default | M11b Production Value |
|---|---|---|
| `DB_POSTGRESDB_HOST` | `postgres` | Neon Postgres host (`*.neon.tech`) |
| `DB_POSTGRESDB_SSL_ENABLED` | `false` | `true` |
| `DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED` | `true` | `true` |
| `N8N_PROTOCOL` | `http` | `https` |
| `N8N_HOST` | `localhost` | `n8n.<yourdomain>` |
| `N8N_SECURE_COOKIE` | `false` | `true` |
| `WEBHOOK_URL` | `http://localhost:5678/` | `https://n8n.<yourdomain>/` |
| `N8N_BLOCK_ENV_ACCESS_IN_NODE` | `false` | `false` (required for `$env` in Code nodes) |
| `NODE_FUNCTION_ALLOW_BUILTIN` | `fs,path,crypto` | `fs,path,crypto` |
| `META_PUBLISH_MODE` | `local` | `r2_worker` (or `both`) |
| `META_OUTPUT_PATH` | `/data/meta/meta.json` | `/data/meta/meta.json` |
| `META_R2_UPLOAD_URL` | *(blank)* | `https://genshin.<yourdomain>/api/meta/upload` |
| `META_R2_UPLOAD_TOKEN` | *(blank)* | Bearer secret for the meta and guides.json uploads; on the VM it lives in `/opt/leyline/env/n8n.env` |
| `GUIDES_PUBLISH_MODE` | `local` | `local`, `r2_worker` or `both`: where guides.json goes (`both` on the VM) |
| `CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET` | *(blank)* | n8n's Cloudflare Access service token for the deployed app |

---

## 4. Production: the Google Cloud VM

n8n runs on a Google Cloud e2-micro with `docker-compose.vm.yml`. [`vm/README.md`](vm/README.md) is the runbook: bootstrap, env files, first start, workflow import, updates, logs and moving back to the PC.

### Superseded: Cloudflare Container plan

Kept for history. A sleeping Cloudflare Container misses n8n's own schedules and loses its disk, which is why the VM replaced this plan:

1. **Build Image**: `meta-n8n/Dockerfile` extends `docker.n8n.io/n8nio/n8n:1.80.3`, bakes `workflows/weekly-meta.json` and `schema/meta.schema.json` into `/data/workflows/` and `/data/schema/`, and exposes port `5678`.
2. **External Postgres (Neon)**: Create a Neon database and set `DB_POSTGRESDB_HOST`, `DB_POSTGRESDB_DATABASE`, `DB_POSTGRESDB_USER`, `DB_POSTGRESDB_PASSWORD`, `DB_POSTGRESDB_SSL_ENABLED=true`, and `DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED=true` so workflow state and credentials persist across container sleeps.
3. **Cloudflare Access**: Place `n8n.<yourdomain>` behind a Cloudflare Access application policy so only authorized operators can reach the n8n editor UI.
4. **R2 Publish**: Set `META_PUBLISH_MODE=r2_worker`, `META_R2_UPLOAD_URL`, and `META_R2_UPLOAD_TOKEN` as container secrets, and configure `META_URL` + `META_TOKEN` in `gplanner`'s `.env` to fetch `meta.json` from the Worker endpoint.
