/**
 * Runs in YouTube's own page world (manifest `world: "MAIN"`), the only place
 * `ytInitialData` and the player can be read. It reads, never changes anything,
 * and hands the data to the content script with postMessage.
 */

const SOURCE = "leyline-page";

interface YtWindow extends Window {
  ytInitialData?: unknown;
  ytInitialPlayerResponse?: unknown;
}

interface Player extends HTMLElement {
  getPlayerResponse?: () => unknown;
}

function post(kind: "playlist" | "watch", data: unknown): void {
  window.postMessage({ source: SOURCE, kind, href: location.href, data }, location.origin);
}

function readNow(navigateData?: unknown): void {
  const w = window as YtWindow;
  if (location.pathname === "/playlist") {
    post("playlist", navigateData ?? w.ytInitialData ?? null);
  } else if (location.pathname === "/watch") {
    const player = document.getElementById("movie_player") as Player | null;
    post("watch", player?.getPlayerResponse?.() ?? w.ytInitialPlayerResponse ?? null);
  }
}

// YouTube is a single-page app: after the first load, pages change without a reload.
document.addEventListener("yt-navigate-finish", (event) => {
  const detail = (event as CustomEvent).detail as { response?: { response?: unknown } } | undefined;
  // The player needs a moment to load the new video's response.
  window.setTimeout(() => readNow(location.pathname === "/playlist" ? detail?.response?.response : undefined), 800);
});

// The content script asks again when the user clicks "Track in Leyline".
window.addEventListener("message", (event) => {
  if (event.source === window && (event.data as { source?: string })?.source === "leyline-content") {
    readNow();
  }
});

readNow();
