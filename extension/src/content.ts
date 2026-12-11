/**
 * YouTube content script (isolated world). Turns what page.ts reads into syncs for
 * the Worker, decides which playlists count, and follows how far a tracked video
 * has been watched. It never clicks, plays or changes anything on YouTube.
 */
import { DEFAULT_SETTINGS, EMPTY_TRACKED, type ExtensionSettings, type TrackedState, withPlaylist } from "./settings.ts";
import { idsFromUrl, isRegionPlaylist, readPlaylistPage, readWatchPage } from "./youtube.ts";

interface PageMessage {
  source: "leyline-page";
  kind: "playlist" | "watch";
  href: string;
  data: unknown;
}

interface SyncReply {
  ok: boolean;
  error?: string;
  count?: number;
}

const FURTHEST_EVERY_MS = 15_000;
const FURTHEST_MIN_STEP_S = 5;

async function load(): Promise<{ settings: ExtensionSettings; tracked: TrackedState }> {
  const stored = await chrome.storage.local.get(["settings", "tracked"]);
  return {
    settings: { ...DEFAULT_SETTINGS, ...(stored.settings as Partial<ExtensionSettings> | undefined) },
    tracked: (stored.tracked as TrackedState | undefined) ?? EMPTY_TRACKED,
  };
}

async function send(body: unknown): Promise<SyncReply> {
  try {
    return (await chrome.runtime.sendMessage({ type: "sync", body })) as SyncReply;
  } catch {
    return { ok: false, error: "The extension was reloaded. Refresh this page." };
  }
}

/* ---------- a small toast, so you can see it worked ---------- */

let toastTimer: number | undefined;

function toast(text: string, action?: { label: string; onClick: () => void }): void {
  document.getElementById("leyline-toast")?.remove();
  window.clearTimeout(toastTimer);
  const box = document.createElement("div");
  box.id = "leyline-toast";
  box.setAttribute("role", "status");
  Object.assign(box.style, {
    position: "fixed",
    insetInlineStart: "16px",
    insetBlockEnd: "16px",
    zIndex: "2147483647",
    display: "flex",
    gap: "10px",
    alignItems: "center",
    padding: "10px 14px",
    borderRadius: "12px",
    background: "rgb(18 26 46 / 0.95)",
    color: "#eef1fa",
    font: "600 13px/1.3 system-ui, sans-serif",
    boxShadow: "0 10px 30px rgb(0 0 0 / 0.4)",
  });
  const label = document.createElement("span");
  label.textContent = `Leyline: ${text}`;
  box.append(label);
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = action.label;
    Object.assign(button.style, {
      font: "inherit",
      padding: "4px 10px",
      borderRadius: "8px",
      border: "1px solid rgb(233 196 125 / 0.5)",
      background: "rgb(233 196 125 / 0.15)",
      color: "#e9c47d",
      cursor: "pointer",
    });
    button.addEventListener("click", () => {
      box.remove();
      action.onClick();
    });
    box.append(button);
  } else {
    toastTimer = window.setTimeout(() => box.remove(), 4000);
  }
  document.body.append(box);
}

/* ---------- playlist pages ---------- */

let lastPlaylistSync = "";

async function onPlaylist(message: PageMessage, force = false): Promise<void> {
  const { playlistId } = idsFromUrl(message.href);
  if (!playlistId) return;
  const page = readPlaylistPage(message.data, playlistId);
  if (!page) return;

  const { settings, tracked } = await load();
  const auto = isRegionPlaylist(page.title, settings.minVersion) && page.header_channel_ids.includes(settings.channelId);
  if (!force && !auto && !tracked.playlists.includes(playlistId)) {
    toast("not tracking this playlist.", {
      label: "Track in Leyline",
      onClick: () => void onPlaylist(message, true),
    });
    return;
  }

  // The same page can be read twice (first load and YouTube's own navigation event).
  const signature = `${playlistId}:${page.videos.map((v) => `${v.video_id}${v.watched_pct ?? ""}`).join(",")}`;
  if (signature === lastPlaylistSync && !force) return;
  lastPlaylistSync = signature;

  await chrome.storage.local.set({
    tracked: withPlaylist(tracked, playlistId, page.videos.map((v) => v.video_id)),
  });
  const reply = await send({
    kind: "playlist",
    playlist_id: page.playlist_id,
    title: page.title,
    video_count: page.video_count,
    complete: page.complete,
    videos: page.videos,
  });
  if (reply.ok) {
    const more = page.complete ? "" : " Scroll to the end to bring in the rest.";
    toast(`${reply.count ?? page.videos.length} videos synced.${more}`);
  } else {
    toast(reply.error ?? "couldn't sync.");
  }
}

/* ---------- watch pages ---------- */

let following: { videoId: string; stop: () => void } | null = null;

function follow(videoId: string): void {
  following?.stop();
  const video = document.querySelector<HTMLVideoElement>("video.html5-main-video") ?? document.querySelector("video");
  if (!video) return;
  let furthest = 0;
  let sent = 0;
  const onTime = () => {
    if (!video.seeking) furthest = Math.max(furthest, Math.floor(video.currentTime));
  };
  const flush = () => {
    if (furthest - sent < FURTHEST_MIN_STEP_S) return;
    sent = furthest;
    void send({ kind: "video", video_id: videoId, duration_s: null, description: null, chapters: [], furthest_s: furthest });
  };
  const onHide = () => {
    if (document.visibilityState === "hidden") flush();
  };
  video.addEventListener("timeupdate", onTime);
  document.addEventListener("visibilitychange", onHide);
  const timer = window.setInterval(flush, FURTHEST_EVERY_MS);
  following = {
    videoId,
    stop: () => {
      flush();
      video.removeEventListener("timeupdate", onTime);
      document.removeEventListener("visibilitychange", onHide);
      window.clearInterval(timer);
    },
  };
}

async function onWatch(message: PageMessage): Promise<void> {
  const { videoId, playlistId } = idsFromUrl(message.href);
  if (!videoId) return;
  const { tracked } = await load();
  const isTracked = tracked.videos.includes(videoId) || (playlistId !== null && tracked.playlists.includes(playlistId));
  if (!isTracked) {
    following?.stop();
    following = null;
    return;
  }
  const page = readWatchPage(message.data, videoId);
  if (page) {
    void send({ kind: "video", ...page, furthest_s: null });
  }
  if (following?.videoId !== videoId) follow(videoId);
}

window.addEventListener("message", (event) => {
  if (event.source !== window || event.origin !== location.origin) return;
  const message = event.data as PageMessage | undefined;
  if (message?.source !== "leyline-page") return;
  if (message.kind === "playlist") void onPlaylist(message);
  else if (message.kind === "watch") void onWatch(message);
});

window.addEventListener("pagehide", () => following?.stop());
