/**
 * Pure readers for the data YouTube embeds in its pages (`ytInitialData` on a
 * playlist page, the player response on a watch page). No DOM, no network, no
 * chrome APIs, so every rule here is tested against saved page data.
 *
 * YouTube changes this data without notice. Every reader returns null or an
 * empty list instead of throwing, so a change shows up as "couldn't read this
 * page", never as wrong data.
 */

export interface PlaylistVideo {
  video_id: string;
  position: number;
  title: string;
  duration_s: number | null;
  /** YouTube's own watched bar, 0-100, when it shows one (signed in, history on). */
  watched_pct: number | null;
}

export interface PlaylistPage {
  playlist_id: string;
  title: string;
  video_count: number | null;
  /** Ids of channels named in the page header, to check who owns the playlist. */
  header_channel_ids: string[];
  /** False when more videos load on scroll. */
  complete: boolean;
  videos: PlaylistVideo[];
}

export interface Chapter {
  title: string;
  start_s: number;
}

export interface WatchPage {
  video_id: string;
  duration_s: number | null;
  description: string | null;
  chapters: Chapter[];
}

type Json = unknown;

function isRecord(value: Json): value is Record<string, Json> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function at(value: Json, ...path: (string | number)[]): Json {
  let cur = value;
  for (const key of path) {
    if (typeof key === "number") {
      if (!Array.isArray(cur)) return undefined;
      cur = cur[key];
    } else {
      if (!isRecord(cur)) return undefined;
      cur = cur[key];
    }
  }
  return cur;
}

/** Every value stored under `key`, anywhere inside `value`. */
function findAll(value: Json, key: string, out: Json[] = []): Json[] {
  if (Array.isArray(value)) {
    for (const item of value) findAll(item, key, out);
  } else if (isRecord(value)) {
    for (const [k, v] of Object.entries(value)) {
      if (k === key) out.push(v);
      findAll(v, key, out);
    }
  }
  return out;
}

const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const CHANNEL_ID_RE = /^UC[A-Za-z0-9_-]{22}$/;

/** "1:34" or "1:02:03" in seconds; null for anything else. */
export function parseClock(text: string): number | null {
  const match = /^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s*$/.exec(text);
  if (!match) return null;
  const [, h, m, s] = match;
  return Number(h ?? 0) * 3600 + Number(m) * 60 + Number(s);
}

function textOf(value: Json): string | null {
  if (typeof value === "string") return value;
  const simple = at(value, "simpleText");
  if (typeof simple === "string") return simple;
  const runs = at(value, "runs");
  if (Array.isArray(runs)) return runs.map((r) => (typeof at(r, "text") === "string" ? at(r, "text") : "")).join("");
  const content = at(value, "content");
  return typeof content === "string" ? content : null;
}

function percentIn(value: Json): number | null {
  for (const key of ["percentDurationWatched", "startPercent"]) {
    for (const found of findAll(value, key)) {
      if (typeof found === "number" && found >= 0 && found <= 100) return Math.round(found);
    }
  }
  return null;
}

/** The newer lockup layout YouTube uses for public playlists. */
function fromLockup(lockup: Json): Omit<PlaylistVideo, "position"> | null {
  const id = at(lockup, "contentId");
  const title = textOf(at(lockup, "metadata", "lockupMetadataViewModel", "title"));
  if (typeof id !== "string" || !VIDEO_ID_RE.test(id) || !title) return null;
  let duration: number | null = null;
  for (const badge of findAll(at(lockup, "contentImage"), "thumbnailBadgeViewModel")) {
    const text = at(badge, "text");
    if (typeof text === "string") duration = parseClock(text) ?? duration;
  }
  return { video_id: id, title, duration_s: duration, watched_pct: percentIn(at(lockup, "contentImage")) };
}

/** The older renderer layout, still used for your own playlists. */
function fromRenderer(item: Json): Omit<PlaylistVideo, "position"> | null {
  const id = at(item, "videoId");
  const title = textOf(at(item, "title"));
  if (typeof id !== "string" || !VIDEO_ID_RE.test(id) || !title) return null;
  const seconds = Number(at(item, "lengthSeconds"));
  return {
    video_id: id,
    title,
    duration_s: Number.isFinite(seconds) && seconds > 0 ? seconds : null,
    watched_pct: percentIn(at(item, "thumbnailOverlays")),
  };
}

