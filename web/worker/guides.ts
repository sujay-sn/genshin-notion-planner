import type {
  GuideChapter,
  GuideMatchVideo,
  GuideMatchVideosResponse,
  GuidePlaylist,
  GuidePlaylistSync,
  GuideProgress,
  GuidesStateResponse,
  GuideStatus,
  GuideSyncRequest,
  GuideVideo,
  GuideVideoSync,
  GuideWatch,
} from "../src/types/snapshot.ts";
import { HttpValidationError } from "./validate.ts";

/** A playlist page with a few hundred videos and their titles stays well under this. */
export const MAX_GUIDE_SYNC_BYTES = 262_144;
export const MAX_GUIDE_PROGRESS_BYTES = 2_048;
const MAX_VIDEOS_PER_SYNC = 500;
const MAX_TITLE = 300;
const MAX_DESCRIPTION = 10_000;
const MAX_CHAPTERS = 100;
const MAX_SECONDS = 86_400;

const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const PLAYLIST_ID_RE = /^[A-Za-z0-9_-]{10,64}$/;
const STATUSES = new Set<GuideStatus>(["done", "not_done", "skipped"]);

// "Genshin Impact - Snezhnaya 7.2": the region, then the version the map area came with.
const REGION_PLAYLIST_RE = /^Genshin Impact\s*-\s*(.+?)\s+(\d+\.\d+)\s*$/;

function fail(message: string): never {
  throw new HttpValidationError(400, message);
}

function record(value: unknown, path: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) fail(`${path}: must be an object`);
  return value as Record<string, unknown>;
}

function text(value: unknown, path: string, max: number, allowEmpty = false): string {
  if (typeof value !== "string") fail(`${path}: must be a string`);
  const trimmed = value.trim();
  if (!allowEmpty && !trimmed) fail(`${path}: must not be empty`);
  if (trimmed.length > max) fail(`${path}: at most ${max} characters`);
  for (let i = 0; i < trimmed.length; i++) {
    const code = trimmed.charCodeAt(i);
    // Tabs and newlines are fine in a description; other control characters aren't.
    if ((code <= 0x1f && code !== 0x09 && code !== 0x0a && code !== 0x0d) || code === 0x7f) {
      fail(`${path}: must not contain control characters`);
    }
  }
  return trimmed;
}

function int(value: unknown, path: string, min: number, max: number): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) {
    fail(`${path}: must be an integer from ${min} to ${max}`);
  }
  return value;
}

function nullableInt(value: unknown, path: string, min: number, max: number): number | null {
  return value === null || value === undefined ? null : int(value, path, min, max);
}

export function videoId(value: unknown, path = "video_id"): string {
  if (typeof value !== "string" || !VIDEO_ID_RE.test(value)) fail(`${path}: not a YouTube video ID`);
  return value;
}

export function playlistId(value: unknown, path = "playlist_id"): string {
  if (typeof value !== "string" || !PLAYLIST_ID_RE.test(value)) fail(`${path}: not a YouTube playlist ID`);
  return value;
}

/** Region and version from a per-version playlist title, or nulls for any other playlist. */
export function parsePlaylistTitle(title: string): { region: string | null; version: string | null } {
  const match = REGION_PLAYLIST_RE.exec(title.trim());
  return match ? { region: match[1].trim(), version: match[2] } : { region: null, version: null };
}

function validateChapters(raw: unknown, path: string): GuideChapter[] {
  if (raw === undefined || raw === null) return [];
  if (!Array.isArray(raw)) fail(`${path}: must be an array`);
  if (raw.length > MAX_CHAPTERS) fail(`${path}: at most ${MAX_CHAPTERS} items`);
  let last = -1;
  return raw.map((item, idx) => {
    const c = record(item, `${path}[${idx}]`);
    const start = int(c.start_s, `${path}[${idx}].start_s`, 0, MAX_SECONDS);
    if (start <= last) fail(`${path}[${idx}].start_s: chapters must be in order`);
    last = start;
    return { title: text(c.title, `${path}[${idx}].title`, MAX_TITLE), start_s: start };
  });
}

