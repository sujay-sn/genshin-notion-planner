-- M13 stage 1: everything the user sets lives in D1 (DESIGN.md section 16, M13 plan).
-- Booleans are 0/1. Nullable numbers mean "not set"; the planner falls back to auto-pilot.

-- Per-character build settings, keyed by HoYo ID. Building, priority and the targets only
-- apply while manual_override is 1; ascended_at_cap always applies.
CREATE TABLE IF NOT EXISTS character_settings (
  hoyo_id INTEGER PRIMARY KEY,
  manual_override INTEGER NOT NULL DEFAULT 0 CHECK (manual_override IN (0, 1)),
  building INTEGER NOT NULL DEFAULT 0 CHECK (building IN (0, 1)),
  priority INTEGER CHECK (priority IS NULL OR priority BETWEEN 1 AND 99),
  target_level INTEGER CHECK (target_level IS NULL OR target_level BETWEEN 1 AND 90),
  target_normal INTEGER CHECK (target_normal IS NULL OR target_normal BETWEEN 1 AND 10),
  target_skill INTEGER CHECK (target_skill IS NULL OR target_skill BETWEEN 1 AND 10),
  target_burst INTEGER CHECK (target_burst IS NULL OR target_burst BETWEEN 1 AND 10),
  ascended_at_cap INTEGER NOT NULL DEFAULT 0 CHECK (ascended_at_cap IN (0, 1)),
  updated_at TEXT NOT NULL
);

-- Team pins, keyed by the meta team key. active only applies while manual_override is 1.
CREATE TABLE IF NOT EXISTS team_settings (
  team_key TEXT PRIMARY KEY,
  manual_override INTEGER NOT NULL DEFAULT 0 CHECK (manual_override IN (0, 1)),
  active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
  updated_at TEXT NOT NULL
);

-- When a local specialty was last collected, keyed "item:<HoYo item ID>" or "name:<name>".
-- The planner adds the respawn time (SPECIALTY_RESPAWN_HOURS) to work out when it's back.
CREATE TABLE IF NOT EXISTS material_collections (
  item_key TEXT PRIMARY KEY,
  collected_at TEXT NOT NULL
);
