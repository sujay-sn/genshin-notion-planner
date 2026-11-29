# Genshin Notion Planner: Design

**Version:** 2 (November 2026)
**Owner:** Sujay
**Status:** Draft, ready to start building

## 1. What this is

A Python tool that keeps a Notion planner in sync with a Genshin Impact account (AR 59, Asia server). It pulls the character roster from HoYoLAB, works out which materials each character still needs, and writes a daily page that says what to farm today, for whom, and where. The official Teyvat Interactive Map is embedded in the daily page, so "where" is one tap away.

Notion is the interface. The script does the bookkeeping. You set targets and priorities, and the script handles everything else.

## 2. Requirements

### What it does

1. **Roster sync.** Every owned character in Notion, with level, ascension, constellation, talents and weapon.
2. **Needs.** For each character you mark as building, the materials needed to go from current levels to your targets.
3. **Daily page.** Created after each server reset: live resin and when it fills, commissions, expeditions, and a farm list of what's farmable today on the server, sorted by priority, with a link to the right map route.
4. **Weekly section.** On the server's Monday: weekly boss discounts left and other weekly resets.
5. **Map.** The official interactive map embedded in the daily page, plus per-material links that open the right harvest route.

### What it must get right

- **Idempotent runs.** Running anything twice changes nothing the second time.
- **Never overwrite your edits.** Every Notion property is owned by either the script or you (section 6.2).
- **Server time is the truth for game logic.** Display times are converted to Boston time (section 7).
- **Secrets stay out of git.** Cookies, tokens and raw captures never get committed.
- **Breakage stays small.** HoYoLAB APIs are unofficial. When one changes, the run degrades and says so instead of failing outright (section 11).

### Scale and constraints

One user, one account, a few runs a day, a roster under about 150 characters. Load doesn't matter. The real constraint is Notion's API limit of about three requests per second on average, which a run of this size stays well under. The stack is Python 3.11+, since genshin.py is Python and async.

## 3. Architecture

```mermaid
flowchart LR
    sched["Task Scheduler<br/>4:10 PM local daily"] --> cli

    subgraph repo["Repo: gplanner"]
        cli["CLI"] --> planner["planner<br/>needs, farm list"]
        clock["clock<br/>server day, resets"] --> planner
        hoyo["hoyolab/client<br/>genshin.py"] --> planner
        mapc["hoyolab/map<br/>label tree, game_item"] --> planner
        data[("data/*.yaml")] --> planner
        planner --> nrepo["notion/repo"]
        mapc <--> cache[(".cache/map")]
    end

    hl[("HoYoLAB APIs")] --> hoyo
    ml[("Map static APIs")] --> mapc
    nrepo <--> notion[("Notion<br/>Characters, Materials,<br/>Needs, Daily Log")]
    you(("You")) --> notion
    notion -.->|daily page embeds| embed["Official map"]
```

Five pieces, each with one job:

| Component | Job | Talks to |
|---|---|---|
| `hoyolab/client.py` | Roster, talents, Real-Time Notes, calculator, all through genshin.py | HoYoLAB |
| `hoyolab/map.py` | Map categories, character-to-map links, harvest routes, map version | Map static APIs |
| `clock.py` | Server day, next reset, local display times | Nothing |
| `planner/` | Pure logic: needs, material classification, farm list, page content | Nothing |
| `notion/` | Schema setup, upserts, page creation | Notion |

Only `hoyolab/` imports genshin.py or calls HoYoLAB. Only `notion/` calls Notion. `planner/` and `clock.py` work on the project's own models in `models.py` and make no network calls, which keeps them easy to test. If genshin.py breaks, or we add Enka for builds later, the change stays inside one folder.

## 4. Data sources

### 4.1 HoYoLAB through genshin.py

| Data | Used for | Auth |
|---|---|---|
| Character list and details | Characters database | Cookies |
| Real-Time Notes | Resin, commissions, expeditions, weekly boss discounts | Cookies, Real-Time Notes enabled on HoYoLAB |
| Enhancement Progression Calculator | Material costs from current to target levels | Cookies |

genshin.py works out the Asia server from the UID. It's pinned to an exact version in `pyproject.toml`, since it releases monthly. Bump it on purpose and re-check the methods below against the new source.

Methods, confirmed against genshin.py 1.7.32:

| Data | Method | Requests |
|---|---|---|
| Roster with talents and weapon | `get_genshin_detailed_characters(uid)` | 2 for the whole roster (`character/list`, then `character/detail` for every ID) |
| Real-Time Notes | `get_genshin_notes(uid, autoauth=False)` | 1 |
| Calculator cost | `calculator().set_character(id, current, target).add_talent(group_id, current, target).calculate()` (`v2/compute`) | 1, plus 1 for talent group IDs when a talent is raised |
| Talent group IDs, and base talent levels as a fallback | `get_character_details(id)` (calculator `sync/avatar/detail`) | 1 per character that needs it, needs calculator sync on |

