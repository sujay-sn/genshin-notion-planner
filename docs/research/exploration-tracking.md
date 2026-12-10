# Exploration and story tracking: research

Researched 9 Dec 2026. This is input for a design section, not the design itself. Nothing here is built yet.

## 1. The goal

Track progress through everything that isn't character building: world quests, puzzles, chests, oculi, hidden achievements and the rest of what 100% exploration takes. The guide source is KyoStinV's per-version YouTube playlists. The current habit is to work through every video in a version's playlist, which ends at 100% exploration for those areas.

So the app needs three things:

1. The checklist itself: every video in the playlists Sujay follows, with a tick for each.
2. Real numbers from the account, so the app can show how close each area is to 100%.
3. A link between the two, so "Ashveil Peak is at 100%" can say which videos are finished.

## 2. What the account tells us

There's no new login needed. The HoYoLAB cookies the planner already uses cover all of this.

### Battle Chronicle `index` (genshin.py)

The installed genshin.py (1.7.32) has `get_partial_genshin_user(uid)`, one call to the `index` endpoint. The planner doesn't call it yet. It returns:

| Field | What it holds |
|---|---|
| `stats.anemoculi` … `stats.lunoculi`, `stats.cryoculi` | Oculi collected, per element, account-wide. Lunoculi come from `moonoculus_number`. |
| `stats.common_chests`, `exquisite_chests`, `precious_chests`, `luxurious_chests`, `remarkable_chests` | Chests opened, per tier, account-wide |
| `stats.achievements`, `unlocked_waypoints`, `unlocked_domains` | Counts only |
| `explorations[]` | One entry per region: `explored` (per-mille ÷ 10), `offerings` (Statue, reputation, tree levels), `boss_list` kills, Natlan tribes |
| `explorations[].area_exploration_list[]` | Sub-area name and percentage, e.g. a single area inside Nod-Krai |

The sub-area list is the most useful part. It's per area, named, and updates as soon as you open a chest in game.

### Map account endpoints (already captured in `docs/endpoints.md`)

- `get_game_exploration_rate` returns the same percentages keyed by nation ID and 65 area IDs. It's a backup if `index` ever drops the sub-areas.
- `mark_map_point_list` returns pins you've marked as found on the interactive map. It's empty for this account, and it only reflects what you click on the map, not what you did in game.
- `get_spot_kinds` shows in-game pin sync is off. That's about custom map pins, not collection state.

### Map static endpoints (no login)

`v3/map/point/list` with `label_ids` returns every pin in a category with its `area_id`. That gives a total per area for oculi, chests, Seelie and so on. It's only as accurate as the map's own data, so it works as a rough denominator, not a ground truth.

## 3. What the account can't tell us

None of the HoYoLAB data says which quest you've finished or which chest you opened. Chest and oculus counts are account-wide totals, not per area, so "3 chests left in this area" can't be worked out exactly. Achievement progress is a count, not a list.

So the checklist has to be ticked by hand. The account data is there to show progress and to suggest ticks, never to tick things on its own.

## 4. KyoStinV's playlists

Channel ID `UCWwuijyo4x78iXup5hOvkbw`. Checked from the channel's playlists page and playlist RSS feeds on 9 Dec 2026.

**Per-version playlists.** The names vary over time:

- `Genshin Impact 5.8 - Natlan`
- `Genshin Impact Luna 1 - Nod-Krai`, `Genshin Impact Luna 4 - Nod-Krai`, `Genshin Impact Luna 6 - Mondstadt + Temple of Space`, `Genshin Impact Luna 8 - Frost Moon`
- `Genshin Impact - Snezhnaya 7.0`, `Genshin Impact - Snezhnaya 7.2`
- Plus `Genshin Impact - Valiant Chronicles`, and catch-all playlists for all oculi, all Shrines of Depths, world quests and puzzles, farming routes and guides.

The "Luna N" names don't carry the version number, but the video titles do ("Nod-Krai 6.3 Luna 4"). So version should come from titles, with the playlist name as a fallback. Which version each "Luna" name maps to should be confirmed by Sujay, not guessed.

The channel also posts Endfield, Arknights and HSR playlists, so the app should only follow playlists Sujay picks.

**Video titles follow a few fixed patterns.** These are from the Luna 4 playlist:

