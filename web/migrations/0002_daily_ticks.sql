-- M12: tick-off state for the Today page, one row per finished task per server day.

CREATE TABLE IF NOT EXISTS daily_ticks (
  server_day TEXT NOT NULL,
  task_key TEXT NOT NULL,
  done_at TEXT NOT NULL,
  PRIMARY KEY (server_day, task_key)
);
