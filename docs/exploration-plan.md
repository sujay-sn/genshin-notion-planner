# Exploration tracking: plan

Planned 9 Dec 2026. Background, sources and the tests behind these choices are in `docs/research/exploration-tracking.md`. This doc is the plan. When stages get built, the parts that become part of the app move into DESIGN.md as usual.

## 1. What this is

A way to track exploration in the regions that matter now, using KyoStinV's per-version YouTube playlists as the checklist and the account's own numbers as the proof.

Sujay already follows those playlists video by video, which ends at 100% exploration. Leyline should show what's left, link straight to the right video at the right moment, and mark things done by itself wherever the account data proves it.

## 2. Decisions

| Decision | Choice |
|---|---|
| What's tracked | Exploration only. Archon and Story quests are tracked in game, so they aren't tracked here. A video Amber types as an Archon quest is dropped from the list. |
| Which content | Per-version region playlists from 7.0 onward (today: Snezhnaya 7.0 and 7.2). Nothing older. |
| Where the video list comes from | A Leyline browser extension that reads the YouTube pages Sujay opens. No YouTube Data API. |
| How videos are watched | On YouTube, through links Leyline builds with the right start time. No embedded player. |
| How quests are matched | A plain match against Amber first, then an LLM step in n8n for the rest, picking only from Amber candidates and checked before use. |
| What counts as done | Something Sujay ticked, or something the account data proves. Watching a video on its own is a hint, never done. |
| Existing progress | Some of 7.0 is done and none of 7.2. No manual backfill: watched bars plus account data sort it out on the first visit, and only unclear items ask. |

## 3. How it fits together

```mermaid
flowchart LR
    yt["YouTube pages<br/>(playlist, watch)"] --> ext["Leyline extension"]
    ext -->|"POST /api/guides/sync"| worker["Worker"]
    worker <--> d1[("D1: playlists, videos,<br/>watch, progress")]
    worker -->|"GET /api/guides/videos"| n8n["n8n guides-match<br/>(plain match + LLM)"]
    amber[("Amber quests,<br/>achievements")] --> n8n
    n8n --> gj[("guides.json")]
    hoyo[("HoYoLAB index")] --> run["gplanner run"]
    gj --> run
    worker -->|"GET /api/guides/state"| run
    run -->|"POST /api/ingest"| worker
    worker --> app["Explore page"]
```

Each part has one job:

- **Extension:** reads what's on the YouTube page you're looking at and sends it to the Worker. It never loads pages in the background.
- **Worker and D1:** store the raw video list, watch positions and anything Sujay sets. D1 stays the source of truth for what he sets.
- **n8n:** turns titles and descriptions into quest, series, achievement, prerequisite and sub-area data, checked against Amber, written to `guides.json`.
- **gplanner run:** reads the account's exploration numbers, `guides.json` and the Worker's guide state, works out what's done and what's next, and puts it in the snapshot.
- **Explore page:** shows it and takes ticks.

Nothing here adds a new network caller to the Python code. `hoyolab/` gets one more call, `web/` reads one more route, and `guides.json` is a local file. The extension is a new top-level folder.

## 4. The extension (`extension/`)

Chrome, Manifest V3, loaded unpacked. It isn't published.

**On a KyoStinV playlists page** it finds playlists named `Genshin Impact - <Region> <version>` with a version of 7.0 or later and offers to track them. A "Track this playlist" button on any playlist page covers anything the name rule misses.

**On a tracked playlist page** it reads the page's embedded data (`ytInitialData`). It doesn't read CSS classes, which change more often. It sends:

- each video's ID, title, position and length
- the watched bar for each video, when YouTube shows one
- whether more videos load on scroll, so a playlist can be marked incomplete

**On a watch page for a tracked video** it sends:

- the description (`ytInitialPlayerResponse.videoDetails.shortDescription`), for prerequisites and sub-area names
- the chapter list (title and start time), for oculus ranges
- the furthest position reached, from the video element, throttled to one update every 15 seconds. This is better than the watched bar, which only stores the last position.

How it works inside:

