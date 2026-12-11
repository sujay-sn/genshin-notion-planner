-- Exploration guides: KyoStinV playlists read by the Leyline extension, watch
-- positions, and what you've marked done. Only guide_progress is set by you; the
-- rest is what the extension last saw on YouTube.

CREATE TABLE IF NOT EXISTS guide_playlists (
  playlist_id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  region TEXT,
  version TEXT,
  tracked INTEGER NOT NULL DEFAULT 1,
  -- 1 when the extension saw the whole list (nothing left to load on scroll).
  complete INTEGER NOT NULL DEFAULT 0,
  video_count INTEGER,
  first_seen TEXT NOT NULL,
  last_scanned TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS guide_videos (
  video_id TEXT NOT NULL,
  playlist_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  title TEXT NOT NULL,
  duration_s INTEGER,
  description TEXT,
  chapters_json TEXT,
  last_seen TEXT NOT NULL,
  removed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (playlist_id, video_id)
);

CREATE INDEX IF NOT EXISTS idx_guide_videos_video ON guide_videos (video_id);

CREATE TABLE IF NOT EXISTS guide_watch (
  video_id TEXT PRIMARY KEY,
  -- YouTube's own watched bar on the playlist page, 0-100.
  watched_pct INTEGER,
  -- Furthest point reached on the watch page, in seconds.
  furthest_s INTEGER,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS guide_progress (
  video_id TEXT NOT NULL,
  -- 0 for the whole video, N for the Nth chapter of an oculus route.
  chapter INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK (status IN ('done', 'not_done', 'skipped')),
  set_at TEXT NOT NULL,
  PRIMARY KEY (video_id, chapter)
);