/** The playlist page's videos, title, count and owner. Null if the page isn't one. */
export function readPlaylistPage(data: Json, playlistId: string): PlaylistPage | null {
  const title = textOf(at(data, "metadata", "playlistMetadataRenderer", "title"));
  if (!title) return null;

  const lists = [...findAll(data, "itemSectionRenderer"), ...findAll(data, "playlistVideoListRenderer")];
  const videos: PlaylistVideo[] = [];
  const seen = new Set<string>();
  let complete = true;
  for (const list of lists) {
    const contents = at(list, "contents");
    if (!Array.isArray(contents)) continue;
    for (const item of contents) {
      if (isRecord(item) && "continuationItemRenderer" in item) {
        complete = false;
        continue;
      }
      const video = isRecord(item)
        ? "lockupViewModel" in item
          ? fromLockup(item.lockupViewModel)
          : "playlistVideoRenderer" in item
            ? fromRenderer(item.playlistVideoRenderer)
            : null
        : null;
      if (video && !seen.has(video.video_id)) {
        seen.add(video.video_id);
        videos.push({ ...video, position: videos.length });
      }
    }
  }
  if (videos.length === 0) return null;

  const header = at(data, "header");
  const headerText = JSON.stringify(header ?? {});
  const count = /"(\d[\d,]*) videos?"/.exec(headerText);
  const channels = new Set<string>();
  for (const id of findAll(header, "browseId")) {
    if (typeof id === "string" && CHANNEL_ID_RE.test(id)) channels.add(id);
  }
  return {
    playlist_id: playlistId,
    title: title.trim(),
    video_count: count ? Number(count[1].replace(/,/g, "")) : null,
    header_channel_ids: [...channels],
    complete,
    videos,
  };
}

/** Chapters from a description's timestamp lines ("0:00 Maps Preview", "1:05:04 106 to 126"). */
export function parseChapters(description: string): Chapter[] {
  const chapters: Chapter[] = [];
  for (const line of description.split(/\r?\n/)) {
    const match = /^\s*\(?((?:\d{1,2}:)?\d{1,2}:\d{2})\)?\s*[-–:]?\s+(.+?)\s*$/.exec(line);
    if (!match) continue;
    const start = parseClock(match[1]);
    if (start === null) continue;
    // YouTube only makes chapters from timestamps in order, starting at 0:00.
    if (chapters.length === 0 ? start !== 0 : start <= chapters[chapters.length - 1].start_s) continue;
    chapters.push({ title: match[2].slice(0, 300), start_s: start });
  }
  return chapters.length >= 2 ? chapters : [];
}

/** A watch page's length, description and chapters, if the player response is for `videoId`. */
export function readWatchPage(playerResponse: Json, videoId: string): WatchPage | null {
  const details = at(playerResponse, "videoDetails");
  if (at(details, "videoId") !== videoId) return null;
  const seconds = Number(at(details, "lengthSeconds"));
  const description = at(details, "shortDescription");
  const text = typeof description === "string" ? description : null;
  return {
    video_id: videoId,
    duration_s: Number.isFinite(seconds) && seconds > 0 ? seconds : null,
    description: text,
    chapters: text ? parseChapters(text) : [],
  };
}

// "Genshin Impact - Snezhnaya 7.2": a region playlist, with the version its map area came in.
const REGION_PLAYLIST_RE = /^Genshin Impact\s*-\s*(.+?)\s+(\d+)\.(\d+)\s*$/;

/** True for a region playlist from `minVersion` on ("7.0" by default). */
export function isRegionPlaylist(title: string, minVersion = "7.0"): boolean {
  const match = REGION_PLAYLIST_RE.exec(title.trim());
  if (!match) return false;
  const [minMajor, minMinor] = minVersion.split(".").map(Number);
  const major = Number(match[2]);
  const minor = Number(match[3]);
  return major > minMajor || (major === minMajor && minor >= minMinor);
}

/** The `v` and `list` parameters of a YouTube URL. */
export function idsFromUrl(href: string): { videoId: string | null; playlistId: string | null } {
  try {
    const url = new URL(href);
    const v = url.searchParams.get("v");
    const list = url.searchParams.get("list");
    return {
      videoId: v && VIDEO_ID_RE.test(v) ? v : null,
      playlistId: list && /^[A-Za-z0-9_-]{10,64}$/.test(list) ? list : null,
    };
  } catch {
    return { videoId: null, playlistId: null };
  }
}