- YouTube is a single-page app, so the extension listens for `yt-navigate-finish` and reads the data again after each in-app navigation.
- Page data like `ytInitialData` lives in the page's own JavaScript world, so a small script runs in the `MAIN` world and passes data to the content script with `postMessage`.
- It only runs on `youtube.com` and only talks to the Leyline Worker origin set in its options.
- A sync token is set once in the options and sent as a Bearer token. Before deploy this moves behind Cloudflare Access along with the other writes.

**Rules it keeps:** it reads pages Sujay opens and nothing else. It never fetches other YouTube pages, never touches the player beyond reading its position, and stores nothing of his outside the Leyline Worker.

## 5. Data

### D1 (migration `0006`)

| Table | Key | Holds | Written by |
|---|---|---|---|
| `guide_playlists` | `playlist_id` | title, region, version, `tracked`, `complete` (no more to load), first seen, last scanned | extension, Sujay (track or untrack) |
| `guide_videos` | `video_id` | playlist, position, title, length, description, chapters (JSON), last seen, `removed` | extension |
| `guide_watch` | `video_id` | watched-bar percent, furthest position in seconds, updated at | extension |
| `guide_progress` | `video_id`, `chapter` (0 for the whole video) | `done` / `not_done` / `skipped`, set at | Sujay |

`guide_progress` only holds what Sujay sets. Anything the app works out stays computed. That way a wrong guess never gets stored, and his own tick always wins, including a `not_done` that overrides the app.

### Worker routes

- `POST /api/guides/sync`: one call per page visit from the extension. Bearer-protected, strictly validated, with a larger body cap than ticks (descriptions run to a few KB; 256 KB per call).
- `GET /api/guides/state`: playlists, videos, watch data and progress, for `gplanner run` and the Explore page.
- `GET /api/guides/videos?since=`: videos and descriptions new or changed since a time, for n8n. Bearer-protected.
- `PUT /api/guides/progress/:videoId` and `PUT /api/guides/playlists/:id`: ticks and tracking from the app. Same validation as ticks.
- The demo host answers `403` on every write, as it does today.

### `guides.json` (from n8n)

```
schema_version, generated_at, amber_version, min_version,
stats { videos, plain, llm, none, dropped }
videos[]: video_id, playlist_id, version, region, title, changed_at,
          kind (world_quest | puzzle | achievement | chest_route | oculus_route |
                shrine | collectible | local_legend | unlock | other),
          quests[] { chapter_id, story_id | null }, series | null, achievement_ids[],
          sub_areas[], oculus { element, count } | null,
          prereq_video_ids[], prereq_from ("description" | "llm" | null),
          dropped_reason ("archon" | null), matched_by ("plain" | "llm" | "none")
```

It has a JSON Schema in `meta-n8n/schema/guides.schema.json`, like `meta.json`.

Changes from the first draft, made while building stage 4:

