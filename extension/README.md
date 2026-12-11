# Leyline extension

A small Chrome extension that reads KyoStinV's Genshin region playlists as you open them on YouTube and sends them to your Leyline app, where they become the exploration checklist on the Explore page. The plan behind it is in `docs/exploration-plan.md`.

## What it does

- **On a playlist page.** A region playlist from KyoStinV (`Genshin Impact - <Region> <version>`, 7.0 or later by default) syncs on its own: every video's ID, title, length, and YouTube's red watched bar when you're signed in. Any other playlist gets a "Track in Leyline" button.
- **On a watch page** for a tracked video, it sends the description and its chapters, and how far you've got (the furthest point, not just where you stopped), every 15 seconds while it plays.
- A small toast in the corner says what was synced, or why it couldn't.

## What it never does

- It doesn't load other YouTube pages, call YouTube's API, or click or play anything. It only reads the page you're on.
- It talks to one place: the Worker address you set. The browser asks you to allow that address when you save the options.
- The sync token, and the Access service token if you set one, are stored in `chrome.storage.local` on your PC.

## Set up

1. In the Worker's secrets (`web/.dev.vars` locally), set `GUIDES_SYNC_TOKEN` to a new random value. Don't reuse `WEB_INGEST_TOKEN`.
2. Build it:
   ```
   cd extension
   npm ci --include=dev
   npm run build
   ```
3. In Chrome, open `chrome://extensions`, turn on Developer mode, choose **Load unpacked** and pick `extension/dist`.
4. The options page opens. Enter the Worker address (for example `http://localhost:5173` with `npm run dev` in `web/`) and the sync token, then save and allow the address.
   For the deployed app, which sits behind Cloudflare Access, also enter the extension's Access service token (client ID and secret). If Access turns it away, the toast on YouTube says so.
5. Open a KyoStinV region playlist on YouTube. Its videos show up on the Explore page.

After a code change, run `npm run build` again and press the reload button on the extension's card in `chrome://extensions`.

## What happens to what it reads

- The `guides-match` workflow in `meta-n8n/` matches each video to Project Amber's quests and achievements, and works out prerequisites from the descriptions the extension saved. Open a video once for its description to count.
- `gplanner run` adds those matches to the plan, along with which videos your exploration numbers already prove done.
- The Explore page groups the videos by quest series, ticks off what's proven done, and lists what to do next, oldest version first.

## Checks

```
npm run typecheck
npm test
npm run build
```

The tests read synthetic page data in `test/fixtures/`, shaped like the real pages but with made-up IDs and titles.

## Watched bars

YouTube only shows the red watched bar to a signed-in viewer with watch history on. The reader looks for both `percentDurationWatched` (older layout) and `startPercent` (newer one). Checked in a signed-in Chrome on 10 Dec 2026: the bars come through.