The cost request uses `add_talent` rather than `with_current_talents`. That helper picks talents by position without skipping passives, and it takes current levels from the response. With `add_talent`, current levels come from Notion, so the request alone settles the answer and can be cached (section 8). Only character level and talents are costed. Weapon and artifact costs are left out, since Characters has no weapon target. For the Traveler, the calculator is also sent the element.

Some genshin.py calls change account settings by default, and the client avoids them. `get_genshin_notes` turns Real-Time Notes on unless it gets `autoauth=False`. `get_calculator_characters(sync=True)` turns calculator sync on with no way to opt out, so it isn't used. On the first request in each process genshin.py also downloads character names from public sources (gi.yatta.moe, Enka and Dimbreath on GitHub). No account data goes with that request.

What HoYoLAB doesn't give directly:

- **Character ascension.** Only weapon ascension is reported, and the raw data has no hidden field (question 8). The client works out the lowest ascension consistent with the level. At a level cap (20, 40, 50, 60, 70, 80) the character may already have ascended, so the value is flagged as ambiguous. Your "Ascended at cap" checkbox settles it (section 6.1).
- **Which talent is which.** Talents you can level have `skill_type` 1. Characters with an alternate sprint have four of them, with the sprint third, so the client reads the first as normal, the second as skill and the last as burst.
- **Base talent levels.** Character detail levels include constellation bonuses (question 8), but targets and the calculator work on base levels. The client takes the bonuses off itself rather than making one calculator request per character. For each unlocked C3 and C5, it finds the talent whose name appears in the constellation's effect text and subtracts 3. When a longer talent name contains a shorter one, only the longer counts as named. A character goes to the calculator instead, one request, in these cases: an unlocked C3 or C5 names no talent or more than one; the constellation data disagrees with the constellation count; a level would drop below 1; or the character doesn't have 3 or 4 levelable talents. The dry run notes each one. Talents are left out of the sync, with a warning, only when the calculator fails too, for example because calculator sync is off. The live run on 28 Nov 2026 matched the calculator for all 22 C3+ characters (question 9).

### 4.2 Interactive map APIs

Found by capturing the map's network traffic. The full shapes are in `docs/endpoints.md`. We use only the small static calls. The embedded map handles everything visual, so there's no pin scraping.

| Endpoint (`sg-public-api-static.hoyolab.com/common/map_user/ys_obc/...`) | Used for |
|---|---|
| `v3/map/info` | `map_version` hash, used as the cache key |
| `v2/map/label/tree` | 821 map categories: names, spawn counts, harvest route share links |
| `v1/map/game_item` | Each character and weapon's linked map categories (specialty, enemies, boss) |
| `v1/map/get_area_pageLabel` | Nation names for area IDs |

These need no login and change about once per patch. The daily run makes one call to `map/info`. If `map_version` hasn't changed, it uses the cache in `.cache/map/<map_version>/`. The cache holds the raw responses, written to a temporary folder and renamed into place, so a half-written version never exists.

What the M3 data showed (fetched 28 Nov 2026):

- **Only local specialties link to an item.** Among character materials, `item_id` is set only on Local Specialties categories. Every Enemies category, bosses included, has `item_id` 0. So the map can say which enemies and boss belong to a character (through `game_item`), but not which material each drops.
- **Region only for older regions.** `area_label_list` holds one nation ID for Mondstadt through Sumeru specialties, and is empty from Fontaine on. A category counts as a region only when it lists exactly one.
- **Route links in Chinese, with tracking.** Route share links mostly come with `lang=zh-cn` and `utm_*` parameters. The loader rewrites them to `lang=en-us` and drops the `utm_*` ones (question 5).

**Optional, since the embed doesn't show you logged in (question 1):** `sg-public-api.hoyolab.com/.../v1/map/get_game_exploration_rate` returns exploration by nation and area. It needs cookies, the UID and `region=os_asia`.

**Deliberately not used:** `point/list`, `point_group`, and the other pin and UI endpoints. The embed already shows them.

### 4.3 Static data in the repo

| File | Contents | Updated |
|---|---|---|
| `data/domain_schedule.yaml` | Talent book and weapon material families mapped to their domain days | By hand, when a region adds new books |
| `data/material_overrides.yaml` | Type or source for any material the script can't classify | By hand, rarely |

The calculator says which materials a character needs but not which days they can be farmed. That's the gap these files fill.

`domain_schedule.yaml` lists talent book families by their one word ("Freedom"), since the three tiers are always "Teachings of", "Guide to" and "Philosophies of". Weapon families list their four tier names. Days are server days, and Sunday is added to every family. Only families confirmed by hand go in. The rest are marked TODO, so their materials show up as Unclassified rather than with guessed days. Weapon materials are empty until there's a weapon target.

`material_overrides.yaml` matches by name. It starts with Mora, the EXP books, Crown of Insight and the ascension gems. Enemy and boss drops get added as they come up.