- `quests[]` replaces `amber_quest_id`, because one video can cover two quests ("A Lovely Oasis Holiday + Dark Clouds in a Wine Bottle"). `chapter_id` is Amber's quest chapter; `story_id` is the sub-quest inside a series, or `null` when the video covers the whole chapter.
- `chest_count` is gone. No title gives a chest count for its own route ("345 in Achievements" is the region's achievement total), and stage 5 works from sub-area percentages instead.
- `amber_version` is a short hash of the Amber lists the run used. Amber's API has no version field, and the hash still tells the next run when to ask the LLM again.
- `changed_at` comes from a new D1 column that only moves when a video's title, description or chapters change. Watch updates and rescans don't count, so the LLM isn't asked again for a video it already answered.

### Snapshot additions

- `exploration`: per region `explored`, offerings, sub-areas with percentages; oculi by element; chests by tier; achievement count; as-of time. From `get_partial_genshin_user`.
- `guides`: per tracked playlist, its videos with status (`done`, `auto_done` with the reason, `watched`, `todo`, `unsorted`), the YouTube link, and oculus chapters with their own status and link. Also `next_up`, a short ordered list.

## 6. Matching in n8n (`meta-n8n/workflows/guides-match.json`)

Runs by hand, or daily at 05:17 UTC once it's switched on in n8n. Most runs ask the LLM nothing, so a daily run costs little and picks up new videos soon after the extension sees them. Its Code node scripts live in `meta-n8n/guides-match/` and `build.py` there writes the workflow JSON.

1. **Fetch** the tracked videos from the Worker, and Amber's quest and achievement lists. Quest detail (`quest/<id>`) is fetched only for world quest series from regions with achievements from 7.0 onward, so sub-quest names (the "Act" videos) can match. Amber's quest list has no version, so the chapter's region icon stands in: an achievement from 7.0 or later that finishes a quest marks that quest's region icon as current. For Snezhnaya that's ten series. All videos are fetched each run (about a hundred, so it's cheap), and `changed_at` decides which ones need the LLM again.
2. **Plain match** in a Code node. The quest name is the title before ` | `, split on ` - `. It's matched against Amber chapter titles, series names and sub-quest titles, and the achievement title for videos ending in "Achievement". Pattern rules sort the non-quest videos (oculus and chest routes, Shrines, Shadow Wingdrops, Statue unlocks, local legends, firearms parts). Chapters are parsed from descriptions with a regex. In the test on the current playlists this placed 48 of 74 videos and sorted most of the rest by pattern. The built version places 73 of 74: it also strips the `(Check Pinned Comment)` prefix, allows a two-letter typo when nothing else is as close ("Temselves", "Forbidden" for Amber's "Forbidding"), splits "A + B" into two quests, takes the part after the dash when that part is a one-quest chapter, and matches sub-quest names that only an achievement's task mentions ("Winner Takes All"). Prerequisites come from the links inside a description's Pre-Requirements block only, so a series list further down isn't mistaken for them.
3. **LLM for the leftovers.** For each one, the model gets the title, the description and up to 15 Amber candidates from the same versions with the closest titles. It returns candidate IDs or `none`. It never names a quest or achievement on its own. The same step reads each description's Pre-Requirements list into video IDs and pulls out sub-area names for chest routes.
4. **Validate.** Every ID must exist in Amber, `kind` must be in the enum, prerequisite IDs must be tracked videos, and Archon quests are marked dropped. A failure becomes `matched_by: "none"` instead of a guess.
5. **Write** `output/guides.json`. `tests/test_guides_workflow.py` runs each Code node under node against a fixture cut from Amber's lists, checks the output against the schema, and fails if the workflow JSON is out of date with its sources.

## 7. Done, hints and what's next

**As built (10 Dec 2026), the work is split in two.** This first draft had gplanner work out every status and the Next up list at run time. Ticks happen in the app between runs, though, so a list worked out at run time would be wrong the moment you tick something. So:

- **gplanner** (`planner/guide_status.py`, pure) works out only what the account's numbers prove, and why. Those numbers only change when a run happens anyway. They go into the snapshot as `guides.videos[].auto_done` (a reason or `null`), with `guides.oculi` (collected against what the routes track), `guides.playlist_areas` and `guides.unmatched_areas`.
- **The app** (`web/src/lib/guides.ts`) puts that together with your live ticks and watch positions, so the status and Next up change the moment you tick. gplanner doesn't need to read guide progress from the Worker at all.

Changes to the rules below, made while building:

- A chest route is done when the sub-areas it names are all at 100%. The Pre-Requirements condition is gone: once an area is at 100%, what the route is for is done, whatever order you got there in.
- "Every sub-area of a playlist's region" became the areas the playlist covers. A playlist covers the areas its chest routes name, and the region's areas no playlist names go to its oldest playlist, since each new version adds map areas that its own chest routes name. On the live account that gives 7.2 Novokitezhgrad and Wingspan Peak, and 7.0 the other five.
- Achievements and local legends are left out of the whole-playlist rule. They don't move the percentage, so 100% doesn't prove them.
- Unticking a video the account proves done saves `not_done`, so your call sticks.
- Next up never mixes versions and starts with the oldest: it lists videos from the oldest playlist that still has something ready, and moves to the next version only once that one is through. (The first draft put the newest playlist first.)

The first draft, for reference:

Each video's status is worked out every run, in this order:

