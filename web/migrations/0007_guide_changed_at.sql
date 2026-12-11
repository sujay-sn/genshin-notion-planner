-- When a video's title, description or chapters last changed. last_seen moves on
-- every scan, so the matching pipeline asks for videos by this instead and only
-- re-matches the ones whose text is new.

ALTER TABLE guide_videos ADD COLUMN changed_at TEXT;

UPDATE guide_videos SET changed_at = last_seen WHERE changed_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_guide_videos_changed ON guide_videos (changed_at);
