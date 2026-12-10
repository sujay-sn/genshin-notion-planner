import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { originPattern, syncEndpoint, withPlaylist } from "../src/settings.ts";
import {
  idsFromUrl,
  isRegionPlaylist,
  parseChapters,
  parseClock,
  readPlaylistPage,
  readWatchPage,
} from "../src/youtube.ts";

const PLAYLIST = JSON.parse(readFileSync(new URL("./fixtures/playlist.json", import.meta.url), "utf8")) as unknown;

describe("playlist pages", () => {
  it("reads videos, durations, watched bars, count and owner", () => {
    const page = readPlaylistPage(PLAYLIST, "PLfixture001");
    expect(page).not.toBeNull();
    expect(page?.title).toBe("Genshin Impact - Fixture Land 7.2");
    expect(page?.video_count).toBe(3);
    expect(page?.header_channel_ids).toEqual(["UCWwuijyo4x78iXup5hOvkbw"]);
    expect(page?.complete).toBe(true);
    expect(page?.videos).toEqual([
      {
        video_id: "aaaaaaaaaa1",
        position: 0,
        title: "Fixture Statue Unlock | World Quests & Puzzles【Genshin Impact】",
        duration_s: 94,
        watched_pct: 100,
      },
      {
        video_id: "aaaaaaaaaa2",
        position: 1,
        title: "All 90 Fixtureculus Locations in Fixture Land 7.2 | In Depth Follow Along Guide【Genshin Impact】",
        duration_s: 2730,
        watched_pct: null,
      },
      {
        video_id: "aaaaaaaaaa3",
        position: 2,
        title: "ALL Chest Locations in Fixture Land 7.2 | Fixture Bay【Genshin Impact】",
        duration_s: 3723,
        watched_pct: null,
      },
    ]);
  });

  it("marks a list that loads more on scroll as incomplete", () => {
    const data = structuredClone(PLAYLIST) as {
      contents: { twoColumnBrowseResultsRenderer: { tabs: { tabRenderer: { content: { sectionListRenderer: { contents: { itemSectionRenderer: { contents: unknown[] } }[] } } } }[] } };
    };
    data.contents.twoColumnBrowseResultsRenderer.tabs[0].tabRenderer.content.sectionListRenderer.contents[0].itemSectionRenderer.contents.push(
      { continuationItemRenderer: {} },
    );
    expect(readPlaylistPage(data, "PLfixture001")?.complete).toBe(false);
  });

  it("reads the older renderer layout too", () => {
    const data = {
      metadata: { playlistMetadataRenderer: { title: "My list" } },
      contents: {
        playlistVideoListRenderer: {
          contents: [
            {
              playlistVideoRenderer: {
                videoId: "bbbbbbbbbb1",
                title: { runs: [{ text: "Old " }, { text: "layout" }] },
                lengthSeconds: "125",
                thumbnailOverlays: [{ thumbnailOverlayResumePlaybackRenderer: { percentDurationWatched: 42 } }],
              },
            },
          ],
        },
      },
    };
    expect(readPlaylistPage(data, "PLfixture001")?.videos).toEqual([
      { video_id: "bbbbbbbbbb1", position: 0, title: "Old layout", duration_s: 125, watched_pct: 42 },
    ]);
  });

  it("gives null for pages that aren't playlists or have no videos", () => {
    expect(readPlaylistPage(null, "PLfixture001")).toBeNull();
    expect(readPlaylistPage({ metadata: { playlistMetadataRenderer: { title: "Empty" } } }, "PLfixture001")).toBeNull();
  });
});

describe("watch pages", () => {
  const description = [
    "Hi travelers!",
    "0:00 Maps Preview",
    "0:21 Pre-Requirements",
    "1:29 1 to 20",
    "15:11 21 tp 42",
    "1:05:04 43 to 59",
    "Not a chapter 3:00 here",
  ].join("\n");

  it("reads chapters only from timestamps in order starting at 0:00", () => {
    expect(parseChapters(description)).toEqual([
      { title: "Maps Preview", start_s: 0 },
      { title: "Pre-Requirements", start_s: 21 },
      { title: "1 to 20", start_s: 89 },
      { title: "21 tp 42", start_s: 911 },
      { title: "43 to 59", start_s: 3904 },
    ]);
    expect(parseChapters("1:00 Starts late\n2:00 Next")).toEqual([]);
    expect(parseChapters("0:00 Only one")).toEqual([]);
  });

  it("reads the player response for the video in the URL only", () => {
    const response = { videoDetails: { videoId: "aaaaaaaaaa2", lengthSeconds: "2730", shortDescription: description } };
    expect(readWatchPage(response, "aaaaaaaaaa2")).toMatchObject({ video_id: "aaaaaaaaaa2", duration_s: 2730 });
    expect(readWatchPage(response, "aaaaaaaaaa2")?.chapters).toHaveLength(5);
    // A stale response from the previous video is ignored.
    expect(readWatchPage(response, "aaaaaaaaaa1")).toBeNull();
  });
});

describe("small rules", () => {
  it("parses clock times", () => {
    expect(parseClock("1:34")).toBe(94);
    expect(parseClock("1:02:03")).toBe(3723);
    expect(parseClock("LIVE")).toBeNull();
  });

  it("picks up region playlists from the oldest version on", () => {
    expect(isRegionPlaylist("Genshin Impact - Snezhnaya 7.2")).toBe(true);
    expect(isRegionPlaylist("Genshin Impact - Snezhnaya 7.0")).toBe(true);
    expect(isRegionPlaylist("Genshin Impact 5.8 - Natlan")).toBe(false);
    expect(isRegionPlaylist("Genshin Impact Luna 4 - Nod-Krai")).toBe(false);
    expect(isRegionPlaylist("Genshin Impact - Valiant Chronicles")).toBe(false);
    expect(isRegionPlaylist("Genshin Impact - New Land 10.0")).toBe(true);
    expect(isRegionPlaylist("Genshin Impact - Snezhnaya 7.2", "7.4")).toBe(false);
  });

  it("reads video and playlist IDs from URLs", () => {
    expect(idsFromUrl("https://www.youtube.com/watch?v=aaaaaaaaaa1&list=PLT5Qn4XaBe3w&t=90s")).toEqual({
      videoId: "aaaaaaaaaa1",
      playlistId: "PLT5Qn4XaBe3w",
    });
    expect(idsFromUrl("not a url")).toEqual({ videoId: null, playlistId: null });
  });

  it("keeps tracked lists unique, newest first", () => {
    const once = withPlaylist({ playlists: ["PLold00001"], videos: ["aaaaaaaaaa1"] }, "PLnew00001", ["aaaaaaaaaa1", "aaaaaaaaaa2"]);
    expect(once).toEqual({ playlists: ["PLnew00001", "PLold00001"], videos: ["aaaaaaaaaa1", "aaaaaaaaaa2"] });
    expect(withPlaylist(once, "PLold00001", []).playlists).toEqual(["PLold00001", "PLnew00001"]);
  });

  it("turns the Worker address into a permission pattern and sync URL", () => {
    expect(originPattern("http://localhost:5173")).toBe("http://localhost/*");
    expect(originPattern("ftp://example.com")).toBeNull();
    expect(syncEndpoint("https://genshin.example.com/")).toBe("https://genshin.example.com/api/guides/sync");
    expect(syncEndpoint("nope")).toBeNull();
  });
});