1. **Sujay's own setting** in `guide_progress`, if there is one.
2. **Proof from the account (`auto_done`):**
   - A chest route is done when every sub-area it names is at 100%, and so is every quest in its Pre-Requirements.
   - Oculus routes for one element are all done when the account's count for that element reaches the sum of their titles' counts (Cryoculi: 140 + 90). Short of that, the app shows the shortfall, and chapters up to the furthest position watched show as watched.
   - When every sub-area of a playlist's region is at 100%, every exploration video in that playlist is done.
3. **Hint (`watched`):** furthest position or watched bar at 90% or more. It shows a "Done?" button that confirms with one tap.
4. **Otherwise `todo`,** or `unsorted` if n8n hasn't matched it yet.

**Links** are `https://www.youtube.com/watch?v=<id>&list=<playlist>`, plus `&t=<seconds>s`:

- a chapter's start for an oculus range
- the furthest position, for a video stopped partway through
- nothing for a fresh video. YouTube resumes a signed-in viewer on its own anyway.

**Next up** is up to five `todo` or `watched` videos whose prerequisites are all done, in playlist order. Chest routes come after their quests, and a region's newest playlist comes first.

## 8. Explore page (`/explore`)

- **Region card:** Snezhnaya's overall percentage, each sub-area as a bar, Cryoculi collected against the tracked total, chests by tier (account-wide). It also shows what changed since the last run ("+12 chests, Volkodlak Tundra 96% → 100%").
- **Next up:** each item has a kind chip, why it's next ("needed for the Novokitezhgrad chest route"), and an "Open at 23:27" link.
- **Per playlist:** a progress ring (done out of total), videos grouped by series in order, oculus videos expanding into their chapter ranges, and a banner when the extension hasn't seen the whole list yet (more videos load on scroll, or the playlist's count is higher than what's in).
- **Unsorted:** videos n8n couldn't place, still tickable.
- **Today** gets one line at most ("Next exploration: Curious Lights, 4 min") and links to Explore. Today stays about resin and builds.
- It uses the same liquid-glass look, mobile tab bar and demo-host behaviour as the other pages.

## 9. Stages

**Status, 10 Dec 2026:** stages 1 to 3 are done and checked live. Stage 1 runs against the real account. In a signed-in Chrome, both Snezhnaya playlists synced in full (45 and 29 videos), YouTube's watched bar came through for 24 of the 7.0 videos, and watch pages saved descriptions, lengths and a furthest point that kept moving while a video played. Oculus chapters were checked by running the same reader and the Worker's validator on the live 7.0 Cryoculus page: all seven chapters pass, and they reach D1 the first time that video is opened. `GET /api/guides/videos?since=` waits for stage 4, which is the only thing that needs it.

**Status, 10 Dec 2026 (stage 4):** built on `feat/exploration-matching` (stages 1 to 3 merged earlier) and run live in n8n against the real playlists and Amber's live lists. 73 of 74 videos match plainly; the LLM placed the last one, "Edge of Survival", as the "Ace of Survival" achievement, the only candidate it was offered. Nothing ended up `none`, every ID checks out against Amber, the seven quest series group as expected, and none of the 74 is an Archon quest. No prerequisites yet: only two videos have descriptions in D1 so far, and neither has a Pre-Requirements block. They fill in as watch pages are opened. Getting the workflow to reach the local Worker took two dev-server settings: Vite now binds to `127.0.0.1` (Docker Desktop can't reach `::1`) and allows the `host.docker.internal` host name.

