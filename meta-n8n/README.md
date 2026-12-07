# Weekly Meta Pipeline (`meta-n8n/`)

Local-first self-hosted **n8n** + **Postgres** pipeline that fetches Genshin Impact endgame usage (Spiral Abyss & Imaginarium Theater) and theorycrafting build guides (KeqingMains & Genshin Helper Team), normalizes them via an OpenAI-compatible LLM into a strict `schema_version: 1` **`meta.json`**, and publishes locally (`meta-n8n/output/meta.json`) or to Cloudflare R2.

The setup runs locally on Docker Desktop for Windows first, and uses the exact same container image, workflow JSON, and environment interface for **M11b** deployment on Cloudflare Containers + Neon Postgres + Cloudflare R2 + Cloudflare Access (`n8n.<yourdomain>`).

---

## Directory Layout

```text
meta-n8n/
├── .env.example              # Environment template (copy to meta-n8n/.env; never commit .env)
├── Dockerfile                # M11b-ready n8n image extending docker.n8n.io/n8nio/n8n:1.80.3
├── docker-compose.yml        # Local-first n8n + Postgres 16 stack
├── output/
│   └── .gitkeep              # Local write target (/data/meta/meta.json -> meta-n8n/output/meta.json)
├── schema/
│   └── meta.schema.json      # Strict JSON Schema (Draft 2020-12) shared with gplanner.meta.schema
└── workflows/
    └── weekly-meta.json      # Exportable n8n 1.80.3 workflow JSON (active: false)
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
   - **Config / Context** reads `$env.META_*` configuration and source URLs.
   - Six parallel **HTTP Request** nodes fetch live v7.2 tier-list, teams, theorycrafting guides, and character builds (`prydwen.gg/genshin-impact/tier-list`, `genshin.gg/teams/`, `keqingmains.com/`, `genshin-builds.com/en/teams`, `game8.co/games/Genshin-Impact/archives/301819`, and `prydwen.gg/genshin-impact/characters`, all overridable via `META_*_SOURCE_URL`; `retryOnFail` + `continueRegularOutput`).
   - **Merge** nodes join all six branches before **Build LLM Prompt** runs once.
   - **Normalize Meta via LLM** calls `${META_LLM_BASE_URL}/chat/completions` with `response_format: { type: "json_object" }`.
   - **Validate & Normalize** strips any markdown fences and enforces every rule in `meta-n8n/schema/meta.schema.json` (throwing on any violation so invalid output never overwrites `meta.json`).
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
| `META_R2_UPLOAD_TOKEN` | *(blank)* | Bearer secret stored in Cloudflare Container secrets |

---

## 4. M11b Cloudflare Container Migration Guide

When deploying to Cloudflare Workers + Containers:

1. **Build Image**: `meta-n8n/Dockerfile` extends `docker.n8n.io/n8nio/n8n:1.80.3`, bakes `workflows/weekly-meta.json` and `schema/meta.schema.json` into `/data/workflows/` and `/data/schema/`, and exposes port `5678`.
2. **External Postgres (Neon)**: Create a Neon database and set `DB_POSTGRESDB_HOST`, `DB_POSTGRESDB_DATABASE`, `DB_POSTGRESDB_USER`, `DB_POSTGRESDB_PASSWORD`, `DB_POSTGRESDB_SSL_ENABLED=true`, and `DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED=true` so workflow state and credentials persist across container sleeps.
3. **Cloudflare Access**: Place `n8n.<yourdomain>` behind a Cloudflare Access application policy so only authorized operators can reach the n8n editor UI.
4. **R2 Publish**: Set `META_PUBLISH_MODE=r2_worker`, `META_R2_UPLOAD_URL`, and `META_R2_UPLOAD_TOKEN` as container secrets, and configure `META_URL` + `META_TOKEN` in `gplanner`'s `.env` to fetch `meta.json` from the Worker endpoint.
