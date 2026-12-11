import type {
  GuideChapter,
  GuideMatch,
  GuideMatchKind,
  GuidesMatchSnapshot,
  GuidePlaylist,
  GuideProgress,
  GuidesStateResponse,
  GuideStatus,
  GuideVideo,
  GuideWatch,
} from "../types/snapshot.ts";

/**
 * What kind of guide a video is. The n8n matching step decides this; without its
 * guides.json the title alone gives a display hint. Nothing here decides what's done.
 */
export type GuideKind = GuideMatchKind;

export const KIND_LABELS: Record<GuideKind, string> = {
  oculus_route: "Oculi",
  chest_route: "Chests",
  achievement: "Achievement",
  local_legend: "Local legends",
  collectible: "Collectibles",
  shrine: "Shrines",
  puzzle: "Puzzles",
  unlock: "Unlock",
  world_quest: "Quest",
  other: "Guide",
};

export function videoKind(title: string): GuideKind {
  if (/\bAll \d+ \w*culus Locations\b/i.test(title)) return "oculus_route";
  if (/^ALL Chest Locations\b/i.test(title)) return "chest_route";
  if (/\bLocal Legends?\b/i.test(title)) return "local_legend";
  if (/\bAchievement\b/.test(title)) return "achievement";
  if (/Shrine Of Depths/i.test(title)) return "shrine";
  if (/Shadow Wingdrop|Firearms|Treasure Vaults?|Hidden Trove|Secret Notes/i.test(title)) {
    return "collectible";
  }
  if (/Statue of (the )?Seven|\bHow to unlock\b/i.test(title)) return "unlock";
  if (/World Quests?|Meeting Point|Quests & Puzzles/i.test(title)) return "world_quest";
  return "other";
}

/** The title without the channel's suffixes ("| World Quests & Puzzles【Genshin Impact】"). */
export function cleanTitle(title: string): string {
  return title
    .replace(/【Genshin Impact】|\?Genshin Impact\?/g, "")
    .replace(/\s*\|\s*(World Quests?( & Puzzles)?|Quests & Puzzles)\s*$/i, "")
    .replace(/\s*\|\s*$/, "")
    .trim();
}

/**
 * The title as the guide list shows it, under its playlist and kind headings: without
 * the "In Depth Follow Along" tail, without the region and version the playlist heading
 * already gives ("in Snezhnaya 7.2", "- Snezhnaya 7.0", a leading "7.2"), without the
 * series name its series heading gives (keeping "Act 1"), and with "ALL" in normal case.
 * Leave the playlist out to keep the region (Today's line).
 */
