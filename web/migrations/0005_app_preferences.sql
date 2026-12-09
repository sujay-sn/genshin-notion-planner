-- App-wide choices the planner reads with the other settings, one row per key.
-- resin_mode: how resin is split between the building teams, "balanced" or "finish_first".
-- A missing row means the default ("balanced").
CREATE TABLE IF NOT EXISTS app_preferences (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