export function validateGuideSync(raw: unknown): GuideSyncRequest {
  const body = record(raw, "<root>");
  if (body.kind === "playlist") {
    const videosRaw = body.videos;
    if (!Array.isArray(videosRaw)) fail("videos: must be an array");
    if (videosRaw.length > MAX_VIDEOS_PER_SYNC) fail(`videos: at most ${MAX_VIDEOS_PER_SYNC} items`);
    const seen = new Set<string>();
    const videos = videosRaw.map((item, idx) => {
      const path = `videos[${idx}]`;
      const v = record(item, path);
      const id = videoId(v.video_id, `${path}.video_id`);
      if (seen.has(id)) fail(`${path}.video_id: listed twice`);
      seen.add(id);
      return {
        video_id: id,
        position: int(v.position, `${path}.position`, 0, 10_000),
        title: text(v.title, `${path}.title`, MAX_TITLE),
        duration_s: nullableInt(v.duration_s, `${path}.duration_s`, 0, MAX_SECONDS),
        watched_pct: nullableInt(v.watched_pct, `${path}.watched_pct`, 0, 100),
      };
    });
    if (typeof body.complete !== "boolean") fail("complete: must be a boolean");
    const sync: GuidePlaylistSync = {
      kind: "playlist",
      playlist_id: playlistId(body.playlist_id),
      title: text(body.title, "title", MAX_TITLE),
      video_count: nullableInt(body.video_count, "video_count", 0, 10_000),
      complete: body.complete,
      videos,
    };
    return sync;
  }
  if (body.kind === "video") {
    const sync: GuideVideoSync = {
      kind: "video",
      video_id: videoId(body.video_id),
      duration_s: nullableInt(body.duration_s, "duration_s", 0, MAX_SECONDS),
      description:
        body.description === null || body.description === undefined
          ? null
          : text(body.description, "description", MAX_DESCRIPTION, true),
      chapters: validateChapters(body.chapters, "chapters"),
      furthest_s: nullableInt(body.furthest_s, "furthest_s", 0, MAX_SECONDS),
    };
    return sync;
  }
  fail('kind: must be "playlist" or "video"');
}

export interface GuideProgressUpdate {
  video_id: string;
  chapter: number;
  /** null clears your setting, so the app works the status out again. */
  status: GuideStatus | null;
}

export function validateGuideProgress(rawId: string, raw: unknown): GuideProgressUpdate {
  const body = record(raw, "<root>");
  const status = body.status;
  if (status !== null && (typeof status !== "string" || !STATUSES.has(status as GuideStatus))) {
    fail('status: must be "done", "not_done", "skipped" or null');
  }
  return {
    video_id: videoId(rawId),
    chapter: body.chapter === undefined ? 0 : int(body.chapter, "chapter", 0, MAX_CHAPTERS),
    status: status as GuideStatus | null,
  };
}

export function validatePlaylistTracking(raw: unknown): boolean {
  const body = record(raw, "<root>");
  if (typeof body.tracked !== "boolean") fail("tracked: must be a boolean");
  return body.tracked;
}

/* ---------- D1 ---------- */

