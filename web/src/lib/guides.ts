import type {
  GuideChapter,
  GuidePlaylist,
  GuideProgress,
  GuidesStateResponse,
  GuideStatus,
  GuideVideo,
  GuideWatch,
} from "../types/snapshot.ts";

/**
 * What kind of guide a video is, from its title alone. A display hint until the n8n
 * matching step names quests properly; nothing here decides what's done.
 */
export type GuideKind =
  | "oculus_route"
  | "chest_route"
  | "achievement"
  | "local_legend"
  | "collectible"
  | "unlock"
  | "world_quest"
  | "other";

export const KIND_LABELS: Record<GuideKind, string> = {
  oculus_route: "Oculi",
  chest_route: "Chests",
  achievement: "Achievement",
  local_legend: "Local legends",
  collectible: "Collectibles",
  unlock: "Unlock",
  world_quest: "Quest",
  other: "Guide",
};

export function videoKind(title: string): GuideKind {
  if (/\bAll \d+ \w*culus Locations\b/i.test(title)) return "oculus_route";
  if (/^ALL Chest Locations\b/i.test(title)) return "chest_route";
  if (/\bLocal Legends?\b/i.test(title)) return "local_legend";
  if (/\bAchievement\b/.test(title)) return "achievement";
  if (/Shadow Wingdrop|Firearms|Treasure Vaults?|Hidden Trove|Shrine Of Depths|Secret Notes/i.test(title)) {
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

/** Your setting wins; a watched video is only a hint; everything else is still to do. */
export type VideoState = "done" | "skipped" | "watched" | "todo";

export function videoState(video: GuideVideo, own: GuideStatus | undefined, watch: GuideWatch | undefined): VideoState {
  if (own === "done") return "done";
  if (own === "skipped") return "skipped";
  if (own === "not_done") return "todo";
  return isWatched(video, watch) ? "watched" : "todo";
}

export function chapterReached(end_s: number | null, start_s: number, watch: GuideWatch | undefined): boolean {
  if (!watch || watch.furthest_s === null) return false;
  return watch.furthest_s >= (end_s ?? start_s + 60);
}

export interface PlaylistView {
  playlist: GuidePlaylist;
  videos: { video: GuideVideo; state: VideoState; watch: GuideWatch | undefined; kind: GuideKind }[];
  done: number;
  /** Skipped videos don't count toward the total. */
  total: number;
}

export function progressKey(videoId: string, chapter: number): string {
  return `${videoId}#${chapter}`;
}

export function ownStatuses(progress: readonly GuideProgress[]): Map<string, GuideStatus> {
  return new Map(progress.map((p) => [progressKey(p.video_id, p.chapter), p.status]));
}

/** Tracked playlists, newest version first, each with its videos in playlist order. */
export function playlistViews(state: GuidesStateResponse, own: Map<string, GuideStatus>): PlaylistView[] {
  const watch = new Map(state.watch.map((w) => [w.video_id, w]));
  return state.playlists
    .filter((p) => p.tracked)
    .map((playlist) => {
      const videos = state.videos
        .filter((v) => v.playlist_id === playlist.playlist_id)
        .sort((a, b) => a.position - b.position)
        .map((video) => {
          const w = watch.get(video.video_id);
          return {
            video,
            watch: w,
            kind: videoKind(video.title),
            state: videoState(video, own.get(progressKey(video.video_id, 0)), w),
          };
        });
      const counted = videos.filter((v) => v.state !== "skipped");
      return {
        playlist,
        videos,
        done: counted.filter((v) => v.state === "done").length,
        total: counted.length,
      };
    });
}

/** True when the extension hasn't seen the whole playlist yet. */
export function missingVideos(view: PlaylistView): boolean {
  const count = view.playlist.video_count;
  return !view.playlist.complete || (count !== null && count > view.videos.length);
}