**Status, 10 Dec 2026 (stage 5):** merged (PR #34), which completes the plan. On the live account the playlists split their areas as expected (7.2: Novokitezhgrad and Wingspan Peak; 7.0: the other five), Cryoculi show 28 of 230, every area name in a title matches HoYoLAB, and nothing is marked done automatically, which is right: no Snezhnaya area is at 100% yet (Volkodlak Tundra is highest at 64.1%). The automatic marking itself is checked by tests on the fixture until an area gets there. Next up and the Today line work from your ticks and watch positions, live in the app. Next up finishes 7.0 before it shows anything from 7.2.

All five stages go on one branch, `feat/exploration`, with a commit or two per stage. If it's worth merging part of it early, stage 1 can be raised as its own PR from that branch, and the rest continue on it.

| Stage | Delivers | Done when |
|---|---|---|
| 1. Account exploration | `get_partial_genshin_user` in `hoyolab/`, `exploration` in the snapshot, a first Explore page with the region card and changes since last run | A live run shows Snezhnaya's sub-areas and the Cryoculus count. Offline tests use a scrubbed fixture. |
| 2. Extension and checklist | `extension/` reading playlist pages, D1 migration, sync and progress routes, Explore checklist with links and ticks, playlist tracking | Opening the 7.0 playlist fills in all its videos with watched bars. Ticks survive a reload. Malformed syncs get `400`. The demo host answers `403`. |
| 3. Watch pages and chapters | Descriptions, chapters and furthest position from watch pages; oculus chapter sub-tasks with timed links | Opening the 7.0 Cryoculus video adds its five ranges, each link opens at its start, and the furthest position updates while watching. |
| 4. Matching in n8n | `guides-match` workflow, schema, `guides.json`, grouping by series, Archon drop, prerequisites | The current playlists match at least as well as the test (48 of 74 plain), the leftovers are placed or marked `none`, and every ID checks out against Amber. |
| 5. Done and next up | `planner/exploration.py` rules, hints and Done? buttons, Next up, the Today line | On the real account, finished 7.0 areas mark their chest routes and quests done with no ticks, and 7.2 shows everything to do. |

Stage 1 is useful on its own, and stage 2 works without n8n. The checklist is then plain titles in playlist order until stage 4 adds structure.

## 10. Repo and rule changes

- CLAUDE.md, in the same commit as stage 2: add `extension/` to the repo description, its commands (`npm ci`, `npm test`, `npm run build` from `extension/`) and "Done means". Its tests go in `extension/test/`, and fixtures are scrubbed (no channel-specific personal data, no watch history from the real account).
- The network rule doesn't change. No new Python module calls the network.
- `.env.example` and `web/.dev.vars.example`: `GUIDES_SYNC_TOKEN`. It's never printed or committed, and the extension stores its copy in `chrome.storage.local`.

## 11. Risks

- **YouTube changes its page data.** The extension's reads are kept in one small module with tests against saved, scrubbed page data, so a break shows up as a failing test and a clear "couldn't read this page" message, not wrong data.
- **Descriptions change format.** Prerequisites and sub-area names fall back to playlist order and manual ticks.
- **Sub-area names don't line up.** If HoYoLAB's names differ from the ones in titles, chest routes stop auto-completing. The n8n step maps names against the live sub-area list, and unmatched names show on the Log page.
- **LLM mistakes.** It can only pick from Amber candidates, and validation drops anything else.
- **Auth before deploy.** The sync route widens what an unauthenticated request could write, so checking the Access JWT on writes stays a hard requirement before deploy.

## 12. To confirm while building

- ~~The watched bar on a signed-in playlist page.~~ Checked 10 Dec 2026: it comes through (24 of 45 videos in the 7.0 playlist had one). The reader accepts both `percentDurationWatched` and `startPercent`. (Stage 2)
- ~~That HoYoLAB's Snezhnaya sub-area names match KyoStinV's.~~ Checked on the live account, 9 Dec 2026: HoYoLAB lists seven Snezhnaya sub-areas (Volkodlak Tundra, Everfrozen Earth, Fellfrost Peak, Flamefeather Valley, White Birch Snowgrave, Novokitezhgrad, Wingspan Peak), and the four named in chest-route titles match exactly. Novokitezhgrad and Wingspan Peak are the 7.2 chest routes; which of the other five each 7.0 route covers still comes from the descriptions. (Stage 1)
- HoYoLAB also lists child regions with their own `parent_id` (Chenyu Vale's parts, for example), and the parent then reports 0% of its own. The Explore page puts child regions inside their parent's card.
- Whether the 7.0 full chest route's description names its sub-areas. Its title doesn't. (Stage 3)
- ~~How the "Act" videos in 7.2 type in Amber: world quest series or Archon.~~ Checked 10 Dec 2026: they're world quest series (`wq`), "An Ancient Song of Flowing Crystal and Stone Chests" chapters I to III and Finale, so they're kept. None of the 74 current videos is an Archon quest. (Stage 4)
