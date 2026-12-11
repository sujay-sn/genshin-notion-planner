import { describe, expect, it } from "vitest";
import {
  chapterReached,
  cleanTitle,
  groupByKind,
  shortTitle,
  groupBySeries,
  minutesLeft,
  missingVideos,
  nextUp,
  ownStatuses,
  playlistViews,
  rangeChapters,
  resumeAt,
  videoKind,
  videoState,
  youtubeLink,
} from "../src/lib/guides.ts";
import type { GuideMatch, GuideVideo, GuidesMatchSnapshot, GuidesStateResponse, GuideWatch } from "../src/types/snapshot.ts";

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
    expect(videoKind("All Snezhnaya Cryo Shrine Of Depths Locations - Part 2")).toBe("shrine");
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

describe("short titles", () => {
  const playlist = { region: "Snezhnaya", version: "7.2" };
  it("drops what the playlist heading already says", () => {
    expect(shortTitle("All 90 Cryoculus Locations in Snezhnaya 7.2 | In Depth Follow Along Guide", playlist)).toBe(
      "All 90 Cryoculus Locations",
    );
    expect(shortTitle("All 3 Shadow Realm Treasure Vaults - Snezhnaya 7.2", playlist)).toBe(
      "All 3 Shadow Realm Treasure Vaults",
    );
    expect(shortTitle("7.2 New Statue of Seven at Novokitezhgrad & Wingspan Peak | World Quests & Puzzles", playlist)).toBe(
      "New Statue of Seven at Novokitezhgrad & Wingspan Peak",
    );
    expect(shortTitle("ALL Chest Locations in Snezhnaya 7.2 Part 1 | Volkodlak Tundra", playlist)).toBe(
      "All Chest Locations in Snezhnaya 7.2 Part 1 | Volkodlak Tundra",
    );
  });

  it("drops the series name its heading gives, keeping the act", () => {
    expect(shortTitle("Down in the Dumps - In the Dwelling of Life", null, "In the Dwelling of Life")).toBe(
      "Down in the Dumps",
    );
    expect(
      shortTitle(
        "To the Kristall City - Act 1: The Crystal City in the Gorge's Depths",
        null,
        "The Crystal City in the Gorge's Depths",
      ),
    ).toBe("To the Kristall City · Act 1");
  });

  it("keeps the region without a playlist, and another version's region", () => {
    expect(shortTitle("All 140 Cryoculus Locations in Snezhnaya 7.0 | In Depth Follow Along Routes")).toBe(
      "All 140 Cryoculus Locations in Snezhnaya 7.0",
    );
    expect(shortTitle("All 140 Cryoculus Locations in Snezhnaya 7.0 | In Depth Follow Along Routes", playlist)).toBe(
      "All 140 Cryoculus Locations in Snezhnaya 7.0",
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

describe("matches from guides.json", () => {
  function match(video_id: string, overrides: Partial<GuideMatch> = {}): GuideMatch {
    return {
      video_id,
      kind: "world_quest",
      series: null,
      quests: [{ chapter_id: 77000, story_id: null }],
      achievement_ids: [],
      sub_areas: [],
      oculus: null,
      prereq_video_ids: [],
      dropped_reason: null,
      matched_by: "plain",
      ...overrides,
    };
  }

  const state: GuidesStateResponse = {
    playlists: [
      {
        playlist_id: "PLfixture001",
        title: "Genshin Impact - Fixture Land 7.2",
        region: "Fixture Land",
        version: "7.2",
        tracked: true,
        complete: true,
        video_count: 6,
        first_seen: "2026-12-01T00:00:00Z",
        last_scanned: "2026-12-09T00:00:00Z",
      },
    ],
    videos: [
      video({ video_id: "aaaaaaaaaa1", position: 0, title: "Act One - Fixture Saga" }),
      video({ video_id: "aaaaaaaaaa2", position: 1, title: "A Lone Quest" }),
      video({ video_id: "aaaaaaaaaa3", position: 2, title: "Act Two - Fixture Saga" }),
      video({ video_id: "aaaaaaaaaa4", position: 3, title: "Edge of Fixtures" }),
      video({ video_id: "aaaaaaaaaa5", position: 4, title: "An Archon Fixture" }),
      video({ video_id: "aaaaaaaaaa6", position: 5, title: "Not in guides.json yet" }),
    ],
    watch: [],
    progress: [{ video_id: "aaaaaaaaaa4", chapter: 0, status: "done", set_at: "2026-12-09T00:00:00Z" }],
    read_only: false,
  };
  const matches: GuidesMatchSnapshot = {
    generated_at: "2026-12-10T05:17:00Z",
    amber_version: "0123456789ab",
    videos: [
      match("aaaaaaaaaa1", { series: "Fixture Saga" }),
      match("aaaaaaaaaa2", { kind: "puzzle", quests: [] }),
      match("aaaaaaaaaa3", { series: "Fixture Saga" }),
      match("aaaaaaaaaa4", { kind: "other", quests: [], matched_by: "none" }),
      match("aaaaaaaaaa5", { dropped_reason: "archon" }),
    ],
  };

  it("groups a series together, sets aside what n8n couldn't place and drops Archon quests", () => {
    const [view] = playlistViews(state, ownStatuses(state.progress), matches);
    expect(view.groups.map((g) => [g.series, g.items.map((i) => i.video.video_id)])).toEqual([
      ["Fixture Saga", ["aaaaaaaaaa1", "aaaaaaaaaa3"]],
      [null, ["aaaaaaaaaa2"]],
    ]);
    expect(view.unsorted.map((i) => i.video.video_id)).toEqual(["aaaaaaaaaa4", "aaaaaaaaaa6"]);
    expect(view.dropped).toBe(1);
    expect(view.videos.find((v) => v.video.video_id === "aaaaaaaaaa2")?.kind).toBe("puzzle");
    // Unsorted videos still count, and can still be ticked done.
    expect([view.done, view.total]).toEqual([1, 5]);
    // The Archon quest was seen, so the list isn't short.
    expect(missingVideos(view)).toBe(false);
  });

  it("puts the placed videos under one group per kind, quests first, keeping series", () => {
    const [view] = playlistViews(state, ownStatuses(state.progress), matches);
    expect(
      groupByKind(view).map((k) => [k.kind, k.groups.map((g) => g.series ?? g.items[0].video.video_id), k.done, k.total]),
    ).toEqual([
      ["world_quest", ["Fixture Saga"], 0, 2],
      ["puzzle", ["aaaaaaaaaa2"], 0, 1],
    ]);
  });

  it("keeps the flat list and title kinds without guides.json", () => {
    const [view] = playlistViews(state, ownStatuses(state.progress));
    expect(view.groups).toHaveLength(6);
    expect(view.groups.every((g) => g.series === null && g.items.length === 1)).toBe(true);
    expect(view.unsorted).toEqual([]);
    expect(view.dropped).toBe(0);
  });

  it("groups by series in the order each series first appears", () => {
    const [view] = playlistViews(state, ownStatuses(state.progress), matches);
    expect(groupBySeries(view.videos.slice(0, 3)).map((g) => g.series)).toEqual(["Fixture Saga", null]);
  });
});

describe("done from the account, and next up", () => {
  const playlist = (id: string, version: string) => ({
    playlist_id: id,
    title: `Genshin Impact - Fixture Land ${version}`,
    region: "Fixture Land",
    version,
    tracked: true,
    complete: true,
    video_count: 3,
    first_seen: "2026-12-01T00:00:00Z",
    last_scanned: "2026-12-09T00:00:00Z",
  });
  const m = (video_id: string, overrides: Partial<GuideMatch> = {}): GuideMatch => ({
    video_id,
    kind: "world_quest",
    series: null,
    quests: [],
    achievement_ids: [],
    sub_areas: [],
    oculus: null,
    prereq_video_ids: [],
    dropped_reason: null,
    matched_by: "plain",
    auto_done: null,
    ...overrides,
  });
  const state: GuidesStateResponse = {
    playlists: [playlist("PLfixture070", "7.0"), playlist("PLfixture072", "7.2")],
    videos: [
      video({ video_id: "old00000001", playlist_id: "PLfixture070", position: 0, title: "Old Chests" }),
      video({ video_id: "old00000002", playlist_id: "PLfixture070", position: 1, title: "Old Quest" }),
      video({ video_id: "new00000001", playlist_id: "PLfixture072", position: 0, title: "New Chests" }),
      video({ video_id: "new00000002", playlist_id: "PLfixture072", position: 1, title: "Second Act" }),
      video({ video_id: "new00000003", playlist_id: "PLfixture072", position: 2, title: "First Act" }),
    ],
    watch: [{ video_id: "new00000003", watched_pct: 95, furthest_s: null, updated_at: "2026-12-09T00:00:00Z" }],
    progress: [],
    read_only: false,
  };
  const matches: GuidesMatchSnapshot = {
    generated_at: "2026-12-10T05:17:00Z",
    amber_version: "0123456789ab",
    videos: [
      m("old00000001", { kind: "chest_route", auto_done: "Fixture Vale at 100%" }),
      m("old00000002"),
      m("new00000001", { kind: "chest_route" }),
      m("new00000002", { prereq_video_ids: ["new00000003"] }),
      m("new00000003"),
    ],
  };

  it("counts what the account proves done, unless you've said otherwise", () => {
    expect(videoState(video(), undefined, undefined, "Fixture Vale at 100%")).toBe("auto_done");
    expect(videoState(video(), "not_done", undefined, "Fixture Vale at 100%")).toBe("todo");
    const [older] = playlistViews(state, ownStatuses(state.progress), matches);
    expect(older.videos[0].state).toBe("auto_done");
    expect([older.done, older.total]).toEqual([1, 2]);
  });

  it("finishes the oldest version first and never mixes versions", () => {
    const views = playlistViews(state, ownStatuses(state.progress), matches);
    // 7.0's chest route is already proven done, so only its quest is left.
    expect(nextUp(views).map((u) => u.item.video.video_id)).toEqual(["old00000002"]);

    // With 7.0 finished, 7.2 comes up: prerequisites first, chest routes last.
    const finished = new Map([["old00000002#0", "done" as const]]);
    const up = nextUp(playlistViews(state, finished, matches));
    expect(up.map((u) => u.item.video.video_id)).toEqual(["new00000003", "new00000001"]);
    expect(up.every((u) => u.playlist.version === "7.2")).toBe(true);
    expect(up[0].reason).toBe("Needed for Second Act");
    expect(up[0].item.state).toBe("watched");
    expect(up[1].reason).toBe("Sweeps up after the quests");

    // Once the first act is done, the second one is free.
    const more = new Map([...finished, ["new00000003#0", "done" as const]]);
    const after = nextUp(playlistViews(state, more, matches), 2);
    expect(after.map((u) => u.item.video.video_id)).toEqual(["new00000002", "new00000001"]);
  });

  it("says how long is left to watch", () => {
    const [view] = playlistViews(state, new Map(), matches);
    expect(minutesLeft(view.videos[0])).toBe(10);
  });
});

describe("region art", () => {
  it("prefers the HD copy, else HoYoLAB's painting, else works it out from the emblem", async () => {
    const { regionArt, areaArt } = await import("../src/lib/regions.ts");
    const manifest = { A: { card: "/art/regions/a-720.webp", hero: "/art/regions/a-2560.webp" } };
    const region = { name: "A", icon: "https://example.invalid/city_icon/UI_ChapterIcon_A.png" };
    expect(regionArt(region, manifest)).toBe("/art/regions/a-2560.webp");
    expect(regionArt(region, manifest, "card")).toBe("/art/regions/a-720.webp");
    expect(regionArt({ ...region, name: "B", background: "https://example.invalid/bg.png" }, manifest)).toBe(
      "https://example.invalid/bg.png",
    );
    expect(regionArt({ ...region, name: "B" }, {})).toBe("https://example.invalid/city_icon/UI_ChapterBackground_A.png");
    expect(regionArt({ name: "B", icon: "" }, {})).toBeNull();
    // Nothing until the manifest has loaded, so the small art never flashes first.
    expect(regionArt(region, null)).toBeNull();
    expect(areaArt("A", manifest)).toBe("/art/regions/a-720.webp");
    expect(areaArt("Z", manifest)).toBeNull();
  });
});

describe("image sources", () => {
  it("allows paths on this site and http(s) URLs, nothing else", async () => {
    const { sanitizeImageSrc } = await import("../src/lib/elements.ts");
    expect(sanitizeImageSrc("/art/regions/natlan-2560.webp")).toBe("/art/regions/natlan-2560.webp");
    expect(sanitizeImageSrc("https://example.invalid/a.png")).toBe("https://example.invalid/a.png");
    expect(sanitizeImageSrc("//evil.invalid/a.png")).toBeNull();
    expect(sanitizeImageSrc("/art/../secret")).toBeNull();
    expect(sanitizeImageSrc("javascript:alert(1)")).toBeNull();
    expect(sanitizeImageSrc("art/x.png")).toBeNull();
  });
});