Both files are read before any request, and a malformed entry stops the run with the file and entry named.

## 5. How materials get classified

Each material the calculator returns gets a type, a source, farm days and a resin cost, worked out in this order:

1. **In `domain_schedule.yaml`, by name:** talent book or weapon material. Farm days come from the schedule. The resin cost is 20.
2. **In the map's label tree, by item ID:** local specialty. The source, region, spawn points and route link come from the label. Farm days are every day, and the resin cost is 0. Enemy and boss categories have no item ID (section 4.2), so this step can't classify common enemy or boss drops.
3. **In `material_overrides.yaml`, by name:** whatever the override says. Enemy and boss drops are classified here.
4. **Anything else:** marked `Unclassified`. sync-needs warns about each one, naming the characters who need it and the enemy and boss categories `game_item` links them to, as a hint for the override. M4 flags them on the daily page.

Step 2 originally meant to classify enemy and boss drops from the map too. The data doesn't allow it, which is why those moved to overrides.

## 6. Notion workspace

### 6.1 Databases

`init-notion` creates all four databases under `NOTION_PARENT_PAGE_ID` and writes each data source ID to `.env` as soon as that database exists. It's safe to run again: databases whose ID is set are skipped, and the Materials finishing steps (naming the Needs relation, then the rollup and formulas) only add what's missing. `init-notion --dry-run` prints what it would create. `init-notion --check` confirms every property is still there with the right type, and names any that isn't. sync-roster runs the same check on Characters first, and stops if anything is wrong. The first real run on 28 Nov 2026 settled the API details the docs left open:

- Notion kept the reverse relation name given on create (`synced_property_name`). The rename step stays as a fallback.
- It accepted select properties created with an explicit empty `options` list.
- It accepted the `max`, `empty`, `if` and `dateAdd` formula functions.

That run created 66 Characters rows, and a second sync-roster made zero writes.

**Characters:** one row per owned character.

| Property | Type | Owner |
|---|---|---|
| Name | title | script |
| HoYo ID | number | script (upsert key) |
| Element, Weapon type, Rarity | select | script |
| Level, Ascension, Constellation | number | script |
| Normal / Skill / Burst | number, base level without constellation bonuses | script |
| Weapon | text | script |
| Last synced | date: when the script last changed this row's script-owned properties | script |
| Building | checkbox | you |
| Ascended at cap | checkbox | you |
| Priority | number (1 = first) | you |
| Target level, Target Normal / Skill / Burst | number | you |

Talent levels are base levels: what the talent books raise, what targets mean, and what the calculator expects. A C5 character showing 13 in game has 10 here. Section 4.1 explains how they're worked out.

Ascension is the lowest value consistent with the level, since HoYoLAB doesn't report it. Tick **Ascended at cap** when a character sits at a cap level (20, 40, 50, 60, 70 or 80) and has already ascended. The planner then counts one more ascension. The calculator only takes a level, so the request starts one level up (80 becomes 81). That drops the ascension materials, but it also drops the EXP for that one level, so EXP books and Mora come out slightly low (at 80: 10 Hero's Wit and about 37,000 Mora, open question 10). Away from a cap the level settles ascension, and the box is ignored. The script can't untick the box, because you own it. If it's still ticked once the character has left the cap, sync-roster warns you to untick it, so it doesn't count at the next cap.

**Materials:** one row per material used by any character you're building.

| Property | Type | Owner |
|---|---|---|
| Name | title | script |
| HoYo item ID | number | script (upsert key) |
| Type | select | script |
| Source | text (domain, boss or map category) | script |
| Region | select | script |
| Farm days | multi-select | script |
| Resin cost | number | script |
| Spawn points | number | script |
| Map link | URL (harvest route if one exists) | script |
| Needs | relation, the reverse side of Needs.Material | Notion |
| Needed | rollup, sum of Needs quantity | formula |
| Owned | number | you |
| Short by | formula, max(Needed minus Owned, 0) | formula |
| Last collected | date | you |
| Back at | formula, Last collected plus respawn hours | formula |

Type is one of Talent book, Weapon material, Local specialty, Unclassified, or an override's type (the overrides file starts with Mora, Character EXP, Crown and Ascension gem). Farm days use Mon to Sun. Materials no character needs any more stay, since Owned and Last collected are yours. Their Needed drops to 0.

**Needs:** the join table. One row per character and material pair.

| Property | Type | Owner |
|---|---|---|
| Key | title, e.g. "Zibai: Glaze Lily" | script |
| Character | relation | script |
| Material | relation | script |
| Quantity | number | script |

A Notion relation can't carry a quantity on its own, and that's why this table exists. A needs sync changes a character's rows only when their needs have changed. Rows that are no longer needed are moved to the trash, not deleted, so they can be restored from Notion.

**Daily Log:** one page per server day.

