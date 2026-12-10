import { describe, expect, it } from "vitest";
import {
  chapterReached,
  cleanTitle,
  missingVideos,
  ownStatuses,
  playlistViews,
  rangeChapters,
  resumeAt,
  videoKind,
  videoState,
  youtubeLink,
} from "../src/lib/guides.ts";
import type { GuideVideo, GuidesStateResponse, GuideWatch } from "../src/types/snapshot.ts";

function video(overrides: Partial<GuideVideo> = {}): GuideVideo {
  return {
    video_id: "aaaaaaaaaa1",
    playlist_id: "PLfixture001",
    position: 0,
    title: "Fixture Quest | World Quests & Puzzles【Genshin Impact】",
    duration_s: 600,
    description: null,
    chapters: [],
    last_seen: "2026-12-09T00:00:00Z",
    ...overrides,
  };
}

function watch(overrides: Partial<GuideWatch> = {}): GuideWatch {
  return { video_id: "aaaaaaaaaa1", watched_pct: null, furthest_s: null, updated_at: "2026-12-09T00:00:00Z", ...overrides };
}

describe("guide titles", () => {
  it("sorts the channel's title patterns into kinds", () => {
    expect(videoKind("All 140 Cryoculus Locations in Snezhnaya 7.0 | In Depth Follow Along Routes")).toBe("oculus_route");
    expect(videoKind("ALL Chest Locations in Snezhnaya 7.2 | Novokitezhgrad + Wingspan Peak")).toBe("chest_route");
    expect(videoKind("3 New Local Legends | Elder Blighttree + Rowdy Beast Host")).toBe("local_legend");
    expect(videoKind("The Pied Piper Achievement | World Quests & Puzzles")).toBe("achievement");
    expect(videoKind("All 15 Shadow Wingdrop Locations in Snezhnaya 7.2 | Shadow Realm Analyzer")).toBe("collectible");
    expect(videoKind("7.2 New Statue of Seven at Novokitezhgrad & Wingspan Peak | World Quests & Puzzles")).toBe("unlock");
    expect(videoKind("Curious Lights | World Quests & Puzzles")).toBe("world_quest");
    expect(videoKind("Something else entirely")).toBe("other");
  });

  it("drops the channel suffixes", () => {
    expect(cleanTitle("Curious Lights | World Quests & Puzzles【Genshin Impact】")).toBe("Curious Lights");
    expect(cleanTitle("Curious Lights | World Quests & Puzzles?Genshin Impact?")).toBe("Curious Lights");
    expect(cleanTitle("All 90 Cryoculus Locations | In Depth Follow Along Guide")).toBe(
      "All 90 Cryoculus Locations | In Depth Follow Along Guide",
    );
  });
});

describe("links and positions", () => {
  it("builds a playlist link with an optional start time", () => {
    expect(youtubeLink("aaaaaaaaaa1", "PLfixture001")).toBe("https://www.youtube.com/watch?v=aaaaaaaaaa1&list=PLfixture001");
    expect(youtubeLink("aaaaaaaaaa1", "PLfixture001", 1407.6)).toBe(
      "https://www.youtube.com/watch?v=aaaaaaaaaa1&list=PLfixture001&t=1407s",
    );
  });

  it("resumes from the furthest point, else the watched bar, else not at all", () => {
    expect(resumeAt(video(), watch({ furthest_s: 300 }))).toBe(300);
    expect(resumeAt(video(), watch({ watched_pct: 50 }))).toBe(300);
    expect(resumeAt(video(), watch({ watched_pct: 95 }))).toBeNull(); // finished
    expect(resumeAt(video(), watch({ furthest_s: 10 }))).toBeNull(); // barely started
    expect(resumeAt(video({ duration_s: null }), watch({ watched_pct: 50 }))).toBeNull();
    expect(resumeAt(video(), undefined)).toBeNull();
  });

  it("finds the oculus ranges among the chapters", () => {
    const ranges = rangeChapters([
      { title: "Maps Preview", start_s: 0 },
      { title: "Pre-Requirements", start_s: 21 },
      { title: "1 to 20", start_s: 89 },
      { title: "21 tp 42", start_s: 911 },
    ]);
    expect(ranges.map((r) => [r.index, r.chapter.title, r.end_s])).toEqual([
      [3, "1 to 20", 911],
      [4, "21 tp 42", null],
    ]);
    expect(chapterReached(911, 89, watch({ furthest_s: 950 }))).toBe(true);
    expect(chapterReached(911, 89, watch({ furthest_s: 500 }))).toBe(false);
  });
});

describe("state", () => {
  it("lets your own setting win, and treats watched as a hint", () => {
    expect(videoState(video(), "done", undefined)).toBe("done");
    expect(videoState(video(), "not_done", watch({ watched_pct: 100 }))).toBe("todo");
    expect(videoState(video(), undefined, watch({ watched_pct: 100 }))).toBe("watched");
    expect(videoState(video(), undefined, watch({ furthest_s: 590 }))).toBe("watched");
    expect(videoState(video(), "skipped", undefined)).toBe("skipped");
  });

  it("counts done out of the videos that aren't skipped, per tracked playlist", () => {
    const state: GuidesStateResponse = {
      playlists: [
        {
          playlist_id: "PLfixture001",
          title: "Genshin Impact - Fixture Land 7.2",
          region: "Fixture Land",
          version: "7.2",
          tracked: true,
          complete: true,
          video_count: 3,
          first_seen: "2026-12-01T00:00:00Z",
          last_scanned: "2026-12-09T00:00:00Z",
        },
        {
          playlist_id: "PLfixture002",
          title: "Something untracked",
          region: null,
          version: null,
          tracked: false,
          complete: true,
          video_count: 0,
          first_seen: "2026-12-01T00:00:00Z",
          last_scanned: "2026-12-09T00:00:00Z",
        },
      ],
      videos: [
        video({ video_id: "aaaaaaaaaa3", position: 2 }),
        video({ video_id: "aaaaaaaaaa1", position: 0 }),
        video({ video_id: "aaaaaaaaaa2", position: 1 }),
      ],
      watch: [],
      progress: [
        { video_id: "aaaaaaaaaa1", chapter: 0, status: "done", set_at: "2026-12-09T00:00:00Z" },
        { video_id: "aaaaaaaaaa2", chapter: 0, status: "skipped", set_at: "2026-12-09T00:00:00Z" },
      ],
      read_only: false,
    };
    const [view, ...rest] = playlistViews(state, ownStatuses(state.progress));
    expect(rest).toEqual([]);
    expect(view.videos.map((v) => v.video.video_id)).toEqual(["aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"]);
    expect([view.done, view.total]).toEqual([1, 2]);
    expect(missingVideos(view)).toBe(false);
    expect(missingVideos({ ...view, playlist: { ...view.playlist, video_count: 29 } })).toBe(true);
  });
});