export async function writePlaylistSync(db: D1Database, sync: GuidePlaylistSync, now: string): Promise<number> {
  const { region, version } = parsePlaylistTitle(sync.title);
  const statements = [
    db
      .prepare(
        `INSERT INTO guide_playlists (playlist_id, title, region, version, tracked, complete, video_count, first_seen, last_scanned)
         VALUES (?1, ?2, ?3, ?4, 1, ?5, ?6, ?7, ?7)
         ON CONFLICT (playlist_id) DO UPDATE SET
           title = excluded.title, region = excluded.region, version = excluded.version,
           complete = excluded.complete, video_count = excluded.video_count, last_scanned = excluded.last_scanned`,
      )
      .bind(sync.playlist_id, sync.title, region, version, sync.complete ? 1 : 0, sync.video_count, now),
  ];
  for (const v of sync.videos) {
    statements.push(
      db
        .prepare(
          `INSERT INTO guide_videos (video_id, playlist_id, position, title, duration_s, last_seen, changed_at, removed)
           VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?6, 0)
           ON CONFLICT (playlist_id, video_id) DO UPDATE SET
             changed_at = CASE WHEN guide_videos.title IS NOT excluded.title OR guide_videos.removed = 1
               THEN excluded.last_seen ELSE guide_videos.changed_at END,
             position = excluded.position, title = excluded.title,
             duration_s = COALESCE(excluded.duration_s, guide_videos.duration_s),
             last_seen = excluded.last_seen, removed = 0`,
        )
        .bind(v.video_id, sync.playlist_id, v.position, v.title, v.duration_s, now),
    );
    if (v.watched_pct !== null) {
      statements.push(
        db
          .prepare(
            `INSERT INTO guide_watch (video_id, watched_pct, updated_at) VALUES (?1, ?2, ?3)
             ON CONFLICT (video_id) DO UPDATE SET watched_pct = excluded.watched_pct, updated_at = excluded.updated_at`,
          )
          .bind(v.video_id, v.watched_pct, now),
      );
    }
  }
  if (sync.complete) {
    // Only a full list can say a video left the playlist.
    const ids = sync.videos.map((v) => v.video_id);
    statements.push(
      db
        .prepare(
          `UPDATE guide_videos SET removed = 1
           WHERE playlist_id = ?1 AND video_id NOT IN (SELECT value FROM json_each(?2))`,
        )
        .bind(sync.playlist_id, JSON.stringify(ids)),
    );
  }
  // D1 batches run in one transaction.
  for (let i = 0; i < statements.length; i += 90) {
    await db.batch(statements.slice(i, i + 90));
  }
  return sync.videos.length;
}

export async function writeVideoSync(db: D1Database, sync: GuideVideoSync, now: string): Promise<number> {
  const result = await db
    .prepare(
      `UPDATE guide_videos SET
         changed_at = CASE
           WHEN ?3 IS NOT NULL AND description IS NOT ?3 THEN ?5
           WHEN ?4 <> '[]' AND chapters_json IS NOT ?4 THEN ?5
           ELSE changed_at END,
         duration_s = COALESCE(?2, duration_s),
         description = COALESCE(?3, description),
         chapters_json = CASE WHEN ?4 = '[]' THEN chapters_json ELSE ?4 END,
         last_seen = ?5
       WHERE video_id = ?1`,
    )
    .bind(sync.video_id, sync.duration_s, sync.description, JSON.stringify(sync.chapters), now)
    .run();
  const changed = result.meta.changes ?? 0;
  if (changed > 0 && sync.furthest_s !== null) {
    // Keep the furthest point ever reached, not the latest position.
    await db
      .prepare(
        `INSERT INTO guide_watch (video_id, furthest_s, updated_at) VALUES (?1, ?2, ?3)
         ON CONFLICT (video_id) DO UPDATE SET
           furthest_s = MAX(COALESCE(guide_watch.furthest_s, 0), excluded.furthest_s),
           updated_at = excluded.updated_at`,
      )
      .bind(sync.video_id, sync.furthest_s, now)
      .run();
  }
  return changed;
}

export async function writeGuideProgress(db: D1Database, update: GuideProgressUpdate, now: string): Promise<void> {
  if (update.status === null) {
    await db
      .prepare("DELETE FROM guide_progress WHERE video_id = ?1 AND chapter = ?2")
      .bind(update.video_id, update.chapter)
      .run();
    return;
  }
  await db
    .prepare(
      `INSERT INTO guide_progress (video_id, chapter, status, set_at) VALUES (?1, ?2, ?3, ?4)
       ON CONFLICT (video_id, chapter) DO UPDATE SET status = excluded.status, set_at = excluded.set_at`,
    )
    .bind(update.video_id, update.chapter, update.status, now)
    .run();
}