| Property | Type | Owner |
|---|---|---|
| Title | title, e.g. "Thu 26 Nov" | script |
| Server day | date | script (upsert key, with Kind) |
| Kind | select: Daily, Weekly | script |
| Resin at sync | number | script |
| Resin full at | date and time, shown in Boston time | script |
| Commissions | text, e.g. "2/4" | script |
| Weekly boss discounts left | number | script |
| Synced at | date and time | script |
| Notes | text | you |

### 6.2 The ownership rule

Each property belongs to the script or to you, never both. The script reads your properties and writes only its own. Change a target, and the next sync recalculates. Type a note, and nothing overwrites it. Formulas and rollups belong to Notion. `init-notion` writes them, and nothing touches them after that.

### 6.3 Daily page layout

Top to bottom:

1. **Header:** "Server: Thursday. Next reset 3:00 PM." Resin now, when it fills, and commissions.
2. **Warnings, if any:** expired cookies, unclassified materials, map data served from an old cache.
3. **Checklist:** commissions, spend resin, expeditions, teapot. To-do blocks.
4. **Farm list:** one to-do per material, like "Glaze Lily: 18 short, for Zibai. Inazuma. [route]". Built from today's server day, filtered to materials you're still short on, and ordered by character priority. Talent books and weapon materials come first, since they're tied to the day.
5. **Weekly block (server Mondays only):** three to-dos under a "Weekly" heading.
   - "Weekly bosses: 2 of 3 discounts left", followed by the weekly boss drops you're short on and the boss for each (Materials of Type "Weekly boss drop", from the overrides file).
   - "Reputation bounties". HoYoLAB doesn't report them, so it's a plain reminder.
   - "Parametric Transformer: ready" or "back in 5 days", left out if the account has none. HoYoLAB gives the wait in whole days until the last day, so it's shown as a wait, not a clock time that would change on every run.

   Server Monday runs from Sunday 3 PM to Monday 3 PM Boston time in winter (4 PM in summer). The block is part of that day's Daily page, so Monday's page stays Kind Daily. The Weekly option of Kind is unused.
6. **Map:** the official map at `https://act.hoyolab.com/ys/app/interactive-map/index.html?bbs_presentation_style=no_header&lang=en-us#/map/2`. The API can't size an embed (question 2). So if `NOTION_MAP_BLOCK_ID` is set, the page gets a synced copy of that block instead. To set it up, make a synced block once (on the parent page, say), put the map embed inside, size it the way you like, and copy the synced block's ID into `.env`. Every daily page then shows the map at that size. Without it, the script adds a plain embed at Notion's default size.