| Kind | Example title |
|---|---|
| World quest | `Wind-Stirred Ripples - Nightingale's Song \| World Quests & Puzzles【Genshin Impact】` (quest, then series) |
| Single quest or puzzle | `Echoes of a Forsaken Song \| World Quests & Puzzles…`, `Phantom Wolfs Puzzle - The Lone Wolf's Memory \| …` |
| Oculus route | `All 80 Lunoculus Locations in Nod-Krai 6.3 Luna 4 \| In Depth Follow Along Route…` |
| Chest route | `ALL Chest Locations in Nod-Krai 6.3 Luna 4 \| In Depth Follow Along…`, older ones add the count: `(169 In Achievement)` |
| Achievement | `Parting Ways on the Journey Home Achievement \| Kuzmich Shop \| …` |
| Local legends | `3 New Local Legends \| Valiant Chronicles: Mandragora + Hiljetta + Homesick Wolf…` |
| Others seen on the channel | `Surveying & Mapping Studies`, `Hidden Trove Locations`, `Shadow Realm Treasure Vaults` |

**Descriptions hold a dependency list.** The Luna 4 chest-route video has a "Pre-Requirements" section: a nested list of quest series and quests, each with a `youtu.be` link to its own video. Quest videos carry the same tree for their series. The chest-route description also names the sub-areas it covers (Voidsea Outlook, Wavechaser Plain, Ashveil Peak), and those match the sub-area names in `area_exploration_list`.

That gives us, for free:

- A real order: quests first, then the chest route that needs them.
- Quest series grouping.
- A link from a chest route to the sub-areas whose percentages it should move.

The parser should treat this as helpful, not guaranteed. Descriptions are free text and the format could change.

### Scope: 7.0 onward (decided 9 Dec 2026)

Tracking starts at version 7.0. Older playlists (5.x, the Luna playlists) aren't tracked. New map areas ship every second version, and that's when KyoStinV starts a new region playlist, so the app should expect one new playlist per map release, named like `Genshin Impact - Snezhnaya 7.0`. A playlist keeps growing for a few weeks after release (most 7.2 videos went up 9 to 15 Nov 2026), so the app rescans a playlist whenever it's opened and flags it as possibly incomplete early on.

The two playlists in scope today, read from their playlist pages on 9 Dec 2026:

- **Snezhnaya 7.0** (`PLfiLXZPV8ufs`): 45 videos on the first page load. A Cryoculus route ("All 140 Cryoculus"), local legends, quest series ("In the Dwelling of Life", "Hesperides of Love and Hate", "On One Side a Palace, On the Other a Tomb"), single world quests, Shadow Wingdrops (58), Shadow Realms and Treasure Vaults, Shrines of Depths, firearms parts, Meeting Point quests, and two chest routes ("Part 1 \| Volkodlak Tundra + Flamefeather Valley", and the full route "(345 in Achievements)").
- **Snezhnaya 7.2** (`PLT5Qn4XaBe3w`): 29 videos. A Statue of the Seven unlock, local legends, "All 90 Cryoculus", Shadow Wingdrops (15), Act 1 to Act 4 videos of a quest series, Meeting Point quests, world quests, achievements, Shrines part 2, Treasure Vaults, and chest routes naming Novokitezhgrad + Wingspan Peak.

Notes for the parser:

- Playlist IDs are the newer short form (13 characters), not the long `PL…` IDs older playlists use.
- Some videos are Act videos of a quest series. If Amber types one as an Archon quest (`aq`), it's dropped from the list: Archon quests aren't tracked at all.
- Cryoculus routes give a total per version (140 + 90). The account's `cryoculi` count can be compared against the sum.
- Oculus route videos have chapters in their descriptions that split the route into numbered ranges. 7.0 has `1 to 35`, `36 to 70`, `71 to 105`, `106 to 126` and `127 to 140`. 7.2 has `1 to 20` through `72 to 90`. Each chapter becomes a sub-task. YouTube's watch bar gives the last position in the video, so with the chapter timestamps the app knows which range was reached. The `cryoculi` count checks it.
- Shadow Wingdrops, firearms parts and Shadow Realm vaults aren't in the Battle Chronicle stats, so those videos can only be marked by watch status or by hand.