export async function writePlaylistTracking(db: D1Database, id: string, tracked: boolean): Promise<boolean> {
  const result = await db
    .prepare("UPDATE guide_playlists SET tracked = ?2 WHERE playlist_id = ?1")
    .bind(id, tracked ? 1 : 0)
    .run();
  return (result.meta.changes ?? 0) > 0;
}

interface PlaylistRow {
  playlist_id: string;
  title: string;
  region: string | null;
  version: string | null;
  tracked: number;
  complete: number;
  video_count: number | null;
  first_seen: string;
  last_scanned: string;
}

interface VideoRow {
  video_id: string;
  playlist_id: string;
  position: number;
  title: string;
  duration_s: number | null;
  description: string | null;
  chapters_json: string | null;
  last_seen: string;
}

function parseChapters(raw: string | null): GuideChapter[] {
  if (!raw) return [];
  try {
    const value = JSON.parse(raw) as unknown;
    return Array.isArray(value) ? (value as GuideChapter[]) : [];
  } catch {
    return [];
  }
}

export const EMPTY_GUIDES: Omit<GuidesStateResponse, "read_only"> = {
  playlists: [],
  videos: [],
  watch: [],
  progress: [],
};

export async function readGuides(db: D1Database): Promise<Omit<GuidesStateResponse, "read_only">> {
  const [playlists, videos, watch, progress] = await db.batch([
    db.prepare("SELECT * FROM guide_playlists ORDER BY version DESC, first_seen DESC"),
    db.prepare(
      `SELECT video_id, playlist_id, position, title, duration_s, description, chapters_json, last_seen
       FROM guide_videos WHERE removed = 0 ORDER BY playlist_id, position`,
    ),
    db.prepare("SELECT video_id, watched_pct, furthest_s, updated_at FROM guide_watch"),
    db.prepare("SELECT video_id, chapter, status, set_at FROM guide_progress ORDER BY video_id, chapter"),
  ]);
  return {
    playlists: (playlists.results as unknown as PlaylistRow[]).map(
      (p): GuidePlaylist => ({ ...p, tracked: p.tracked === 1, complete: p.complete === 1 }),
    ),
    videos: (videos.results as unknown as VideoRow[]).map(
      ({ chapters_json, ...v }): GuideVideo => ({ ...v, chapters: parseChapters(chapters_json) }),
    ),
    watch: watch.results as unknown as GuideWatch[],
    progress: progress.results as unknown as GuideProgress[],
  };
}

/** `since` must be a full UTC timestamp, the same shape the Worker writes. */
const SINCE_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$/;

export function parseSince(raw: string | undefined): string | null {
  if (raw === undefined || raw === "") return null;
  if (!SINCE_RE.test(raw) || Number.isNaN(Date.parse(raw))) {
    fail("since must be a UTC timestamp like 2026-12-01T00:00:00Z");
  }
  return new Date(raw).toISOString();
}

interface MatchVideoRow extends Omit<GuideMatchVideo, "chapters"> {
  chapters_json: string | null;
}

/** Videos in tracked playlists whose text changed after `since` (all of them when null). */
export async function readMatchVideos(db: D1Database, since: string | null, now: string): Promise<GuideMatchVideosResponse> {
  const rows = await db
    .prepare(
      `SELECT v.video_id, v.playlist_id, p.title AS playlist_title, p.region, p.version, v.position, v.title,
              v.duration_s, v.description, v.chapters_json, COALESCE(v.changed_at, v.last_seen) AS changed_at
       FROM guide_videos v JOIN guide_playlists p ON p.playlist_id = v.playlist_id
       WHERE v.removed = 0 AND p.tracked = 1 AND (?1 IS NULL OR COALESCE(v.changed_at, v.last_seen) > ?1)
       ORDER BY p.version, v.playlist_id, v.position`,
    )
    .bind(since)
    .all<MatchVideoRow>();
  return {
    generated_at: now,
    since,
    videos: rows.results.map(({ chapters_json, ...v }) => ({ ...v, chapters: parseChapters(chapters_json) })),
  };
}