The farm list skips materials marked Unclassified (they're under warnings instead) and materials with no farm days (Crown of Insight). A local specialty whose "Back at" is still in the future stays on the list, marked with the local time it's back.

**Who owns the page body.** Everything from the top of the page down to the map block is the script's, except a to-do's tick, which is yours. Anything you add below the map is yours too, and the script never touches it. When `daily` runs again for the same server day, it compares its blocks with what it would write now:

- Nothing changed: no writes.
- Same blocks in the same order, with different text (resin went up, say): only those blocks are edited in place. Ticks are left alone, since an edit that leaves out `checked` keeps it.
- A block was added or removed (a material came in or is done): the new blocks go in at the top, then the old ones are moved to the trash, so they can be restored. Each to-do keeps its tick, matched by the text before its colon ("Glaze Lily", "Commissions"). New blocks go in first: if a run stops halfway, the next run finds both sets above the last map block and tidies up.
- No map block on the page (you deleted it): the body is left alone, with a warning.

Blocks you type between the script's blocks count as the script's and go to the trash the next time the layout changes. Put your own blocks below the map.

The farm list is written by the script, not built as a Notion filtered view. A Notion formula would have to compute the server day in your time zone, and that breaks twice a year with daylight saving time. The script already knows the server day (section 7).

## 7. Time model

The Asia server is on UTC+8, with no daylight saving time. It resets daily at 04:00 server time, and the weekly reset is Monday at 04:00 server time. Boston switches between EST and EDT, so on your clock the reset moves:

| | Nov to mid-March (EST) | Mid-March to Nov (EDT) |
|---|---|---|
| Daily reset | 3:00 PM | 4:00 PM |
| Weekly reset | Sunday 3:00 PM | Sunday 4:00 PM |
| Scheduled run (4:10 PM local) | 4:10 PM (21:10 UTC) | 4:10 PM (20:10 UTC) |

Rules:

1. Store and compare everything in UTC or server time. Convert to local time only for display.
2. The server day is the date of (now in UTC+8, minus 4 hours). Domain availability comes from that day's weekday, and Sunday means everything is open.
3. All time logic lives in `clock.py`. Nothing else does date math.
4. Offsets and zones come from config, never from code.

Two consequences to keep in mind. After 3 PM Boston time, the server is already on tomorrow, so at 5 PM on a Wednesday the Monday/Thursday books are the ones up. And Sunday's open-everything day runs from Saturday 3 PM to Sunday 3 PM on your clock.

`clock.py` exposes a `Clock`, built once from config, with `server_day()`, `next_reset_local()`, `is_server_monday()` and `to_local(dt)` (plus `next_reset_utc()`, which the others use). Each method takes an optional timezone-aware `now`, so tests pin the instant without a time-freezing library. Naive datetimes are rejected.

## 8. Flows

All commands share one rule: read first, work out every change, then write. Game logic is computed in `planner/`, and the diff against Notion in `notion/`. Nothing is written until the whole plan is known, so a failure while reading or computing leaves Notion untouched.

Writes go one row at a time, so they aren't atomic. If a run fails partway through writing (a network error, a Notion error, a crash), some rows are updated and the rest aren't. That's safe to leave. The next run reads Notion again, works out the diff from what is actually there, and writes only what's still missing, which finishes the job. This works because every command is idempotent and compares against current state, not against what the previous run meant to do. `init-notion` resumes the same way, since it saves each data source ID as soon as that database exists.

**`refresh-map`** (inside every `run`): fetch `map/info`. If `map_version` changed, fetch the label tree, `game_item` and area labels into a new cache folder. Otherwise keep the existing cache.

**`sync-roster`:** check the Characters schema, fetch characters, normalize them into models, and upsert into Characters by HoYo ID. Only script-owned properties are compared and written. A page is written only when one of them changed, and only the changed ones plus Last synced are sent, so a second run makes zero writes. Unknown talents are never written as blanks. Writes are paced at one every 0.35 seconds. Duplicate HoYo IDs, pages for characters not on the account, and an "Ascended at cap" box left ticked away from a cap each get a warning, and those pages are left alone.

**`sync-needs`:** check the Characters, Materials and Needs schemas, then read Characters where Building is checked, along with your targets. A blank target means no change, and a target below the current level is ignored with a warning. For each character whose levels or targets changed, ask the calculator for the cost. The request holds every input, so its answer is cached in `.cache/calculator/` and reused until the request changes. Load the map data as refresh-map does, classify each material (section 5), and upsert it into Materials by HoYo item ID. Then diff each character's needs against their Needs rows: create, update the quantity, or trash what's no longer needed. Rows of characters no longer marked Building are trashed. A character whose calculator request failed keeps their rows as they are, with a warning. As with sync-roster, only changed script-owned properties are sent, so a second run makes zero writes.

The first real run on 28 Nov 2026 built Nahida from level 80 to 90, with talent targets. It created 12 Materials and 12 Needs rows. Every quantity matched the game's ascension and talent cost tables, and Short by in Notion came out right. All 12 materials were classified once the first live check had added overrides for the Fungi drops, Quelled Creeper and Puppet Strings. A second run made zero writes and answered from the calculator cache without a request. That meets M3's "Done when" (section 16).

**`daily`:** check the four schemas, then fetch Real-Time Notes (`autoauth=False`) and compute the server day. Check the map version as refresh-map does, only to warn when the data is from an old cache. Read Characters, Materials and Needs, and build the farm list from Materials that are short and farmable today (section 6.3). Then create or update the Daily Log page for that server day, matched by Server day and Kind Daily. A new page is created in one request with its properties and blocks. On an existing page, only changed script-owned properties are sent, and the body follows the rules in section 6.3. Synced at is written only along with some other change, so a second run with nothing new makes zero writes. Resin full at is rounded to the minute so it doesn't drift between runs. If Real-Time Notes fail, the page is still written with a warning, and the resin and commission properties keep their last values. Expired cookies also make the exit code non-zero (section 11). Two pages for the same day get a warning, and neither is touched. On a server Monday the page also gets the weekly block (section 6.3).

The first live run was on 28 Nov 2026, after the 3 PM reset, so the server day was already Sunday 29 Nov. sync-needs first moved Kalpalata Lotus's Map link to `lang=en-us` without the `utm_*` parameters. `daily` then created "Sun 29 Nov" in one request with 12 farm items for Nahida. As it should on a Sunday, the list included every Ingenuity book along with the Fungi drops, bosses, Hero's Wit, Mora and Kalpalata Lotus. The map came in as a synced copy of the block on the parent page. Resin full at read back as 07:34 UTC, 2:34 AM Boston time, matching the header. You then checked three more things. The map shows at the size set on the original. A second run, after the thousands-separator fix, edited the Mora to-do in place and kept a tick you'd made. A third run reported the page unchanged. That meets M4's "Done when" (section 16).

**`run`:** refresh-map, sync-roster, sync-needs, then daily. This is what the scheduler calls. A step that fails is reported and the run goes on to the next, and daily lists each failed or skipped step under the page's warnings (section 11). The exit code is non-zero if any step failed or the cookies were rejected, so Task Scheduler's "Last Run Result" shows it. `run` appends everything it prints to `logs/run.log` in the project folder, starting with a line giving the local and UTC time and the server day, and ending with "run finished" or what went wrong. `--log-file` picks another file and `--no-log` keeps none. The individual commands only print.

Every command takes `--dry-run`, which prints what would change and writes nothing to Notion. sync-needs still fills the local caches in `.cache/`, since they hold only public map data and calculator answers. `refresh-map --dry-run` only checks the map version.

## 9. Repo layout

```
genshin-notion-planner/
├── src/gplanner/
│   ├── cli.py
│   ├── config.py
│   ├── models.py
│   ├── clock.py
│   ├── hoyolab/
│   │   ├── client.py
│   │   ├── map.py
│   │   └── cost_cache.py
│   ├── notion/
│   │   ├── client.py
│   │   ├── props.py
│   │   ├── schema.py
│   │   ├── repo.py
│   │   ├── needs.py
│   │   └── daily.py
│   └── planner/
│       ├── needs.py
│       ├── classify.py
│       └── daily.py
├── data/
│   ├── domain_schedule.yaml
│   └── material_overrides.yaml
├── tools/
│   ├── har_summary.py
│   └── schedule_windows.ps1
├── docs/
│   ├── DESIGN.md
│   └── endpoints.md
├── tests/
│   ├── fixtures/
│   ├── test_clock.py
│   ├── test_classify.py
│   ├── test_map.py
│   ├── test_needs.py
│   ├── test_notion_needs.py
│   ├── test_daily.py
│   ├── test_notion_daily.py
│   └── fake_notion.py
├── .github/workflows/
│   └── ci.yml
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## 10. Config and secrets

`.env`, never committed. `.env.example` is committed with every key blank:

```
HOYOLAB_LTUID_V2=
HOYOLAB_LTOKEN_V2=
HOYOLAB_LTMID_V2=
GENSHIN_UID=
NOTION_TOKEN=
NOTION_PARENT_PAGE_ID=
NOTION_DS_CHARACTERS=
NOTION_DS_MATERIALS=
NOTION_DS_NEEDS=
NOTION_DS_DAILY=
NOTION_MAP_BLOCK_ID=
LOCAL_TZ=America/New_York
SERVER_UTC_OFFSET=8
RESET_HOUR=4
SPECIALTY_RESPAWN_HOURS=48
```

`NOTION_PARENT_PAGE_ID` is the page the four databases are created under. Connect the integration to it before running `init-notion`. The `NOTION_DS_*` keys hold data source IDs, not database IDs. Under Notion API 2025-09-03 a database is a container, and pages, queries and relations all address its data source. `init-notion` writes each ID as soon as that database exists. If a run stops partway, the next run picks up where it left off instead of creating duplicates.

`NOTION_MAP_BLOCK_ID` is optional. It's the ID of a synced block you made that holds the sized map embed (section 6.3). Share its page with the integration.

`.env`, `data/` and `.cache/` are found from the project folder, not the working directory, since a scheduled run can start anywhere. That folder is the nearest one above the installed package with both `pyproject.toml` and `data/`, which is the repo for an editable install or a `.venv` inside it. `GPLANNER_HOME`, set in the process environment (not `.env`, since it says where `.env` is), overrides it.

`.gitignore` includes `.env`, `*.har`, `.cache/`, `logs/`, and any local fixture captures that haven't been scrubbed yet.

The HoYoLAB cookies work like a login. If they ever leak, logging out of HoYoLAB everywhere should invalidate them. Changing the password definitely does.

## 11. Failure handling

The daily page should get written even when parts of a run fail, with a warning saying what's missing.

| What fails | What happens |
|---|---|
| HoYoLAB cookies expired | Roster and needs skip. The daily page is still built from existing Notion data, with a "refresh your cookies" warning. Real-Time Notes aren't asked for again, since they'd fail the same way. Exit code is non-zero. |
| HoYoLAB transient error or rate limit | Up to 3 retries with backoff, then treated as a failure for that step. |
| HoYoLAB captcha challenge (genshin.py's `GEETEST_RETCODES`) | Stop that step and say so. This most likely means the run came from a cloud IP. |
| Any other sync-roster or sync-needs failure (HoYoLAB, a Notion request, a bad data file) | `run` reports it, goes on to the next step, and puts it under the daily page's warnings. Exit code is non-zero. Ordinary sync warnings, like a target below the current level, go to the log only. |
| Map static calls fail | Use the newest cached version. With no cache, farm list items have no map links. |
| Map data shape changed | Same as above, and the error is logged with the endpoint name. |
| Notion 429 | notion-client waits for the time Notion's Retry-After header says, then retries. |
| Notion property missing or renamed | Fail fast and name the property. `init-notion --check` explains how to fix it. In `run` this stops everything before the daily page, which couldn't be written safely either. |

## 12. Testing

- **`clock.py`:** frozen times at 2:59 PM and 3:01 PM Boston, both DST switch dates, Saturday afternoon into Sunday, and Sunday afternoon into Monday.
- **`classify.py` and `needs.py`:** fixtures built from real responses with personal data removed. `tools/har_summary.py` helps check the structure first.
- **`daily.py`:** given Materials and a server day, the farm list and page blocks come out as expected.
- **`notion/`:** tested against `tests/fake_notion.py`, an in-memory client that keeps schemas and pages and records every call. It checks idempotency (a second run makes zero writes) and that no payload ever holds a property you own. It also mimics the API details the docs leave open: Notion's own name for a reverse relation, and a create response without the data source list.
- **CI** runs tests and lint only. It never touches live APIs.

## 13. Scheduling

`run` goes once a day on Windows Task Scheduler, at 4:10 PM local time. `tools/schedule_windows.ps1` registers the task, and `-Unregister` removes it.

Task Scheduler triggers on local time. A fixed 3:05 PM trigger would fire an hour before the reset all through daylight saving time, so the trigger is 4:10 PM, after the reset under both EST (3 PM) and EDT (4 PM). Runs are idempotent, so the extra hour in winter costs nothing. Windows PowerShell's `New-ScheduledTaskTrigger` can write the start time in UTC, which would tick "Synchronize across time zones" and fire at 21:10 UTC all year (5:10 PM in summer). The script overwrites it with the local time and no offset.

The task:

- runs `.venv\Scripts\pythonw.exe -m gplanner.cli run` in the repo folder, so no console window opens. Output goes to `logs/run.log` (section 8), and the exit code shows as "Last Run Result".
- runs only while you're logged on, so no password is stored.
- starts a missed run as soon as the PC is back on (`StartWhenAvailable`). A late run still writes the right page, because the server day comes from the time of the run. `-WakeToRun` also wakes the PC from sleep.
- never starts while another run is going (`MultipleInstances IgnoreNew`), and stops a run after 30 minutes.

GitHub Actions is worth trying once the local run is reliable (`cron: "10 20 * * *"`, secrets stored as repo secrets). The open question is whether HoYoLAB challenges requests from GitHub's IPs. If it does, the run stays local.

## 14. Key decisions

| Decision | Chosen | Alternative | Why |
|---|---|---|---|
| Storage | Notion only | SQLite plus Notion | Fewer moving parts. Fine at this scale. Revisit if runs get slow. |
| HoYoLAB access | genshin.py behind an adapter | Own client | Maintained and released monthly. The adapter keeps a break contained. |
| Map | Embed the official map, plus 4 small cached calls | Scrape pins, or use an unofficial map | Less code, always current, official data. The cached calls give per-character "where" and route links. |
| Map size on the daily page | Synced copy of a block you size once, plain embed if unset | Daily Log template | The API applies templates asynchronously, with no completion signal short of a webhook, and won't take blocks in the same request (question 2). |
| Farm list | Written by the script | Notion filtered view | Correct server day and DST-safe. Notion formulas can't do that cleanly. |
| Domain days | Static YAML | External data API | Tiny, changes a couple of times a year, no extra dependency. |
| Scheduler | Local first | GitHub Actions first | Unknown captcha risk from cloud IPs. |

## 15. Open questions

1. ~~**Embed login.**~~ Resolved on 28 Nov 2026: no. The map page sends no `X-Frame-Options` or CSP `frame-ancestors` header, so Notion can embed it, and the embed works. But on the first live daily page, the embedded map didn't show you logged in. So the embed shows the public map only: pins and routes, without your exploration or marked pins. Exploration by region, if it's wanted, comes from the optional `get_game_exploration_rate` call (section 4.2, and "Later" in section 17). That call needs the cookie check in question 6 first.
2. ~~**Embed size from the API.**~~ Resolved on 28 Nov 2026 from Notion's API reference and the notion-client 3.1.0 source. The API can create pages from a template: `pages.create` takes `template` (`{"type": "default"}` or `{"type": "template_id", ...}`) under a data source, and `data_sources.list_templates` lists them. It doesn't fit here, though:
   - The template is applied asynchronously after the request returns, and the page comes back blank at first.
   - `children` can't be sent in the same request.
   - The only signal that the template has landed is a webhook, which a scheduled local script can't receive.
   - The API can't set an embed's size either. An embed block has only a URL.

   So with a template, the script would create the page, poll until the template appears, and then add its blocks while racing a background job. Instead, the page is created in one request with all its blocks. The map is a synced block copying an original you make once and size (section 6.3). With no original configured, the script adds a plain embed at the default size. The first live run on 28 Nov 2026 confirmed both. The API accepts a synced copy in `pages.create` on version 2025-09-03, and reading the page back showed the copy pointing at the original. The copy also shows the map at the size set on the original.
3. **Material counts.** Not found in the first map capture. Find out whether the map exposes them anywhere, and if not, whether a scanner export (GOOD format) is worth adding.
4. ~~**Respawn hours.**~~ Resolved: 48. Local specialties respawn 48 hours after you harvest them, not at the daily reset. The map's 72-hour default is the timer for crystal chunk and amethyst nodes. `SPECIALTY_RESPAWN_HOURS` stays at 48, and `init-notion` writes it into the Materials "Back at" formula.
5. ~~**Route links in English.**~~ Resolved on 28 Nov 2026: swapping in `lang=en-us` works. In map version `bd70cde1...`, 113 categories have a route link. Most carry `lang=zh-cn` (a few `zh-tw`) and several `utm_*` tracking parameters. The Valberry route, opened with `lang=en-us` and no `utm_*`, showed the English interface with the route drawn. The map loader rewrites `lang` to `en-us` and drops every `utm_*` parameter. Everything else stays, including the `#/map/2?share_id=...` part that picks the route. sync-needs then updates each Materials "Map link" on its next run.
6. **Cookies for map endpoints.** The capture was sanitized, so we don't yet know which cookies the personal map endpoint needs. Probably the same v2 cookies.
7. ~~**genshin.py method names** for detailed talents and the calculator.~~ Resolved in M1. See section 4.1.
8. ~~**Talent details from the M1 live test.**~~ Resolved by the live run on 25 Nov 2026 (66 characters returned):
   - **Ascension: no field.** The raw `base` keys are `actived_constellation_num, element, fetter, icon, id, image, is_chosen, level, name, rarity, side_icon, weapon, weapon_type`. None holds ascension. Characters at a level cap get the "Ascended at cap" checkbox (section 6.1).
   - **Sprint order: confirmed for Mona.** Her four `skill_type` 1 talents come back as normal, skill, Illusory Torrent (the sprint), burst, so reading the burst as the last one is right. Ayaka isn't on the account, so she hasn't been checked. `skill_type` 3 also appears, meaning unknown. The client ignores it.
   - **Constellation bonuses: included.** Collei at C6 shows 1/8/9 in character detail and 1/5/6 in the calculator, so detail levels include the +3s. The roster agrees: Keqing at C3 is 1/1/4, and Xingqiu at C5 is 1/11/11. Notion stores base levels (section 6.1).
9. ~~**Is the constellation effect text reliable enough to take bonuses off?**~~ Resolved by the live run on 28 Nov 2026: yes. For all 22 C3+ characters on the account, the effect-text base levels matched the calculator exactly. No character needed the calculator fallback. The matches cover bonuses to all three talents: normal attack (Sethos, Valeriy, Freminet), skill (Bennett, Chevreuse, Collei) and burst (Keqing, Rosaria, Xingqiu). They also include the Traveler. Many of these characters are still at base level 1, so the check proves which talent gets the bonus more than it tests high levels. The calculator fallback stays as the safety net.
10. ~~**Does starting one level up work for "Ascended at cap"?**~~ Resolved by the live run on 28 Nov 2026: yes. For Nahida, Lv 81 -> 90 instead of 80 -> 90 dropped exactly the sixth ascension's materials (6 Nagadus Emerald Gemstone, 20 Quelled Creeper, 60 Kalpalata Lotus, 24 Crystalline Cyst Dust), plus 10 Hero's Wit and about 157,000 Mora. That's 120,000 Mora for the ascension and the rest for one level of EXP. So at the 80 cap the undercount is 10 Hero's Wit and about 37,000 Mora. That's small enough to accept. The same run showed that the calculator accepts the request genshin.py builds from a `CostRequest`.
11. **Domain days for Natlan, Nod-Krai and Snezhnaya.** Their talent book families are TODO in `domain_schedule.yaml` until confirmed. Until then their books show up as Unclassified. genshin.py's model of the batch calculator (`batch_compute`) has a per-material source and a `drop_day` weekday list for domain materials. If a live check shows those filled in, the schedule could come from HoYoLAB instead of by hand.

## 16. Build plan

| Milestone | Delivers | Done when |
|---|---|---|
| M0 | Skeleton, config, `clock.py` with tests | Tests pass with no network |
| M1 | HoYoLAB auth, `sync-roster --dry-run` printing your roster | Your real roster prints. This is the riskiest step, so it comes first. |
| M2 | `init-notion`, roster sync writing to Notion | Characters database filled in. A second run makes zero writes. |
| M3 | Calculator, classification, map cache, Materials and Needs | Short-by numbers look right for one character you're building |
| M4 | Daily page with notes, farm list, warnings and map embed | Today's page matches what's actually open in game |
| M5 | Scheduler, weekly block, failure warnings | A week of unattended runs with no duplicate pages |

## 17. Later

- Material counts from a scanner export, so Owned fills itself in.
- Enka for artifact builds on the characters you're building.
- A ping when resin is close to full.
- An exploration-by-region view, if the embed doesn't cover it.
- Moving storage to SQLite if Notion gets slow.