**Matching test (9 Dec 2026).** A plain title match against Amber (quest `chapterTitle` or series `chapterNum`, and achievement titles) placed 41 of the 74 videos as world quests and 7 as achievements. The other 28 split into two groups. Most aren't quests and a pattern rule can sort them: oculus and chest routes, Shrines, Shadow Wingdrops, Statue unlocks, local legends, firearms parts. About 8 really are quests the plain match missed: Act videos named after a sub-quest ("Hatred, and the Throne of Those Who Hate" is a step inside Amber's "A Mirror That Reflects the Foe"), a typo ("The Tides Echo Temselves"), and noise like "(Check Pinned Comment)".

## 5. Getting playlist data

| Option | Works? | Notes |
|---|---|---|
| Playlist RSS (`/feeds/videos.xml?playlist_id=`) | Partly | No key needed, titles and full descriptions included, but capped at 15 entries. Tested: every playlist returned at most 15. Not enough for a full version. |
| YouTube Data API v3 | Yes | `playlists.list` with `channelId` lists the playlists. `playlistItems.list` returns 50 items per page. Each call costs 1 unit out of a free 10,000 a day, so a weekly refresh of every followed playlist costs a few dozen units. Needs a free API key from a Google Cloud project. |
| Scraping the page or yt-dlp | Avoid | Works today, breaks without warning, and is against YouTube's terms. |

**Watched status isn't available.** The Data API can't tell whether Sujay watched a video. The watch history playlist (`HL`) has returned empty lists since September 2016. Two partial substitutes:

- **Videos played inside the app.** The embedded player's IFrame API reports when a video ends, so the app can offer "Mark done?" when one finishes. This only covers videos watched in the app.
- **Google Takeout.** A one-time export of YouTube watch history gives the videos watched and when. It could pre-fill a backfill: "you watched 41 of 48 videos in Luna 4, tick them?"