export function shortTitle(
  title: string,
  playlist: Pick<GuidePlaylist, "region" | "version"> | null = null,
  series: string | null = null,
): string {
  let t = cleanTitle(title).replace(/\s*\|\s*In Depth Follow Along(\s+(Guide|Routes?))?\s*$/i, "");
  if (series) {
    const name = escapeRegExp(series);
    t = t.replace(new RegExp(`\\s+[-–]\\s+(?:(Act\\s+\\w+)\\s*:\\s*)?${name}\\s*$`, "i"), (_m, act?: string) =>
      act ? ` · ${act}` : "",
    );
  }
  if (playlist?.region && playlist.version) {
    const region = escapeRegExp(playlist.region);
    const version = escapeRegExp(playlist.version);
    t = t
      .replace(new RegExp(`\\s+(in|-)\\s+${region}\\s+${version}\\s*$`, "i"), "")
      .replace(new RegExp(`^${version}\\s+`), "");
  }
  return t.replace(/^ALL\b/, "All").trim();
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Chapters that are oculus ranges ("1 to 35", "21 tp 42"), not the preview or prerequisites. */
export function rangeChapters(chapters: readonly GuideChapter[]): { chapter: GuideChapter; index: number; end_s: number | null }[] {
  const out: { chapter: GuideChapter; index: number; end_s: number | null }[] = [];
  chapters.forEach((chapter, i) => {
    if (/^\s*\d+\s*(to|tp|-|–)\s*\d+\s*$/i.test(chapter.title)) {
      out.push({ chapter, index: i + 1, end_s: chapters[i + 1]?.start_s ?? null });
    }
  });
  return out;
}

export function youtubeLink(videoId: string, playlistId: string, startS: number | null = null): string {
  const url = new URL("https://www.youtube.com/watch");
  url.searchParams.set("v", videoId);
  url.searchParams.set("list", playlistId);
  if (startS !== null && startS > 0) url.searchParams.set("t", `${Math.floor(startS)}s`);
  return url.toString();
}

/** Where to pick a half-watched video back up, or null to start (or let YouTube resume). */
export function resumeAt(video: GuideVideo, watch: GuideWatch | undefined): number | null {
  const duration = video.duration_s;
  if (!watch || !duration) return null;
  if (watch.furthest_s !== null && watch.furthest_s > 30 && watch.furthest_s < duration - 30) {
    return watch.furthest_s;
  }
  if (watch.watched_pct !== null && watch.watched_pct >= 5 && watch.watched_pct < 90) {
    return Math.floor((duration * watch.watched_pct) / 100);
  }
  return null;
}

export function isWatched(video: GuideVideo, watch: GuideWatch | undefined): boolean {
  if (!watch) return false;
  if (watch.watched_pct !== null && watch.watched_pct >= 90) return true;
  return Boolean(video.duration_s && watch.furthest_s !== null && watch.furthest_s >= video.duration_s * 0.9);
}

/**
 * Your setting wins. Then what the account's numbers prove (`auto_done`, worked out by
 * gplanner). A watched video is only a hint; everything else is still to do.
 */
export type VideoState = "done" | "auto_done" | "skipped" | "watched" | "todo";

export function videoState(
  video: GuideVideo,
  own: GuideStatus | undefined,
  watch: GuideWatch | undefined,
  autoDone: string | null = null,
): VideoState {
  if (own === "done") return "done";
  if (own === "skipped") return "skipped";
  if (own === "not_done") return "todo";
  if (autoDone) return "auto_done";
  return isWatched(video, watch) ? "watched" : "todo";
}

export function isDone(state: VideoState): boolean {
  return state === "done" || state === "auto_done";
}

export function chapterReached(end_s: number | null, start_s: number, watch: GuideWatch | undefined): boolean {
  if (!watch || watch.furthest_s === null) return false;
  return watch.furthest_s >= (end_s ?? start_s + 60);
}

export interface VideoView {
  video: GuideVideo;
  state: VideoState;
  watch: GuideWatch | undefined;
  kind: GuideKind;
  /** What n8n matched it to, when guides.json has it and it isn't "none". */
  match: GuideMatch | null;
}

/** A quest series in playlist order, or a single video outside any series (series null). */
export interface VideoGroup {
  series: string | null;
  items: VideoView[];
}

export interface PlaylistView {
  playlist: GuidePlaylist;
  /** Every listed video in playlist order: Archon quests left out, unsorted ones kept. */
  videos: VideoView[];
  groups: VideoGroup[];
  /** Videos n8n couldn't place. Empty until guides.json exists. */
  unsorted: VideoView[];
  /** Archon quests left off the list; the game tracks those. */
  dropped: number;
  done: number;
  /** Skipped videos don't count toward the total. */
  total: number;
}

/**
 * Gathers a series' videos at the place of its first one, so "In the Dwelling of
 * Life" reads as one block even if the playlist puts something between its acts.
 */
export function groupBySeries(items: readonly VideoView[]): VideoGroup[] {
  const groups: VideoGroup[] = [];
  const bySeries = new Map<string, VideoGroup>();
  for (const item of items) {
    const series = item.match?.series ?? null;
    if (series === null) {
      groups.push({ series: null, items: [item] });
      continue;
    }
    const existing = bySeries.get(series);
    if (existing) {
      existing.items.push(item);
    } else {
      const group = { series, items: [item] };
      bySeries.set(series, group);
      groups.push(group);
    }
  }
  return groups;
}

/** How the guide list orders its kind groups, and what it calls them. */
export const KIND_ORDER: readonly GuideKind[] = [
  "world_quest",
  "unlock",
  "local_legend",
  "achievement",
  "puzzle",
  "oculus_route",
  "chest_route",
  "shrine",
  "collectible",
  "other",
];

export const KIND_HEADINGS: Record<GuideKind, string> = {
  world_quest: "Quests",
  unlock: "Unlocks",
  local_legend: "Local legends",
  achievement: "Achievements",
  puzzle: "Puzzles",
  oculus_route: "Oculus routes",
  chest_route: "Chest routes",
  shrine: "Shrines",
  collectible: "Collectibles",
  other: "Other guides",
};

export interface KindGroup {
  kind: GuideKind;
  /** The kind's videos in playlist order, with quest series gathered as before. */
  groups: VideoGroup[];
  done: number;
  /** Skipped videos don't count toward the total. */
  total: number;
}

/**
 * A playlist's placed videos (not the unsorted ones) under one heading per kind,
 * so the list needs no kind badge on every row. Empty kinds are left out.
 */
export function groupByKind(view: PlaylistView): KindGroup[] {
  const placed = view.videos.filter((v) => !view.unsorted.includes(v));
  return KIND_ORDER.flatMap((kind) => {
    const items = placed.filter((v) => v.kind === kind);
    if (items.length === 0) return [];
    const counted = items.filter((v) => v.state !== "skipped");
    return [
      {
        kind,
        groups: groupBySeries(items),
        done: counted.filter((v) => isDone(v.state)).length,
        total: counted.length,
      },
    ];
  });
}

export function progressKey(videoId: string, chapter: number): string {
  return `${videoId}#${chapter}`;
}

export function ownStatuses(progress: readonly GuideProgress[]): Map<string, GuideStatus> {
  return new Map(progress.map((p) => [progressKey(p.video_id, p.chapter), p.status]));
}

/**
 * Tracked playlists, newest version first, each with its videos in playlist order.
 * With matches from guides.json, kinds come from the match, videos group by quest
 * series, Archon quests drop out, and anything n8n couldn't place is "unsorted".
 */
export function playlistViews(
  state: GuidesStateResponse,
  own: Map<string, GuideStatus>,
  matches: GuidesMatchSnapshot | null = null,
): PlaylistView[] {
  const watch = new Map(state.watch.map((w) => [w.video_id, w]));
  const matchById = new Map((matches?.videos ?? []).map((m) => [m.video_id, m]));
  return state.playlists
    .filter((p) => p.tracked)
    .map((playlist) => {
      let dropped = 0;
      const videos: VideoView[] = [];
      const unsorted: VideoView[] = [];
      const inOrder = state.videos
        .filter((v) => v.playlist_id === playlist.playlist_id)
        .sort((a, b) => a.position - b.position);
      for (const video of inOrder) {
        const found = matchById.get(video.video_id);
        if (found?.dropped_reason) {
          dropped += 1;
          continue;
        }
        const match = found && found.matched_by !== "none" ? found : null;
        const w = watch.get(video.video_id);
        const view: VideoView = {
          video,
          watch: w,
          match,
          kind: match ? match.kind : videoKind(video.title),
          state: videoState(video, own.get(progressKey(video.video_id, 0)), w, found?.auto_done ?? null),
        };
        videos.push(view);
        if (matches && !match) unsorted.push(view);
      }
      const sorted = videos.filter((v) => !unsorted.includes(v));
      const counted = videos.filter((v) => v.state !== "skipped");
      return {
        playlist,
        videos,
        groups: groupBySeries(sorted),
        unsorted,
        dropped,
        done: counted.filter((v) => isDone(v.state)).length,
        total: counted.length,
      };
    });
}

/** True when the extension hasn't seen the whole playlist yet. */
export function missingVideos(view: PlaylistView): boolean {
  const count = view.playlist.video_count;
  return !view.playlist.complete || (count !== null && count > view.videos.length + view.dropped);
}

export interface NextUpItem {
  item: VideoView;
  playlist: GuidePlaylist;
  /** Why it's here, when there's more to say than its place in the playlist. */
  reason: string | null;
}

/**
 * Up to `limit` videos to do next: still to do or only watched, with every
 * prerequisite done. They all come from one playlist, the oldest version with
 * something ready, so an older version is finished before a newer one starts.
 * Within it: quests and puzzles in playlist order, then chest routes, which
 * sweep up after them.
 */
export function nextUp(views: readonly PlaylistView[], limit = 5): NextUpItem[] {
  const stateById = new Map<string, VideoState>();
  const titleById = new Map<string, string>();
  for (const view of views) {
    for (const v of view.videos) {
      stateById.set(v.video.video_id, v.state);
      titleById.set(v.video.video_id, cleanTitle(v.video.title));
    }
  }
  const open = (s: VideoState | undefined) => s === "todo" || s === "watched";
  // Who's waiting on whom, among videos still open.
  const neededFor = new Map<string, string>();
  for (const view of views) {
    for (const v of view.videos) {
      if (!open(v.state)) continue;
      for (const pre of v.match?.prereq_video_ids ?? []) {
        if (!neededFor.has(pre)) neededFor.set(pre, cleanTitle(v.video.title));
      }
    }
  }
  const ready = (v: VideoView) =>
    (v.match?.prereq_video_ids ?? []).every((id) => {
      const s = stateById.get(id);
      // A prerequisite outside the tracked playlists can't be checked, so it doesn't block.
      return s === undefined || isDone(s) || s === "skipped";
    });

  const ordered = [...views].sort((a, b) => versionKey(a.playlist.version) - versionKey(b.playlist.version));
  for (const view of ordered) {
    const candidates = view.videos.filter((v) => open(v.state) && ready(v));
    if (candidates.length === 0) continue;
    const chests = candidates.filter((v) => v.kind === "chest_route");
    return [...candidates.filter((c) => c.kind !== "chest_route"), ...chests].slice(0, limit).map((v) => {
      const waiting = neededFor.get(v.video.video_id);
      return {
        item: v,
        playlist: view.playlist,
        reason: waiting ? `Needed for ${waiting}` : v.kind === "chest_route" ? "Sweeps up after the quests" : null,
      };
    });
  }
  return [];
}

function versionKey(version: string | null): number {
  if (!version) return 0;
  const [major, minor] = version.split(".").map((n) => Number.parseInt(n, 10) || 0);
  return major * 1000 + (minor ?? 0);
}

/** Minutes left to watch, for "4 min" on the Today line. */
export function minutesLeft(item: VideoView): number | null {
  const duration = item.video.duration_s;
  if (!duration) return null;
  const from = resumeAt(item.video, item.watch) ?? 0;
  return Math.max(1, Math.round((duration - from) / 60));
}
