-- D1 SQLite schema for Genshin Notion Planner local web dashboard (M11a).

CREATE TABLE IF NOT EXISTS snapshots (
  id TEXT PRIMARY KEY,
  schema_version INTEGER NOT NULL,
  server_day TEXT NOT NULL,
  title TEXT NOT NULL,
  generated_at TEXT NOT NULL,
  is_server_monday INTEGER NOT NULL,
  next_reset_utc TEXT NOT NULL,
  local_tz TEXT NOT NULL,
  current_resin INTEGER,
  max_resin INTEGER,
  resin_full_at_utc TEXT,
  meta_version TEXT,
  game_version TEXT,
  r2_key TEXT NOT NULL,
  payload_json TEXT,
  ingested_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_ingested_at
  ON snapshots (ingested_at DESC);

CREATE INDEX IF NOT EXISTS idx_snapshots_server_day
  ON snapshots (server_day, ingested_at DESC);

CREATE TABLE IF NOT EXISTS characters (
  char_key TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL,
  hoyo_id INTEGER,
  name TEXT NOT NULL,
  element TEXT,
  weapon_type TEXT,
  rarity INTEGER,
  level INTEGER,
  constellation INTEGER,
  priority INTEGER,
  building INTEGER NOT NULL DEFAULT 0,
  build_status TEXT,
  build_check TEXT,
  recommended_set TEXT,
  weapon_name TEXT,
  weapon_target TEXT,
  meta_tier TEXT,
  meta_role TEXT,
  readiness_score REAL,
  icon TEXT,
  cover TEXT,
  data_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_characters_building_priority
  ON characters (building DESC, priority ASC, name ASC);

CREATE TABLE IF NOT EXISTS teams (
  team_key TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL,
  name TEXT NOT NULL,
  archetype TEXT,
  mode TEXT,
  meta_rank INTEGER,
  usage_pct REAL,
  active INTEGER NOT NULL DEFAULT 0,
  readiness_pct INTEGER,
  is_ready INTEGER,
  notes TEXT,
  icon_url TEXT,
  data_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_teams_active_rank
  ON teams (active DESC, meta_rank ASC, name ASC);

CREATE TABLE IF NOT EXISTS materials (
  mat_key TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL,
  item_id INTEGER,
  page_id TEXT,
  name TEXT NOT NULL,
  type TEXT NOT NULL,
  source TEXT,
  region TEXT,
  farm_days_json TEXT NOT NULL,
  resin_cost INTEGER,
  short_by INTEGER,
  back_at TEXT,
  map_link TEXT,
  icon TEXT,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_materials_short_by
  ON materials (short_by DESC, name ASC);

CREATE TABLE IF NOT EXISTS sync_logs (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT,
  status TEXT NOT NULL,
  source TEXT NOT NULL,
  server_day TEXT,
  schema_version INTEGER,
  characters_count INTEGER NOT NULL DEFAULT 0,
  teams_count INTEGER NOT NULL DEFAULT 0,
  materials_count INTEGER NOT NULL DEFAULT 0,
  warnings_count INTEGER NOT NULL DEFAULT 0,
  r2_key TEXT,
  message TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sync_logs_created_at
  ON sync_logs (created_at DESC);