- **A companion browser extension.** For a signed-in user with watch history on, YouTube draws its own red progress bar on watched thumbnails, including on playlist pages, and that history covers every device. An extension can read those bars on a KyoStinV playlist page and send the watched video IDs to the Worker. That makes watched status automatic with no API. Existing extensions already do this kind of detection (e.g. "Hide Watched YouTube Videos" and UrTube read YouTube's built-in bar). The catch: it depends on YouTube's page markup, so selectors break when YouTube changes its layout.

Two playlist trackers were checked on 9 Dec 2026 and neither solves this on its own. TrackMyCourse (Chrome Web Store, GPLv3 on GitHub) uses manual checkboxes stored in `chrome.storage`, with a JSON export. "YouTube Playlist Progress Tracker" keeps everything on the device, and its listing doesn't say how it detects watched videos or mention any export. A Leyline extension would be written from scratch rather than forked, so the GPL doesn't come along.

**Could the extension replace the Data API?** Partly. A playlist page already holds each video's ID, title, position, duration and watch bar, in the page's embedded `ytInitialData` JSON (more stable to read than CSS classes). That's enough for the checklist and watched status. Descriptions, which carry the prerequisites and sub-area names, aren't on the playlist page. They're on each video's own page, and the extension can read one there whenever Sujay opens that video. Fetching every video page in the background would be scraping, which YouTube's Terms of Service forbid. So the split is: the extension reads what's on screen (playlist contents, watched bars, descriptions of videos he opens), and the Data API, or nothing, fills in descriptions he hasn't opened yet.

Either way, watched is a hint, not done. Watching a guide doesn't mean the chest was opened.

The Data API is the right choice. One policy point matters: YouTube's Developer Policies say stored API data like titles and descriptions must be refreshed or deleted within 30 days. A weekly refresh covers that, and a cache older than 30 days should be dropped rather than shown.

The app can embed each video with the official player (`youtube-nocookie.com/embed/<id>`), or link out. The embedded player is allowed by the terms. Downloading or re-hosting videos is not.

## 6. Game data to match against

Project Amber (`gi.yatta.moe/api/v2/`), which the planner already uses and caches per version:

- `en/quest`: 1,774 chapters on 9 Dec 2026. Types: `wq` world quests (1,200), `aq` Archon (53), `lq` Story (83), `eq` event (179), `iq` (257). Series quests have `chapterNum` (the series name) and `chapterIcon` (a region icon, e.g. `UI_ChapterIcon_Snezhnaya`). Single world quests have neither.
- `en/quest/<id>`: the quest's steps and dialogue. Too heavy to fetch for every quest. Only useful for spot checks.
- `en/achievement`: 75 categories, 1,608 achievements, each with a `version`. 488 of them have `tasks` that name the quest that unlocks them (`finishMainQuest` with a chapter title).

Matching a video to an Amber quest by title works for most quest videos. The quest name is the part before the first ` | ` or ` - `. This gives each video a stable quest ID and, through achievements, an achievement count per video. It also lists Story quests (`lq`), which KyoStinV's exploration playlists don't cover. Archon quests (`aq`) are assumed complete (Sujay, 9 Dec 2026), so they aren't tracked.

## 7. Achievement scanners (optional)

Per-achievement completion isn't available from HoYoLAB. The community answer is OCR on the in-game achievement screen, exported as UIAF (the shared achievement JSON format from UIGF-Org). Cocogoat does this in the browser, and Paimon.moe, Seelie.me and Snap Hutao all import or export UIAF.

A UIAF import would let the app tick achievement videos and quests in bulk once. It's optional and later. Tools that read the game client's memory or network traffic (YaeAchievement and similar) should stay out, since that's the kind of third-party access that risks the account.

## 8. Proposed design

### Data

**Guide catalog**, built weekly from the followed playlists, kept as a cached JSON file like `meta.json`:

```
playlists[]: playlist_id, title, version, region, fetched_at
  items[]: video_id, position, title, published_at,
           kind (world_quest | puzzle | chest_route | oculus_route | achievement | local_legend | other),
           quest_name, quest_series, amber_quest_id?, achievement_ids[],
           sub_areas[] (named in title or description), oculus_count?, chest_count?,
           prereq_video_ids[] (from the description)
```

**D1, set by Sujay** (D1 stays the source of truth):

- `guide_playlists`: which playlists are followed, and whether the older ones were already done before the app existed.
- `guide_progress`: `video_id`, `status` (done or skipped), `done_at`.

**Snapshot, from the account each run:** regions with percentages, sub-areas, offerings; oculi by element; chests by tier; achievement, waypoint and domain counts. The Worker already keeps past snapshots, so changes since the last run come from diffing the latest two.

### How it behaves

- **Explore page.** One card per followed playlist with a progress ring (videos done out of total), and the account's percentages for the areas it covers. Inside, videos grouped by quest series, in prerequisite order, with a tick and the embedded player.
- **Next up.** The first few videos whose prerequisites are done. Chest routes only show once their quests are ticked.
- **Suggestions, never auto-ticks.** When every sub-area a chest route names reaches 100%, the app suggests ticking it. When the account's Lunoculi count reaches the map's Lunoculus total for those areas, the same goes for the oculus route. One tap confirms.
- **Backfill.** Adding a playlist from an older version asks whether it's already done, and ticks it all in one go.
- **Story.** Archon quests are always treated as done. Story quests from Amber could be a second checklist, ticked by hand (or by a UIAF import later), if wanted.
- **Watched hints.** A video that ends in the embedded player prompts "Mark done?". A Takeout import can pre-fill a backfill.
- **Today.** Exploration stays off Today except maybe one line ("Next: Tower of Inversion, 3 min"). Today stays about resin and builds.

### Where the code goes

- `src/gplanner/hoyolab/`: add the `index` call through genshin.py's `get_partial_genshin_user`.
- `src/gplanner/youtube/` (new): the Data API client with retries and a 7-day cache. It makes network calls, so the CLAUDE.md network rule and the network-guard test need it added.
- `src/gplanner/planner/guides.py` (new, pure): title parsing, description prerequisite parsing, Amber matching, progress joins and suggestions.
- `config.py`: `YOUTUBE_API_KEY` and the channel ID. The key lives in `.env`, like the other secrets.
- `web/`: D1 migration for the two tables, `GET/PUT` routes with the same validation and body cap as ticks, the Explore page, and demo-host `403`s on writes.

An alternative is to fetch and classify in the n8n pipeline, which already runs weekly and has an LLM step. That fits the "AI-assisted" angle, but the titles are regular enough that plain parsing should handle nearly all of them. A sensible split: parse in Python first, and add an LLM fallback in n8n later only for titles the parser can't place.

### Matching with an LLM in n8n

The n8n meta pipeline already runs an LLM step and validates what comes out, and the matching can work the same way:

1. **Input.** New or changed videos the extension sent to the Worker (ID, title, position, length, description if captured).
2. **Plain match first** (a Code node). Amber title and series match, pattern rules for non-quest videos, and Amber's quest detail (`quest/<id>`, only for chapters from the tracked versions) so sub-quest names match too. This handles most videos with no LLM call.
3. **LLM for the rest.** For each leftover video, the model gets the title, the description, and a short candidate list from Amber (quests and achievements from the same versions with similar titles). It picks IDs from that list or answers `none`. It never names a quest or achievement from its own memory, because 7.x content is newer than most models' training data and CLAUDE.md forbids invented game data.
4. **Validate.** Every ID must exist in Amber, every `kind` must be in the enum, and Archon quests are dropped. Anything that fails goes back as unmatched rather than guessed.
5. **Output.** `guides.json`, checked into the pipeline output like `meta.json` and read by `gplanner run` into the snapshot. Descriptions also go through the LLM step to pull out the Pre-Requirements tree as video IDs.

Result per video: `kind`, `amber_quest_id`, the parent series (`chapterNum`), `achievement_ids` (via Amber achievement `tasks`), `prereq_video_ids`, and for oculus routes the chapter ranges.

## 9. Build stages

1. **Account exploration.** `index` into the snapshot and a first Explore page showing regions, sub-areas, oculi and chests, with changes since the last run. Useful on its own, no YouTube yet.
2. **Guide checklist.** YouTube client, title parsing, the catalog, D1 progress, ticks on the Explore page, playlist picking and backfill.
3. **Order and suggestions.** Prerequisites from descriptions, Next up, Amber quest and achievement matching, and the 100% suggestions.
4. **Story and achievements.** The Story quest checklist if wanted, a Takeout watch-history import, then the optional UIAF import.

## 10. Risks

- **Description format drift.** If KyoStinV changes how he writes "Pre-Requirements", ordering falls back to playlist order. The parser has to fail soft.
- **Title matching misses.** Some videos cover several quests or a puzzle with no quest. Those stay unmatched and are still tickable.
- **Map totals are approximate.** Oculus and chest totals from map pins can be off by a few, so suggestions say "looks done", not "done".
- **API key handling.** One more secret. It goes through `config.py` only, like the rest.
- **YouTube's 30-day rule.** Covered by the weekly refresh. A stale cache gets dropped.

## 11. Open questions

1. ~~Which playlists?~~ Answered 9 Dec 2026: per-version region playlists from 7.0 onward.
2. ~~Backfill?~~ Answered 9 Dec 2026: some of 7.0 is done, none of 7.2. No manual backfill. On the first visit to the 7.0 playlist, the extension reads which videos have a watch bar, and the account's sub-area percentages and Cryoculus count mark what's provably done. Only what's left unclear gets a confirm.
3. ~~Luna mapping?~~ Moot: the Luna playlists are before 7.0.
4. ~~Embed or link out?~~ Answered 9 Dec 2026: link out to YouTube, at the right time. Links use `watch?v=<id>&t=<seconds>s`: a chapter's start for oculus ranges, or the last watched position from the watch bar for a half-watched video. Adding `&list=<playlist>` keeps YouTube's autoplay inside the playlist. With no `t`, YouTube resumes a signed-in viewer where they stopped anyway. The embedded-player "Mark done?" idea is dropped.
5. ~~Archon and Story quests?~~ Answered 9 Dec 2026: exploration only. Archon and Story quests are tracked in game.
6. ~~YouTube Data API?~~ Answered 9 Dec 2026: not for now. The Leyline extension supplies titles, descriptions, chapters and watch positions from pages Sujay opens.

The resulting plan is in `docs/exploration-plan.md`.

## Sources

- genshin.py 1.7.32 source in `.venv` (`models/genshin/chronicle/stats.py`, `client/components/chronicle/genshin.py`)
- `docs/endpoints.md` (map account and static endpoints)
- KyoStinV channel playlists page and playlist RSS feeds, fetched 9 Dec 2026
- Project Amber `api/v2/en/quest` and `api/v2/en/achievement`, fetched 9 Dec 2026
- YouTube Data API quota costs: https://developers.google.com/youtube/v3/determine_quota_cost
- YouTube `playlistItems.list`: https://developers.google.com/youtube/v3/docs/playlistItems/list
- YouTube API Developer Policies: https://developers.google.com/youtube/terms/developer-policies
- UIAF standard: https://uigf.org/standards/UIAF.html
